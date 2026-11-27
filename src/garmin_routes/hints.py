"""Hint waypoints for the exported GPX: where to turn and where to expect a wait.

A hint is a named <wpt> on the route. Two kinds exist, both taken from what earlier runs
taught the planner:

* at a junction where the runner was confused, the direction to take ("Vlevo", "Vpravo",
  "Rovne", worked out from the planned path with a 30 degree threshold);
* at a node with a learned stop of at least 15 s, the expected wait ("Semafor ~25 s").

Names stay ASCII and under 20 characters, because watches draw longer names badly and some
of them drop characters they do not know.
"""

from __future__ import annotations

import dataclasses
import logging
import math
import re
import unicodedata
from collections.abc import Sequence
from typing import Any

from garmin_routes.geometry import haversine
from garmin_routes.learning.model import FALLBACK_RADIUS_M, LearnedModel, canonical_edge
from garmin_routes.models import Coordinate, Route, Waypoint

logger = logging.getLogger(__name__)

TURN_THRESHOLD_DEG = 30.0  # a smaller change of heading is "straight on"
MIN_STOP_S = 15.0  # shorter learned waits are not worth a waypoint
WINDOW_M = 30.0  # headings are measured over this distance before and after the node
MAX_NAME_LEN = 19  # Garmin shows 20 characters at best

_KX_BASE = 111_320.0
_KY = 110_540.0
_STOP_NAMES = {"level_crossing": "Prejezd"}
_DEFAULT_STOP_NAME = "Semafor"


def safe_name(text: str, limit: int = MAX_NAME_LEN) -> str:
    """ASCII letters, digits, spaces and "~" only, at most `limit` characters."""
    folded = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    cleaned = re.sub(r"[^A-Za-z0-9 ~]", "", folded)
    return re.sub(r"\s+", " ", cleaned).strip()[:limit].rstrip()


def _bearing(a: Coordinate, b: Coordinate) -> float | None:
    kx = _KX_BASE * math.cos(math.radians((a.lat + b.lat) / 2.0))
    dx, dy = (b.lon - a.lon) * kx, (b.lat - a.lat) * _KY
    if dx == 0.0 and dy == 0.0:
        return None
    return math.degrees(math.atan2(dx, dy))


def _point_away(points: Sequence[Coordinate], index: int, step: int) -> Coordinate | None:
    """The first point at least WINDOW_M from points[index], or the end of the path."""
    here = points[index]
    j = index + step
    if j < 0 or j >= len(points):
        return None
    while 0 <= j + step < len(points) and haversine(here, points[j]) < WINDOW_M:
        j += step
    return points[j] if haversine(here, points[j]) > 0.0 else None


def turn_direction(points: Sequence[Coordinate], index: int) -> str | None:
    """"Vlevo", "Vpravo" or "Rovne" at points[index], or None at the ends of the path."""
    before = _point_away(points, index, -1)
    after = _point_away(points, index, +1)
    if before is None or after is None:
        return None
    incoming = _bearing(before, points[index])
    outgoing = _bearing(points[index], after)
    if incoming is None or outgoing is None:
        return None
    change = (outgoing - incoming + 180.0) % 360.0 - 180.0  # clockwise (right) is positive
    if abs(change) < TURN_THRESHOLD_DEG:
        return "Rovne"
    return "Vpravo" if change > 0 else "Vlevo"


def _node_coord(graph: Any, node_id: int) -> Coordinate | None:
    data = graph.nodes.get(node_id)
    if data is None or "x" not in data or "y" not in data:
        return None
    return Coordinate(lat=float(data["y"]), lon=float(data["x"]))


def _nearest_path_index(
    coords: Sequence[Coordinate], lat: float, lon: float, radius_m: float = FALLBACK_RADIUS_M
) -> int | None:
    here = Coordinate(lat=lat, lon=lon)
    best: tuple[float, int] | None = None
    for idx, coord in enumerate(coords):
        dist = haversine(here, coord)
        if dist <= radius_m and (best is None or dist < best[0]):
            best = (dist, idx)
    return best[1] if best else None


def build_hint_waypoints(
    graph: Any, node_ids: Sequence[int], learned: LearnedModel | None
) -> list[Waypoint]:
    """Hint waypoints for the route that follows `node_ids`, in route order."""
    if learned is None or not node_ids:
        return []

    # Consecutive duplicates (leg joins) would make every heading look degenerate.
    path: list[int] = []
    for node_id in node_ids:
        if not path or path[-1] != node_id:
            path.append(node_id)
    coords: list[Coordinate] = []
    kept: list[int] = []
    for node_id in path:
        coord = _node_coord(graph, node_id)
        if coord is not None:
            coords.append(coord)
            kept.append(node_id)
    if len(kept) < 3:
        return []

    junction_at: set[int] = set()  # indices into `kept`
    stop_at: dict[int, tuple[float, str | None]] = {}

    for idx in range(len(kept) - 1):
        if canonical_edge(kept[idx], kept[idx + 1]) in learned.hints:
            junction_at.add(idx)  # the runner decides where the edge starts
    for idx, node_id in enumerate(kept):
        entry = learned.node_entry(node_id)
        if entry is not None and entry.stop_s >= MIN_STOP_S:
            stop_at[idx] = (entry.stop_s, entry.label)

    # After a map rebuild the ids are gone: fall back to what lies within 10 m of the item.
    in_graph = set(kept)
    for anchor in learned.hint_anchors:
        key = anchor.edge
        if key is None or (key[0] in in_graph and key[1] in in_graph):
            continue
        idx = _nearest_path_index(coords, anchor.lat, anchor.lon)
        if idx is not None:
            junction_at.add(idx)
    for anchor in learned.node_anchors:
        if anchor.node is None or anchor.node in in_graph:
            continue
        entry = learned.nodes.get(anchor.node)
        if entry is None or entry.stop_s < MIN_STOP_S:
            continue
        idx = _nearest_path_index(coords, anchor.lat, anchor.lon)
        if idx is not None:
            stop_at.setdefault(idx, (entry.stop_s, entry.label))

    waypoints: list[Waypoint] = []
    seen: set[tuple[str, float, float]] = set()

    def add(name: str, coord: Coordinate) -> None:
        cleaned = safe_name(name)
        key = (cleaned, round(coord.lat, 5), round(coord.lon, 5))
        if cleaned and key not in seen:
            seen.add(key)
            waypoints.append(Waypoint(name=cleaned, coord=coord))

    # The start and the finish are the same place; hints there would only confuse.
    for idx in sorted(junction_at | set(stop_at)):
        if idx == 0 or idx == len(kept) - 1:
            continue
        if idx in junction_at:
            direction = turn_direction(coords, idx)
            if direction is not None:
                add(direction, coords[idx])
        if idx in stop_at:
            seconds, label = stop_at[idx]
            word = _STOP_NAMES.get(label or "", _DEFAULT_STOP_NAME)
            add(f"{word} ~{round(seconds)} s", coords[idx])
    return waypoints


def route_with_hints(
    route: Route, node_ids: Sequence[int], graph: Any, learned: LearnedModel | None
) -> Route:
    """The route with its hint waypoints added; a failure here never costs the runner the GPX."""
    if learned is None or not node_ids:
        return route
    try:
        extra = build_hint_waypoints(graph, node_ids, learned)
    except Exception:  # noqa: BLE001
        logger.warning("Failed to build GPX hints", exc_info=True)
        return route
    if not extra:
        return route
    return dataclasses.replace(route, waypoints=[*route.waypoints, *extra])

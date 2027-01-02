"""Independent check of a finished loop against the route rules.

The planner should never produce a loop that breaks a hard rule: the graph it routes on has no
closed ways and no joints between levels. This module does not trust that. It looks at the loop
itself (its nodes, the tags of its edges, its shape) and says what is wrong, so tests, the
acceptance criteria and every generated job can rely on one judge.
"""

from __future__ import annotations

import math
import weakref
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import networkx as nx
import numpy as np
import shapely
from scipy.spatial import cKDTree

from garmin_routes import rules
from garmin_routes.graph_build import measure_inside, osm_node_id, outside_areas
from garmin_routes.models import Coordinate
from garmin_routes.osm import edge_linestring

# Small loops: the track comes this near to itself again...
SELF_NEAR_M = 25.0
# ... after more than this (less is one bend) ...
SELF_MIN_GAP_M = 150.0
# ... or to the very same point after more than this: a lap of a small block or a green. Near
# is not enough here, the arms of every crossing and the two sides of a bend are near.
SHORT_LAP_MIN_M = 50.0
# ... and the stretch in between is always too small below SMALL_LOOP_MIN_M, and up to
# SMALL_LOOP_SHARE of the loop when it is thin (there and back) rather than around something.
SMALL_LOOP_MIN_M = 1000.0
SMALL_LOOP_SHARE = 0.25
# Roundness 4*pi*area / length^2 (1 = circle); thinner than this is "there and back".
THIN_ROUNDNESS = 0.2
_RESAMPLE_M = 15.0
_LAT_M = 110_540.0
_LON_M = 111_320.0

NOT_AN_EDGE = "not_an_edge"
CLOSED_WAY = "closed_way"
CLOSED_AREA = "closed_area"
LEVEL_JUMP = "level_jump"
MOTOR_CROSSING = "motor_crossing"
BORDER_CROSSING = "border_crossing"
SMALL_LOOP = "small_loop"
HARD_RULES = frozenset(
    {NOT_AN_EDGE, CLOSED_WAY, CLOSED_AREA, LEVEL_JUMP, MOTOR_CROSSING, BORDER_CROSSING}
)


@dataclass(frozen=True, slots=True)
class SmallLoop:
    """A stretch of the track that comes back to itself too soon."""

    at_m: float  # distance from the start where it begins
    length_m: float
    thin: bool  # there and back (a spur, both sides of a street) rather than a lap


@dataclass(frozen=True, slots=True)
class Violation:
    code: str
    count: int = 1
    length_m: float = 0.0


def track_xy(track: Sequence[Coordinate]) -> np.ndarray:
    """Track as planar metres (good enough over the size of a loop)."""
    if not track:
        return np.zeros((0, 2))
    lat0 = track[0].lat
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
    return np.array([(p.lon * kx, p.lat * _LAT_M) for p in track], dtype=np.float64)


def route_shape(
    graph: nx.MultiDiGraph | nx.Graph, node_ids: Sequence[int]
) -> tuple[np.ndarray, np.ndarray]:
    """A route's line as planar metres, and the level (bridge, ground, tunnel) of each point."""
    points: list[tuple[float, float]] = []
    levels: list[int] = []
    for u, v in zip(node_ids, node_ids[1:], strict=False):
        data = _best_edge(graph, u, v)
        start = (float(graph.nodes[u]["x"]), float(graph.nodes[u]["y"]))
        end = (float(graph.nodes[v]["x"]), float(graph.nodes[v]["y"]))
        coords = [start, end]
        geometry = None if data is None else data.get("geometry")
        if geometry is not None:
            coords = [(float(x), float(y)) for x, y in geometry.coords]
            # The edge's line may be stored in either direction.
            if math.dist(coords[0], start) > math.dist(coords[-1], start):
                coords.reverse()
        level = 0 if data is None else rules.way_level(data)
        for point in coords:
            if not points or points[-1] != point:
                points.append(point)
                levels.append(level)
    if not points:
        return np.zeros((0, 2)), np.zeros(0, dtype=np.int64)
    kx = _LON_M * max(0.01, math.cos(math.radians(points[0][1])))
    xy = np.array([(lon * kx, lat * _LAT_M) for lon, lat in points], dtype=np.float64)
    return xy, np.array(levels, dtype=np.int64)


class WaterIndex:
    """Ponds and lakes of a graph (graph.graph["water_areas"], lon/lat) for find_small_loops."""

    def __init__(self, polygons: Sequence[Any]) -> None:
        self._polygons = np.asarray(
            [p for p in polygons if p is not None and not p.is_empty], dtype=object
        )
        self._tree = shapely.STRtree(self._polygons) if len(self._polygons) else None

    def share(self, outline: Any) -> float:
        """Share of the outline's area covered by water."""
        if self._tree is None or outline.is_empty or outline.area <= 0.0:
            return 0.0
        near = self._tree.query(outline, predicate="intersects")
        if not len(near):
            return 0.0
        water = shapely.union_all(shapely.intersection(self._polygons[near], outline))
        return float(water.area / outline.area)


_WATER_INDEXES: weakref.WeakKeyDictionary[Any, WaterIndex] = weakref.WeakKeyDictionary()


def water_index(graph: nx.MultiDiGraph | nx.Graph) -> WaterIndex | None:
    """The graph's ponds and lakes, indexed once per graph; None when it has none."""
    polygons = graph.graph.get("water_areas")
    if not polygons or isinstance(polygons, str):
        return None
    index = _WATER_INDEXES.get(graph)
    if index is None:
        index = WaterIndex(polygons)
        _WATER_INDEXES[graph] = index
    return index


def find_small_loops(
    xy: np.ndarray,
    allow_out_and_back: bool = False,
    levels: np.ndarray | None = None,
    water: WaterIndex | None = None,
) -> list[SmallLoop]:
    """Small loops of a closed track given as planar metres.

    Wherever the track comes within SELF_NEAR_M of a point it passed more than SELF_MIN_GAP_M
    earlier, the stretch in between is a lobe. A lobe shorter than SMALL_LOOP_MIN_M is a small
    loop; one up to SMALL_LOOP_SHARE of the track is a small loop only when it is thin. With
    allow_out_and_back (far loops) thin lobes are what the loop is made of and do not count.
    The way out of the start and back into it may run together: that is no lobe. With levels
    (one per point of xy), passing under a bridge the track crossed before closes no lobe.
    With water, a round lobe around a pond (rules.WATER_LOOP_SHARE of it is water) is fine:
    the runner recognises it. A lap shorter than SELF_MIN_GAP_M counts when the track comes
    back to the very same point (a junction it passed) after SHORT_LAP_MIN_M.
    """
    if len(xy) < 3:
        return []
    seg = np.hypot(*np.diff(xy, axis=0).T)
    cum = np.concatenate(([0.0], np.cumsum(seg)))
    total = float(cum[-1])
    if total < 2.0 * SELF_MIN_GAP_M:
        return []
    s = np.arange(0.0, total, _RESAMPLE_M)
    pts = np.column_stack((np.interp(s, cum, xy[:, 0]), np.interp(s, cum, xy[:, 1])))
    pairs = cKDTree(pts).query_pairs(SELF_NEAR_M, output_type="ndarray")
    gap = s[pairs[:, 1]] - s[pairs[:, 0]]
    limit = min(max(SMALL_LOOP_MIN_M, SMALL_LOOP_SHARE * total), 0.5 * total)
    keep = (gap >= SELF_MIN_GAP_M) & (gap < limit)
    if levels is not None and len(levels) == len(xy):
        level_at = np.asarray(levels)[np.clip(np.searchsorted(cum, s, side="left"), 0, len(xy) - 1)]
        keep &= level_at[pairs[:, 0]] == level_at[pairs[:, 1]]
    pairs = pairs[keep]

    # Pairs of one lobe nest or overlap: merge them, the widest pair spans the lobe.
    order = np.argsort(pairs[:, 0], kind="stable")
    lobes: list[tuple[int, int]] = []
    for i, j in pairs[order].tolist():
        if lobes and i <= lobes[-1][1]:
            lobes[-1] = (lobes[-1][0], max(lobes[-1][1], j))
        else:
            lobes.append((i, j))

    found: list[SmallLoop] = []
    for i, j in lobes:
        length = float(s[j] - s[i])
        if length >= limit:
            # Merged past the limit: the stretch as a whole is a big loop with small ones
            # inside; judge the widest single pair instead.
            inner = pairs[(pairs[:, 0] >= i) & (pairs[:, 1] <= j)]
            widest = inner[np.argmax(s[inner[:, 1]] - s[inner[:, 0]])]
            i, j = int(widest[0]), int(widest[1])
            length = float(s[j] - s[i])
        x, y = pts[i : j + 1, 0], pts[i : j + 1, 1]
        thin = _is_thin(x, y, length)
        if thin and allow_out_and_back:
            continue
        if not thin and water is not None and _around_water(x, y, water):
            continue
        if length < SMALL_LOOP_MIN_M or thin:
            found.append(SmallLoop(at_m=float(s[i]), length_m=length, thin=thin))
    found += [
        lap
        for lap in _short_laps(xy, cum, allow_out_and_back, levels, water)
        if all(
            lap.at_m + lap.length_m <= other.at_m or other.at_m + other.length_m <= lap.at_m
            for other in found
        )
    ]
    return sorted(found, key=lambda loop: loop.at_m)


def _short_laps(
    xy: np.ndarray,
    cum: np.ndarray,
    allow_out_and_back: bool,
    levels: np.ndarray | None,
    water: WaterIndex | None,
) -> list[SmallLoop]:
    """Laps of SHORT_LAP_MIN_M to SELF_MIN_GAP_M that end at the very point they began.

    The same place under a bridge is another point. A point is on the level the track comes on
    and on the one it leaves on: steps or a ramp may lead back to the junction.
    """
    if levels is None or len(levels) != len(xy):
        levels = np.zeros(len(xy), dtype=np.int64)
    laps: list[SmallLoop] = []
    seen: dict[tuple[float, float, int], int] = {}
    after = 0  # laps do not overlap: the next one begins where the last one ended, or later
    leaving = np.append(levels[1:], levels[-1:])
    points = zip(
        xy[:, 0].tolist(), xy[:, 1].tolist(), levels.tolist(), leaving.tolist(), strict=True
    )
    for j, (px, py, level_in, level_out) in enumerate(points):
        keys = ((px, py, level_in), (px, py, level_out))
        i = max(seen.get(key, -1) for key in keys)
        seen.update(dict.fromkeys(keys, j))
        if i < after:
            continue
        length = float(cum[j] - cum[i])
        if not SHORT_LAP_MIN_M <= length < SELF_MIN_GAP_M:
            continue
        x, y = xy[i : j + 1, 0], xy[i : j + 1, 1]
        thin = _is_thin(x, y, length)
        if (thin and allow_out_and_back) or (
            not thin and water is not None and _around_water(x, y, water)
        ):
            continue
        laps.append(SmallLoop(at_m=float(cum[i]), length_m=length, thin=thin))
        after = j
    return laps


def _is_thin(x: np.ndarray, y: np.ndarray, length: float) -> bool:
    """There and back rather than around something (see THIN_ROUNDNESS)."""
    x, y = x - x[0], y - y[0]
    area = 0.5 * abs(float(np.dot(x, np.roll(y, -1)) - np.dot(y, np.roll(x, -1))))
    return 4.0 * math.pi * area / max(length * length, 1.0) < THIN_ROUNDNESS


def _around_water(x: np.ndarray, y: np.ndarray, water: WaterIndex) -> bool:
    """True when the lobe (planar metres as from route_shape or track_xy) encloses a pond."""
    lat = y / _LAT_M
    kx = _LON_M * max(0.01, math.cos(math.radians(float(lat[0]))))
    outline = shapely.make_valid(shapely.Polygon(np.column_stack((x / kx, lat))))
    return water.share(outline) >= rules.WATER_LOOP_SHARE


def _best_edge(graph: nx.MultiDiGraph | nx.Graph, u: int, v: int) -> dict[str, Any] | None:
    data = graph.get_edge_data(u, v)
    if not data:
        return None
    if graph.is_multigraph():
        return min(data.values(), key=lambda d: float(d.get("length", 0.0)))
    return data


def check_route(
    graph: nx.MultiDiGraph | nx.Graph,
    node_ids: Sequence[int],
    track: Sequence[Coordinate] | None = None,
    allow_out_and_back: bool = False,
) -> list[Violation]:
    """Everything wrong with a loop: hard rules (HARD_RULES) and small loops."""
    found: Counter[str] = Counter()
    metres: Counter[str] = Counter()
    edges: list[dict[str, Any] | None] = [
        _best_edge(graph, u, v) for u, v in zip(node_ids, node_ids[1:], strict=False)
    ]
    for data in edges:
        if data is None:
            found[NOT_AN_EDGE] += 1
        elif rules.way_access(data) == rules.CLOSED:
            found[CLOSED_WAY] += 1
            metres[CLOSED_WAY] += float(data.get("length", 0.0))

    for data in _edges_in_closed_areas(graph, node_ids, edges):
        found[CLOSED_AREA] += 1
        metres[CLOSED_AREA] += float(data.get("length", 0.0))

    borders = graph.graph.get("borders")
    if borders is not None:
        pairs = [
            (u, v, d)
            for u, v, d in zip(node_ids, node_ids[1:], edges, strict=False)
            if d is not None
        ]
        lines = [edge_linestring(graph, u, v, d) for u, v, d in pairs]
        for (_, _, d), forbidden in zip(pairs, borders.forbidden(lines), strict=True):
            if forbidden:
                found[BORDER_CROSSING] += 1
                metres[BORDER_CROSSING] += float(d.get("length", 0.0))

    motor_blocked = graph.graph.get("motor_blocked") or {}
    mid_structures = graph.graph.get("mid_structures") or {}
    for before, node, after in zip(edges, node_ids[1:], edges[1:], strict=False):
        if before is None or after is None:
            continue
        level_in, level_out = rules.way_level(before), rules.way_level(after)
        # A way on another level than the bridge at this node runs through the node's copy.
        blocked_levels = motor_blocked.get(osm_node_id(node), ())
        if level_in in blocked_levels or level_out in blocked_levels:
            found[MOTOR_CROSSING] += 1
        if level_in == level_out or rules.joins_levels(before) or rules.joins_levels(after):
            continue
        structure = mid_structures.get(osm_node_id(node))
        if structure is not None:
            # The map said so when the graph was built, also from pieces closed to walkers.
            if level_in not in structure or level_out not in structure:
                found[LEVEL_JUMP] += 1
        elif _mid_structure(graph, node, {level_in, level_out}):
            found[LEVEL_JUMP] += 1

    if track is not None or NOT_AN_EDGE not in found:
        if NOT_AN_EDGE in found:
            xy, levels = track_xy(track or ()), None
        else:
            xy, levels = route_shape(graph, node_ids)
        loops = find_small_loops(
            xy, allow_out_and_back=allow_out_and_back, levels=levels, water=water_index(graph)
        )
        if loops:
            found[SMALL_LOOP] = len(loops)
            metres[SMALL_LOOP] = sum(loop.length_m for loop in loops)
    return [Violation(code, count, metres.get(code, 0.0)) for code, count in found.items()]


def _oriented(
    graph: nx.MultiDiGraph | nx.Graph, u: int, v: int, data: dict[str, Any]
) -> list[tuple[float, float]]:
    """The edge's line from u to v (it may be stored in either direction)."""
    coords = [(float(x), float(y)) for x, y in edge_linestring(graph, u, v, data).coords]
    start = (float(graph.nodes[u]["x"]), float(graph.nodes[u]["y"]))
    return coords if math.dist(coords[0], start) <= math.dist(coords[-1], start) else coords[::-1]


def _same_way(a: dict[str, Any], b: dict[str, Any]) -> bool:
    return a.get("way_id") is not None and a.get("way_id") == b.get("way_id")


def _whole_street(
    graph: nx.MultiDiGraph | nx.Graph, u: int, v: int, data: dict[str, Any]
) -> list[tuple[float, float]]:
    """The line of the street the edge is part of: graph_build splits rings and parallels."""
    line = _oriented(graph, u, v, data)
    for ahead in (True, False):
        before, node = (u, v) if ahead else (v, u)
        seen = {u, v}
        while graph.nodes[node].get("split"):
            beyond = [
                (n, d)
                for n in graph.neighbors(node)
                if n != before
                and (d := _best_edge(graph, node, n)) is not None
                and (_same_way(d, data) or data.get("way_id") is None)
            ]
            if len(beyond) != 1:
                break
            before, (node, further) = node, beyond[0]
            part = _oriented(graph, before, node, further)
            line = line + part[1:] if ahead else part[:0:-1] + line
            if node in seen:
                break
            seen.add(node)
    return line


def _edges_in_closed_areas(
    graph: nx.MultiDiGraph | nx.Graph,
    node_ids: Sequence[int],
    edges: Sequence[dict[str, Any] | None],
) -> list[dict[str, Any]]:
    """The edges of a loop that closed areas shut.

    By the share of their street inside, and by the longest stretch inside that the loop runs
    along one way, over its junctions too (a loop that turns back begins a new one).
    """
    areas = graph.graph.get("closed_areas") or []
    steps = [
        (u, v, d if d is not None and not rules.passes_through_areas(d) else None)
        for u, v, d in zip(node_ids, node_ids[1:], edges, strict=False)
    ]
    if not areas or not any(d is not None for _, _, d in steps):
        return []
    if node_ids[0] == node_ids[-1]:  # a stretch may go on over the start: begin outside
        points = [(float(graph.nodes[u]["x"]), float(graph.nodes[u]["y"])) for u, _, _ in steps]
        free = np.flatnonzero(outside_areas(points, areas))
        at = int(free[0]) if len(free) else 0
        steps = steps[at:] + steps[:at]

    runs: list[list[int]] = []
    for k, (_, v, d) in enumerate(steps):
        if d is None:
            continue
        if runs and runs[-1][-1] == k - 1:
            u0, _, before = steps[k - 1]
            if before is not None and _same_way(before, d) and u0 != v:
                runs[-1].append(k)
                continue
        runs.append([k])
    judged = [k for run in runs for k in run]
    lines = [_whole_street(graph, *steps[k]) for k in judged]
    joined = [run for run in runs if len(run) > 1]
    for run in joined:
        line = _oriented(graph, *steps[run[0]])
        for k in run[1:]:
            line += _oriented(graph, *steps[k])[1:]
        lines.append(line)
    shares, longest = measure_inside(
        np.array([shapely.LineString(line) for line in lines], dtype=object), areas
    )
    n = len(judged)
    shut = {
        k
        for k, share, stretch in zip(judged, shares[:n], longest[:n], strict=True)
        if share > rules.AREA_INSIDE_SHARE or stretch > rules.AREA_INSIDE_MAX_M
    }
    touched = {k for k, share in zip(judged, shares[:n], strict=True) if share > 0.0}
    for run, stretch in zip(joined, longest[n:], strict=True):
        if stretch > rules.AREA_INSIDE_MAX_M:
            shut |= touched & set(run)
    return [d for k in sorted(shut) if (d := steps[k][2]) is not None]


def _mid_structure(graph: nx.MultiDiGraph | nx.Graph, node: int, levels: set[int]) -> bool:
    """True when a bridge or tunnel of one of the levels runs through the node.

    It runs through when two of its edges leave the node in roughly opposite directions; edges
    that leave side by side are two structures forking from one abutment, which is their end.
    """
    x, y = float(graph.nodes[node]["x"]), float(graph.nodes[node]["y"])
    kx = math.cos(math.radians(y))
    leaving: dict[int, list[tuple[float, float]]] = {}
    for neighbour in graph.successors(node) if graph.is_directed() else graph.neighbors(node):
        data = _best_edge(graph, node, neighbour)
        if data is None or not rules.is_structure(data):
            continue
        level = rules.way_level(data)
        if level not in levels:
            continue
        towards = (float(graph.nodes[neighbour]["x"]), float(graph.nodes[neighbour]["y"]))
        geometry = data.get("geometry")
        if geometry is not None and len(geometry.coords) > 2:
            coords = list(geometry.coords)
            # The edge's line may be stored in either direction: take the point next to the node.
            starts_here = math.hypot((coords[0][0] - x) * kx, coords[0][1] - y) <= math.hypot(
                (coords[-1][0] - x) * kx, coords[-1][1] - y
            )
            towards = coords[1] if starts_here else coords[-2]
        dx, dy = (towards[0] - x) * kx, towards[1] - y
        norm = math.hypot(dx, dy)
        if norm > 0.0:
            leaving.setdefault(level, []).append((dx / norm, dy / norm))
    return any(
        a[0] * b[0] + a[1] * b[1] <= rules.THROUGH_MAX_COS
        for dirs in leaving.values()
        for i, a in enumerate(dirs)
        for b in dirs[i + 1 :]
    )


def hard_violations(violations: Sequence[Violation]) -> list[Violation]:
    return [v for v in violations if v.code in HARD_RULES]


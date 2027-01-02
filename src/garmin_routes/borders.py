"""State borders near a start: where they run, who is behind them and where a runner may cross.

A border between two Schengen states may be crossed anywhere; any other (or one with an unknown
side) only at a border crossing point open to walkers (rules.SCHENGEN_STATES,
rules.BORDER_CONTROL_NEAR_M). `apply_borders` takes the forbidden crossings out of a loaded
graph and marks the rest; route_check judges a finished loop by the same lines on its own.

The lines come from Overpass, once per start and radius, and are cached beside the maps.
"""

from __future__ import annotations

import logging
import math
import os
import time
from collections.abc import Callable, Iterable, Sequence
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np
import scipy.sparse
import scipy.sparse.csgraph
import shapely
from app_kit import jsonfile

from garmin_routes import rules
from garmin_routes.exceptions import RoutingError
from garmin_routes.models import Coordinate
from garmin_routes.osm import OverpassClient, edge_linestring, make_cache_key

logger = logging.getLogger(__name__)

ENV_SWITCH = "GARMIN_ROUTES_BORDERS"
RETRY_AFTER_FAILURE_S = 600.0  # a failed query is not repeated within ten minutes
# Edges at the rim of the map reach beyond its radius: look for borders this much further.
QUERY_MARGIN_M = 2000.0
MAX_AGE_S = 30 * 86_400.0  # crossing points open and close: ask again after a month
UNKNOWN = "?"
_CACHE_VERSION = 1
_QUERY_TIMEOUT_S = 25
_ON_LINE_M = 0.1  # a node this near to the line lies on it
# A path along the border weaves over the line by less than the line is exact: only what is further
# behind it counts as abroad (own judgement).
ABROAD_MIN_M = 15.0
_TOUCH_DEG = 1e-9  # a line met this near to one of its corners may be crossed or only touched
_DETOURS = (0.0, 0.003, -0.007, 0.019, -0.041)  # sideways bends of a line of sight, of its length
_SAMPLE_DEG = 1e-4  # spacing (about 10 m) of the points that tell how far abroad a way gets
_MIN_COMPONENT_NODES = 20
_LAT_M = 110_540.0
_LON_M = 111_320.0

Fetch = Callable[[str], dict[str, Any]]


def enabled() -> bool:
    """Borders are looked up unless GARMIN_ROUTES_BORDERS=0 (the tests switch it off)."""
    return os.environ.get(ENV_SWITCH, "1").strip().lower() not in ("0", "false", "no", "off")


def _metres(geoms: Any, lat0: float) -> Any:
    """Lon/lat geometries in planar metres (good enough over the size of a loop)."""
    scale = np.array([_LON_M * max(0.01, math.cos(math.radians(lat0))), _LAT_M])
    return shapely.transform(geoms, lambda xy: xy * scale)


@dataclass(frozen=True, slots=True)
class BorderLine:
    """A piece of a state border and the countries (ISO 3166-1 alpha-2) it separates."""

    geom: shapely.LineString  # lon/lat
    countries: frozenset[str]

    @property
    def internal(self) -> bool:
        return rules.is_internal_border(self.countries)

    @property
    def label(self) -> str:
        """The countries as one tag value ("AA-BB"), "?" when none is known."""
        return "-".join(sorted(self.countries)) or UNKNOWN


@dataclass(frozen=True, slots=True)
class BorderControl:
    """A border crossing point (node or outline) with its tags."""

    geom: Any  # shapely point or line, lon/lat
    tags: dict[str, str]


class BorderLines:
    """The borders and border crossing points around a start; empty when there are none."""

    def __init__(
        self, lines: Iterable[BorderLine] = (), controls: Iterable[BorderControl] = ()
    ) -> None:
        self.lines = tuple(lines)
        self.controls = tuple(controls)
        self._open = np.array(
            [c.geom for c in self.controls if rules.border_control_open(c.tags)], dtype=object
        )
        self._tree = shapely.STRtree([line.geom for line in self.lines])

    def __bool__(self) -> bool:
        return bool(self.lines)

    def crossed(self, geoms: Sequence[Any]) -> dict[int, list[BorderLine]]:
        """Index of each geometry that meets a border -> the borders it meets."""
        met: dict[int, list[BorderLine]] = {}
        if self.lines and len(geoms):
            pairs = self._tree.query(np.asarray(geoms, dtype=object), predicate="intersects")
            for geom_idx, line_idx in pairs.T.tolist():
                met.setdefault(geom_idx, []).append(self.lines[line_idx])
        return met

    def near(self, points: np.ndarray, distance_m: float) -> np.ndarray:
        """Which of the (lon, lat) points are at most this far from a border."""
        found = np.zeros(len(points), dtype=bool)
        if self.lines and len(points):
            lat0 = float(points[:, 1].mean())
            lines = _metres(np.array([line.geom for line in self.lines], dtype=object), lat0)
            pairs = shapely.STRtree(lines).query(
                _metres(shapely.points(points), lat0), predicate="dwithin", distance=distance_m
            )
            found[pairs[0]] = True
        return found

    def _met_in_order(self, way: Any) -> tuple[list[BorderLine], bool]:
        """(the borders a line of sight meets, in order; whether it clearly crosses them all)."""
        met: list[tuple[float, BorderLine]] = []
        clear = True
        bends = shapely.get_coordinates(way)
        for line_idx in self._tree.query(way, predicate="intersects").tolist():
            line = self.lines[line_idx]
            common = way.intersection(line.geom)
            points = shapely.get_coordinates(common)
            corners = np.vstack((shapely.get_coordinates(line.geom), bends))
            for point in points:
                if np.hypot(*(corners - point).T).min() <= _TOUCH_DEG:
                    clear = False
                met.append((float(way.project(shapely.Point(point))), line))
        met.sort(key=lambda row: row[0])
        return [line for _, line in met], clear

    def country_at(
        self, origin: tuple[float, float], point: tuple[float, float], home: str | None
    ) -> str:
        """The country of a (lon, lat) point, "" when it is the one of the origin (`home`).

        Counts the borders between the two in a straight line: every border that far is known,
        because they are asked for in a circle around the start. Without a usable home country
        only the sides are told apart ("?" for the other one).
        """
        (x0, y0), (x1, y1) = origin, point
        met: list[BorderLine] = []
        for aside in _DETOURS:
            bend = ((x0 + x1) / 2 - aside * (y1 - y0), (y0 + y1) / 2 + aside * (x1 - x0))
            way = [origin, bend, point] if aside else [origin, point]
            met, clear = self._met_in_order(shapely.LineString(way))
            if clear:
                break
        if home is None or not any(home in line.countries for line in self.lines):
            return UNKNOWN if len(met) % 2 else ""
        here = home
        for line in met:
            if here in line.countries:
                here = next(iter(line.countries - {here}), UNKNOWN)
            elif here == UNKNOWN and (home in line.countries or not line.countries):
                here = home
            else:
                here = UNKNOWN
        return "" if here == home else here

    def country_reached(
        self, origin: tuple[float, float], way: Any, home: str | None
    ) -> str:
        """The country a way gets well into (ABROAD_MIN_M), "" when it stays at home."""
        lines = [self.lines[i].geom for i in self._tree.query(way, predicate="intersects")]
        for piece in shapely.get_parts(way.difference(shapely.union_all(lines))):
            points = shapely.get_coordinates(shapely.segmentize(piece, _SAMPLE_DEG))
            deep = points[~self.near(points, ABROAD_MIN_M)]
            if len(deep) and (country := self.country_at(origin, tuple(deep[0]), home)):
                return country
        return ""

    @property
    def has_open_control(self) -> bool:
        return len(self._open) > 0

    def at_open_control(self, way: Any, line: BorderLine) -> bool:
        """Every place where the way meets the line is at a crossing point open to walkers."""
        if not self.has_open_control:
            return False
        lat0 = float(shapely.get_coordinates(way)[0, 1])
        controls = _metres(self._open, lat0)
        places = shapely.points(shapely.get_coordinates(way.intersection(line.geom)))
        return all(
            bool(np.any(shapely.dwithin(controls, place, rules.BORDER_CONTROL_NEAR_M)))
            for place in _metres(places, lat0)
        )

    def _may_cross(self, geom: Any, met: Sequence[BorderLine]) -> bool:
        return all(line.internal or self.at_open_control(geom, line) for line in met)

    def forbidden(
        self, geoms: Sequence[Any], met: dict[int, list[BorderLine]] | None = None
    ) -> list[bool]:
        """For each way: it crosses an external border away from a crossing point."""
        met = self.crossed(geoms) if met is None else met
        return [i in met and not self._may_cross(geom, met[i]) for i, geom in enumerate(geoms)]

    def within(self, center: Coordinate, distance_m: float) -> list[BorderLine]:
        """The borders at most this far (in a straight line) from a point."""
        if not self.lines:
            return []
        point = _metres(shapely.Point(center.lon, center.lat), center.lat)
        geoms = _metres(np.array([line.geom for line in self.lines], dtype=object), center.lat)
        near = shapely.dwithin(geoms, point, distance_m)
        return [line for line, is_near in zip(self.lines, near.tolist(), strict=True) if is_near]

    def crossable(self, center: Coordinate, radius_m: float) -> bool:
        """Some border within the radius may be crossed, so both sides of it matter."""
        near = self.within(center, radius_m)
        if any(line.internal for line in near):
            return True
        if not near or not self.has_open_control:
            return False
        point = _metres(shapely.Point(center.lon, center.lat), center.lat)
        return bool(np.any(shapely.dwithin(_metres(self._open, center.lat), point, radius_m)))

    def to_json(self) -> dict[str, Any]:
        def coords(geom: Any) -> list[list[float]]:
            return shapely.get_coordinates(geom).tolist()

        return {
            "version": _CACHE_VERSION,
            "lines": [
                {"countries": sorted(line.countries), "coords": coords(line.geom)}
                for line in self.lines
            ],
            "controls": [{"coords": coords(c.geom), "tags": c.tags} for c in self.controls],
        }

    @classmethod
    def from_json(cls, data: dict[str, Any]) -> BorderLines:
        return cls(
            (
                BorderLine(shapely.LineString(row["coords"]), frozenset(row["countries"]))
                for row in data["lines"]
            ),
            (BorderControl(_point_or_line(row["coords"]), row["tags"]) for row in data["controls"]),
        )


def _point_or_line(coords: Sequence[Sequence[float]]) -> Any:
    return shapely.LineString(coords) if len(coords) > 1 else shapely.Point(coords[0])


# ---------------------------------------------------------------- the source (Overpass, cached)


def borders_query(center: Coordinate, radius_m: float, timeout_s: int = _QUERY_TIMEOUT_S) -> str:
    """Overpass QL: every country near by, each followed by the ids of its border ways near by,
    then those ways with geometry, then the border crossing points.

    The countries come from the relations: tags on the member ways are optional (OSM wiki).
    """
    around = f"(around:{round(radius_m)},{center.lat:.6f},{center.lon:.6f})"
    controls = "|".join(sorted(rules.BORDER_CONTROL_BARRIERS))
    return (
        f"[out:json][timeout:{int(timeout_s)}];\n"
        f'rel["boundary"="administrative"]["admin_level"="2"]{around}->.countries;\n'
        f"foreach.countries->.c(\n  .c out tags;\n  way(r.c){around};\n  out ids;\n);\n"
        f"way(r.countries){around};\nout geom;\n"
        f'nw["barrier"~"^({controls})$"]{around};\nout geom;\n'
    )


def parse_borders(data: dict[str, Any]) -> BorderLines:
    """BorderLines from the answer to borders_query (its order says whose way each id is)."""
    countries: dict[int, set[str]] = {}
    shapes: dict[int, shapely.LineString] = {}
    controls: dict[tuple[str, int], BorderControl] = {}
    code = ""
    for element in data.get("elements", ()):
        kind, tags = element.get("type"), element.get("tags") or {}
        if kind == "relation":
            code = tags.get("ISO3166-1:alpha2") or tags.get("ISO3166-1") or ""
            code = str(code).strip().upper()
            continue
        if kind == "node":
            coords = [(element["lon"], element["lat"])] if "lon" in element else []
        else:
            coords = [(p["lon"], p["lat"]) for p in element.get("geometry") or () if p]
        if rules.tag(tags, "barrier") in rules.BORDER_CONTROL_BARRIERS and coords:
            controls[(kind, element["id"])] = BorderControl(
                _point_or_line(coords), {str(k): str(v) for k, v in tags.items()}
            )
        if kind == "way" and "geometry" not in element:
            countries.setdefault(element["id"], set()).update([code] if code else [])
        elif kind == "way" and element["id"] in countries and len(coords) > 1:
            shapes[element["id"]] = shapely.LineString(coords)
    return BorderLines(
        (BorderLine(geom, frozenset(countries[wid])) for wid, geom in shapes.items()),
        controls.values(),
    )


def _fetch_overpass(query: str) -> dict[str, Any]:
    return OverpassClient().query_json(query)


class BorderSource:
    """The borders around a start, from the cache or Overpass."""

    _failed: dict[str, float] = {}  # shared: a worker process makes a source for every job

    def __init__(self, cache_dir: Path, fetch: Fetch | None = None) -> None:
        self._dir = cache_dir
        self._fetch = fetch or _fetch_overpass

    def load(self, center: Coordinate, radius_m: int) -> BorderLines | None:
        """The borders (empty: none near by), or None when they could not be found out."""
        path = self._dir / f"{make_cache_key(center, radius_m)}_borders.json"
        old: BorderLines | None = None
        try:
            cached = jsonfile.read(path)
            if cached is not None and cached["version"] == _CACHE_VERSION:
                old = BorderLines.from_json(cached)
                if time.time() - path.stat().st_mtime < MAX_AGE_S:
                    return old
        except Exception:  # noqa: BLE001 - a damaged cache is simply fetched again
            logger.warning("Ignoring the unreadable border cache %s", path, exc_info=True)
        key = str(path)
        if time.monotonic() - self._failed.get(key, -math.inf) < RETRY_AFTER_FAILURE_S:
            return old
        try:
            found = parse_borders(self._fetch(borders_query(center, radius_m + QUERY_MARGIN_M)))
        except Exception as exc:  # noqa: BLE001 - the caller decides how to go on without them
            logger.warning("State borders not available: %s", exc)
            self._failed[key] = time.monotonic()
            return old
        self._failed.pop(key, None)
        try:
            jsonfile.write(path, found.to_json(), indent=None)
        except OSError:
            logger.warning("Borders could not be cached in %s", path, exc_info=True)
        return found


def require_known(borders: BorderLines | None, country: str | None) -> None:
    """Refuse to plan when the borders are not known and an external one may be near.

    Only a start in a country without an external land border may go on (with a warning).
    """
    if borders is None and (country or "").strip().upper() not in rules.INNER_STATES:
        raise RoutingError(BORDERS_REQUIRED)


def load_map(
    loader: Any,
    borders: BorderLines | None,
    center: Coordinate,
    radius_m: int,
    reach_m: float,
    country: str | None,
    progress_cb: Callable[[str, float, str], None] | None = None,
) -> tuple[nx.MultiDiGraph, bool]:
    """The map around a start and whether it has both sides of every border that may be crossed.

    A country's tiles end at its border. Within reach (reach_m) of one that may be crossed the
    map is put together from the tiles of all the countries there; when one of them is not
    ready, the surroundings come from Overpass. Nowhere else does a second country matter.
    """
    options = {"center": center, "radius_m": radius_m, "country_code": country,
               "progress_cb": progress_cb}  # fmt: skip
    if borders is None or not borders.crossable(center, reach_m):
        graph, _ = loader.load(source="auto", **options)
        return graph, True
    there = {(country or "").strip().upper()}
    for line in borders.within(center, radius_m):
        if line.internal or borders.has_open_control:
            there |= line.countries
    ready = all(loader.tiles_ready(code) for code in sorted(there))
    if not ready:
        try:
            graph, _ = loader.load(source="overpass", **options)
            return graph, True
        except Exception:  # noqa: BLE001 - the home side alone is better than nothing
            logger.warning("No map of the other side of the border", exc_info=True)
    graph, _ = loader.load(source="auto", neighbours=True, **options)
    return graph, ready


def query_radius_m(radius_m: int, max_km: float, tolerance: float) -> int:
    """How far to look for borders: as far as the planner may route, whatever the map radius."""
    return max(int(radius_m), round(0.65 * max_km * 1000.0 * (1.0 + tolerance)))


# ---------------------------------------------------------------- the graph


def apply_borders(
    graph: nx.MultiDiGraph, borders: BorderLines, home: str | None = None
) -> nx.MultiDiGraph:
    """The graph without the forbidden crossings; the allowed ones carry `border` ("AA-BB").

    Returns a new graph (loaded graphs are shared through a cache), or the graph itself when there
    is no border. Nodes and edges away from the borders are shared with the loaded graph: never
    add edges to the result or take any away (the planner works on its own copy). It remembers
    the borders for the planner and the checker: graph.graph["borders"] and
    graph.graph["border_home"] (the country of the start).
    """
    if not borders:
        return graph
    edges = list(graph.edges(keys=True, data=True))
    geoms = [edge_linestring(graph, u, v, data) for u, v, _, data in edges]
    met = borders.crossed(geoms)
    forbidden = borders.forbidden(geoms, met)
    graph = _copy_around(graph, {edges[i][:2] for i in met})
    graph.graph["borders"] = borders
    graph.graph["border_home"] = (home or "").strip().upper() or None
    removed = []
    for i, lines in met.items():
        u, v, key, _ = edges[i]
        if forbidden[i]:
            removed.append((u, v, key))
            continue
        first = min(lines, key=lambda line, geom=geoms[i]: _distance_along(geom, line.geom))
        graph[u][v][key]["border"] = first.label
    graph.remove_edges_from(removed)
    logger.info("Borders: %d crossing edge(s), %d forbidden removed", len(met), len(removed))
    return graph


def _copy_around(graph: nx.MultiDiGraph, pairs: set[tuple[int, int]]) -> nx.MultiDiGraph:
    """A graph whose edges between these pairs of nodes may be changed or removed.

    Only what leads to them is copied, everything else is the same objects as in `graph` (copying
    a whole map takes seconds, a border touches a few hundred edges of it).
    """
    new = graph.__class__()
    new.graph.update(graph.graph)
    succ, pred = dict(graph._succ), dict(graph._pred)
    for u in {u for u, _ in pairs}:
        succ[u] = dict(succ[u])
    for v in {v for _, v in pairs}:
        pred[v] = dict(pred[v])
    for u, v in pairs:
        succ[u][v] = pred[v][u] = {key: dict(data) for key, data in succ[u][v].items()}
    new._node, new._adj, new._pred = dict(graph._node), succ, pred
    return new


def _distance_along(way: Any, line: Any) -> float:
    """How far along the way it first meets the line."""
    points = shapely.points(shapely.get_coordinates(way.intersection(line)))
    return float(np.min(shapely.line_locate_point(way, points)))


def neighbour(label: str, home: str | None) -> str:
    """The country on the other side of a border label ("AA-BB"), "?" when it is not known."""
    others = [code for code in label.split("-") if code != home]
    return others[0] if home and len(others) == 1 and others[0] else UNKNOWN


@dataclass(frozen=True, slots=True)
class Abroad:
    """What of a routing graph lies behind a state border, seen from the start."""

    beyond: np.ndarray  # node mask: on the other side of a line, however near to it
    country: list[str]  # per node: the country when it is well behind the line, else ""

    @property
    def nodes(self) -> np.ndarray:
        """Node mask: well behind the line (ABROAD_MIN_M)."""
        return np.array([bool(code) for code in self.country], dtype=bool)


def find_abroad(
    graph: nx.MultiDiGraph | nx.Graph, node_ids: Sequence[int], start_idx: int, start: Coordinate
) -> Abroad | None:
    """Sort the nodes by the side of the border they lie on; None when all is at home.

    Nodes joined by ways that meet no line are on the same side, so one of each such group is
    looked at. A way with both ends at home that gets well abroad in between gets `abroad`, the
    country, in its data (`graph` must be the planner's own copy).
    """
    borders: BorderLines | None = graph.graph.get("borders")
    if not borders:
        return None
    home = graph.graph.get("border_home")
    n = len(node_ids)
    index = {node: i for i, node in enumerate(node_ids)}
    points = np.array([(graph.nodes[v]["x"], graph.nodes[v]["y"]) for v in node_ids], dtype=float)
    pairs, over = [], []
    for u, v, data in graph.edges(data=True):
        if data.get("border"):
            over.append((u, v, data))
        else:
            pairs.append((index[u], index[v]))
    rows, cols = np.array(pairs, dtype=np.int64).reshape(-1, 2).T
    joined = scipy.sparse.csr_matrix((np.ones(len(rows)), (rows, cols)), shape=(n, n))
    groups, group = scipy.sparse.csgraph.connected_components(joined, directed=False)

    on_line = borders.near(points, _ON_LINE_M)
    at_line = borders.near(points, ABROAD_MIN_M)
    origin = tuple(points[start_idx]) if not on_line[start_idx] else (start.lon, start.lat)
    # One node of each group, rather not one next to the line.
    order = np.argsort(at_line.astype(int) + on_line, kind="stable")
    _, first = np.unique(group[order], return_index=True)
    seen = [
        "" if on_line[i] or group[i] == group[start_idx] and not on_line[start_idx]
        else borders.country_at(origin, tuple(points[i]), home)
        for i in order[first].tolist()
    ]  # fmt: skip
    assert len(seen) == groups
    beyond = np.array([bool(code) for code in seen], dtype=bool)[group] & ~on_line
    country = [
        seen[g] if is_beyond and not is_near else ""
        for g, is_beyond, is_near in zip(
            group.tolist(), beyond.tolist(), at_line.tolist(), strict=True
        )
    ]
    any_way = False
    for u, v, data in over:
        if not country[index[u]] and not country[index[v]]:
            way = edge_linestring(graph, u, v, data)
            if reached := borders.country_reached(origin, way, home):
                data["abroad"] = reached
                any_way = True
    return Abroad(beyond, country) if any_way or any(country) else None


def start_component(
    components: Sequence[set[int]], graph: nx.MultiDiGraph | nx.Graph, start: Coordinate
) -> set[int]:
    """The part of a graph cut by a border that the start is in.

    The largest part reached from the start without crossing a line; the largest of all may lie
    abroad. Crumbs of a few nodes count only when nothing else is on this side.
    """
    largest = max(len(part) for part in components)
    big = [part for part in components if len(part) >= min(_MIN_COMPONENT_NODES, largest)]
    kx = _LON_M * max(0.01, math.cos(math.radians(start.lat)))
    borders: BorderLines | None = graph.graph.get("borders")

    def nearest(part: set[int]) -> tuple[bool, int]:
        def distance(node: int) -> float:
            data = graph.nodes[node]
            return math.hypot(
                (float(data["x"]) - start.lon) * kx, (float(data["y"]) - start.lat) * _LAT_M
            )

        node = min(part, key=distance)
        way = shapely.LineString(
            [(start.lon, start.lat), (graph.nodes[node]["x"], graph.nodes[node]["y"])]
        )
        return bool(borders and borders.crossed([way])), -len(part)

    best = min(big, key=nearest)
    if nearest(best)[0]:  # only crumbs are left on this side: better those than the other side
        best = min(components, key=nearest)
    return best


def start_node(
    graph: nx.MultiDiGraph | nx.Graph, start: Coordinate, nearest: Sequence[int]
) -> int:
    """The first of the nodes (nearest first) on the same side of every border as the start."""
    borders: BorderLines | None = graph.graph.get("borders")
    if not borders:
        return nearest[0]
    ways = [
        shapely.LineString([(start.lon, start.lat), (graph.nodes[n]["x"], graph.nodes[n]["y"])])
        for n in nearest
    ]
    met = borders.crossed(ways)
    for i, node in enumerate(nearest):
        if i not in met:
            return node
    if all(line.internal for line in met[0]):
        return nearest[0]
    raise RoutingError(START_BEHIND_BORDER)


# ---------------------------------------------------------------- what the runner is told

BORDERS_UNKNOWN = (
    "Polohu státní hranice se nepodařilo zjistit. Pokud je blízko, ověř si, že ji trasa "
    "nepřekračuje mimo hraniční přechod, nebo zkus úlohu za chvíli znovu."
)

OTHER_SIDE_MISSING = (
    "Mapu za hranicí se nepodařilo získat, okruhy přes hranici proto mohou chybět. "
    "Zkus to za chvíli znovu."
)

BORDERS_REQUIRED = (
    "Polohu státní hranice se teď nepodařilo zjistit a v této zemi může být blízko vnější hranice "
    "Schengenu. Trasy proto nevznikly, zkus to za chvíli znovu."
)
START_BEHIND_BORDER = (
    "Na této straně hranice není u startu žádná vhodná cesta. Zvol jiný start, nebo uvolni "
    "omezení šířky cesty."
)

# "Hranice s ..." (the instrumental, with the right form of the preposition).
_WITH_COUNTRY = {
    "AD": "s Andorrou",
    "AL": "s Albánií",
    "AT": "s Rakouskem",
    "BA": "s Bosnou a Hercegovinou",
    "BE": "s Belgií",
    "BG": "s Bulharskem",
    "BY": "s Běloruskem",
    "CH": "se Švýcarskem",
    "CZ": "s Českem",
    "DE": "s Německem",
    "DK": "s Dánskem",
    "EE": "s Estonskem",
    "ES": "se Španělskem",
    "FI": "s Finskem",
    "FR": "s Francií",
    "GB": "se Spojeným královstvím",
    "GR": "s Řeckem",
    "HR": "s Chorvatskem",
    "HU": "s Maďarskem",
    "IE": "s Irskem",
    "IT": "s Itálií",
    "LI": "s Lichtenštejnskem",
    "LT": "s Litvou",
    "LU": "s Lucemburskem",
    "LV": "s Lotyšskem",
    "MC": "s Monakem",
    "MD": "s Moldavskem",
    "ME": "s Černou Horou",
    "MK": "se Severní Makedonií",
    "NL": "s Nizozemskem",
    "NO": "s Norskem",
    "PL": "s Polskem",
    "PT": "s Portugalskem",
    "RO": "s Rumunskem",
    "RS": "se Srbskem",
    "RU": "s Ruskem",
    "SE": "se Švédskem",
    "SI": "se Slovinskem",
    "SK": "se Slovenskem",
    "SM": "se San Marinem",
    "TR": "s Tureckem",
    "UA": "s Ukrajinou",
    "VA": "s Vatikánem",
    "XK": "s Kosovem",
}


def with_country(code: str) -> str:
    if code == UNKNOWN:
        return "se sousední zemí"
    return _WITH_COUNTRY.get(code, f"se sousední zemí ({code})")


def missing_crossing_warnings(
    graph: nx.MultiDiGraph, start: Coordinate, reach_m: float, both_sides: bool = True
) -> list[str]:
    """Why no far loop crosses the border, one sentence per neighbour within reach.

    `graph` comes from apply_borders; reach_m is how far a loop of the wanted length can get.
    both_sides=False: the map across the border could not be loaded.
    """
    borders: BorderLines | None = graph.graph.get("borders")
    if not borders:
        return []
    home = graph.graph.get("border_home")
    neighbours: dict[str, bool] = {}  # country -> the border with it is internal
    for line in borders.within(start, reach_m):
        if home and (home not in line.countries or line.countries == {home}):
            continue  # a border between two other countries, or the edge of the coastal waters
        neighbours[neighbour(line.label, home)] = line.internal

    reach = _metres(shapely.Point(start.lon, start.lat), start.lat).buffer(reach_m)
    ways_to = {
        neighbour(data["border"], home)
        for u, v, data in graph.edges(data=True)
        if data.get("border")
        and _metres(edge_linestring(graph, u, v, data), start.lat).intersects(reach)
    }
    texts = []
    for country, internal in sorted(neighbours.items()):
        name = with_country(country)
        if not both_sides and (internal or borders.has_open_control):
            texts.append(
                f"Mapu za hranicí {name} se nepodařilo stáhnout, okruh přes hranici proto chybí. "
                "Zkus úlohu za chvíli znovu."
            )
        elif country in ways_to:
            texts.append(
                f"Hranici {name} jde v dosahu této délky překročit, ale žádný okruh přes ni "
                "nevyšel v požadované délce a bez chyb."
            )
        elif not internal:
            texts.append(
                f"Hranice {name} je vnější hranicí Schengenu, překročit ji lze jen na hraničním "
                "přechodu; žádný pěší není v dosahu této délky."
            )
        else:
            texts.append(
                f"Přes hranici {name} nevede v dosahu této délky žádná schůdná cesta, okruh "
                "přes hranici proto chybí."
            )
    return texts

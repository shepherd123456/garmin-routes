"""Closed running loop generator across nature, mixed, and far profiles."""
from __future__ import annotations

import functools
import itertools
import logging
import math
import time
from collections import Counter
from collections.abc import Callable, Iterator, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import networkx as nx
import numpy as np
import osmnx as ox
import scipy.sparse
import scipy.sparse.csgraph
import scipy.spatial
import shapely
from sklearn.cluster import DBSCAN, KMeans

from garmin_routes.borders import Abroad, find_abroad, start_node
from garmin_routes.config import (
    MARKED_TRAIL_COST_FACTOR,
    MAX_MIN_PATH_WIDTH_M,
    LoopProfile,
    edge_cost_features,
    edge_costs,
    is_soft_surface,
    profile_base_weight,
    resolve_edge_width,
)
from garmin_routes.edge_routing import (
    MAX_ARCS,
    TURN_PENALTIES_M,
    EdgeGraph,
    EdgeSearch,
    build_edge_graph,
    cached_edge_graph,
    count_arcs,
    csr_digest,
)
from garmin_routes.exceptions import RoutingError
from garmin_routes.geometry import haversine, path_length_m, simplify_rdp
from garmin_routes.learning.model import (
    FALLBACK_RADIUS_M,
    LearnedEdge,
    LearnedModel,
    LearnedNode,
)
from garmin_routes.models import Coordinate, Route, Waypoint
from garmin_routes.osm import edge_linestring
from garmin_routes.route_check import (
    SMALL_LOOP_MIN_M,
    SMALL_LOOP_SHARE,
    check_route,
    find_small_loops,
    hard_violations,
    route_shape,
    water_index,
)
from garmin_routes.rules import RESTRICTED_COST_FACTOR
from garmin_routes.turns import compute_turn_metrics

logger = logging.getLogger(__name__)

_EARTH_RADIUS_M = 6_371_000.0
_BEARINGS_DEG: tuple[int, ...] = tuple(range(0, 360, 30))
_REUSE_PENALTY = 5.0
_MISSING: Any = object()
# A leg search first stops at this many times the straight distance plus slack, priced at the
# typical cost per metre of the profile; a target beyond that gets a full search.
_LEG_LIMIT_DETOUR = 1.5
_LEG_LIMIT_SLACK_M = 800.0
_LEG_LIMIT_COST_PERCENTILE = 75.0
_MAX_SHARED_EDGE_RATIO = 0.60
# Thinning a track of very many points: how far (m) it may leave the street and what share of its
# length may get lost (own judgement).
_THIN_STEPS_M: tuple[float, ...] = (0.25, 0.5, 1.0, 1.5, 2.0, 3.0, 4.0, 5.0)
_THIN_MAX_LOSS = 0.005
_GREEN_SCORE_RADIUS_M = 400.0
# A loop that starts at a junction further than this from the chosen start says so (own judgement).
_START_NOTE_M = 100.0
_START_SNAP_MAX_M = 300.0
# The profiles as the progress texts name them.
_PROFILE_CS = {
    LoopProfile.NATURE: "přírodou",
    LoopProfile.MIXED: "smíšeným terénem",
    LoopProfile.FAR: "co nejdál",
}


def _cs(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


# A separate part of the map is worth planning in when it has this many times more streets than the
# wanted loop is long (own judgement).
_COMPONENT_STREETS = 2.0
_TURN_SCORE_WEIGHT = 0.01  # score lost per (turn per km) and straightness level
_SHARP_TURN_REJECT_PER_KM = 1.5  # straightness 3 rejects candidates above this
_MAX_STRAIGHTNESS = 3
# Small loops (laps around a block, spurs there and back) confuse a runner. Via points sit on
# through nodes, a later leg pays for running alongside an earlier one, a spur there and back is
# cut out, and what is left is judged by its shape (route_check.find_small_loops): each small
# loop costs score and loops without any win. Turning back at a via point is not forbidden:
# that would force a lap around the block where a spur, which is cut, does no harm.
_NEAR_USED_M = 40.0  # a later leg pays extra within this distance of an earlier leg ...
_NEAR_USED_PENALTY = 2.0  # ... this many times, so it does not come back alongside it
_SMALL_LOOP_SCORE = 0.25
# Far loops across a state border: ways over it tried as the way out, searches for the turning
# point behind each, and home points that lengthen a loop when the land behind is too small.
_BORDER_ENTRIES = 8
_BORDER_ENTRIES_ENOUGH = 3
_BORDER_PAVED_ENTRIES = 3
_BORDER_SEARCH_STEPS = 8
_BORDER_HOME_BEARINGS_DEG: tuple[int, ...] = (60, 120, 180, 240, 300)
# The shape is judged only for loops this near the wanted length, or as near as the runner allows.
_SHAPE_CHECK_TOLERANCE = 0.15
# Terrain wish: candidates gain or lose this much score per metre of climbing per kilometre.
# Flat lowland is ~3-10 m/km, rolling hills 15-30 m/km, so the wish outweighs a modest difference
# in green share. Above the cap more climbing is not "more hilly" any more, just steeper.
TERRAINS: tuple[str, ...] = ("any", "flat", "hilly")
_TERRAIN_SCORE_PER_M_PER_KM = 0.03
_TERRAIN_CAP_M_PER_KM = 40.0

# The total ascent in metres of a track, or None when the elevation is unknown.
ClimbOf = Callable[[Sequence[Coordinate]], float | None]


def _truthy(value: Any) -> bool:
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def _edge_width_info(data: dict[str, Any]) -> tuple[float, bool]:
    """Return (width_m, is_estimate) for an edge, enriched or not."""
    raw = data.get("width_m")
    if raw is not None:
        source = data.get("width_source")
        return float(raw), source in (None, "estimate")
    width_m, source = resolve_edge_width(data)
    return width_m, source == "estimate"


def _edge_is_soft(data: dict[str, Any]) -> bool:
    raw = data.get("soft_surface")
    return is_soft_surface(data) if raw is None else _truthy(raw)


def _edge_way_id(data: dict[str, Any]) -> int | None:
    raw = data.get("way_id")
    if raw is None:
        return None
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def _point_segment_dist_m(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> float:
    """Distance of a projected point from the segment a-b, all in local metres."""
    dx, dy = bx - ax, by - ay
    span = dx * dx + dy * dy
    if span <= 0.0:
        return math.hypot(px - ax, py - ay)
    t = max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / span))
    return math.hypot(px - (ax + t * dx), py - (ay + t * dy))


def width_limit_hint(min_path_width_m: float, avoid_soft_surfaces: bool) -> str:
    """Czech message explaining that the width constraints may be too strict."""
    if min_path_width_m > 0.0:
        suggested = max(0.0, min_path_width_m - 1.0)
        text = (
            f"Žádná trasa nevyhovuje minimální šířce {min_path_width_m:g} m. "
            f"Limit šířky může být příliš přísný, zkus menší hodnotu (například {suggested:g} m)"
        )
        if avoid_soft_surfaces:
            text += " nebo povol měkké povrchy"
        return text + "."
    if avoid_soft_surfaces:
        return (
            "Žádná trasa nevyhovuje při vyhýbání se měkkým povrchům. "
            "Omezení může být příliš přísné, zkus ho vypnout."
        )
    return "Žádná trasa nevyhovuje."


NO_STREETS_HINT = "V okolí startu není na mapě žádné místo, kde se cesty spojují. Zvol jiný start."
TERRAIN_MISSED_HINT = "Výšková data nejsou k dispozici, trasy nejsou vybrané podle kopců."


def learning_used_hint(items: int) -> str:
    """Czech status message telling the user that past runs shaped these routes."""
    if items == 1:
        return "Trasy berou v potaz 1 poznatek z dřívějších běhů."
    if items < 5:
        return f"Trasy berou v potaz {items} poznatky z dřívějších běhů."
    return f"Trasy berou v potaz {items} poznatků z dřívějších běhů."


def _typical_cost_per_m(cost: np.ndarray, length: np.ndarray) -> float:
    """Cost per metre most edges stay under (infinite, i.e. no leg limit, when unknown)."""
    usable = length > 1.0
    if not usable.any():
        return float("inf")
    ratio = cost[usable] / length[usable]
    ratio = ratio[np.isfinite(ratio)]
    return float(np.percentile(ratio, _LEG_LIMIT_COST_PERCENTILE)) if ratio.size else float("inf")


@dataclass(slots=True)
class _ProfileGraph:
    """Precomputed sparse CSR representation and metadata for one LoopProfile."""

    base_csr: scipy.sparse.csr_matrix
    edge_idx_map: dict[tuple[int, int], int]
    edge_rev_idx: np.ndarray
    edge_length: np.ndarray
    edge_green_share: np.ndarray
    edge_unpaved: np.ndarray
    edge_width: np.ndarray
    edge_width_estimated: np.ndarray
    edge_data: list[dict[str, Any]]  # the map's edge behind each CSR position
    edge_canonical: list[tuple[int, int]]
    # Learned data, applied at routing time only (never part of any graph cache key).
    edge_cost_arc: np.ndarray  # edge costs without the node stop costs, for arc routing
    node_stop_cost: np.ndarray  # expected waiting per node, in metre equivalents
    node_stop_s: np.ndarray  # expected waiting per node, in seconds
    edge_items: np.ndarray  # learned items behind each edge
    node_items: np.ndarray  # learned items behind each node
    learned: bool = False
    cost_per_m: float = np.inf
    # CSR position of each edge over a state border -> the countries it joins ("AA-BB").
    edge_border: dict[int, str] = field(default_factory=dict)
    # Those of them that get well abroad between two ends at home -> the country.
    edge_abroad: dict[int, str] = field(default_factory=dict)
    reach: _Reach | None = None  # filled in by LoopPlanner._reach when a far loop needs it


@dataclass(frozen=True, slots=True)
class _Reach:
    """Shortest ways between the start and every node by length alone, in metres."""

    out: np.ndarray
    out_preds: np.ndarray
    home: np.ndarray


@dataclass(frozen=True, slots=True)
class _BorderEntry:
    """A way over a state border and where a loop over it may turn back."""

    nodes: np.ndarray  # turning points abroad, nearest first
    dist: np.ndarray  # their distance from the start along ways, in metres
    via: tuple[int, ...] = ()  # nodes that make the loop take this very way, out and home


@dataclass(frozen=True, slots=True)
class LoopCandidate:
    """Internal evaluated loop candidate before final variant selection."""

    profile: LoopProfile
    target_km: float
    route: Route
    length_km: float
    green_share_pct: float
    unpaved_share_pct: float
    max_distance_from_start_km: float
    overlap_pct: float
    score: float
    unique_edges: frozenset[tuple[int, int]]
    hotspots_used: int = 0
    narrowest_m: float | None = None
    width_estimated_pct: float = 0.0
    turns_per_km: float | None = None
    sharp_turns_per_km: float | None = None
    node_ids: tuple[int, ...] = ()
    expected_stop_s: float = 0.0
    learned_items_used: int = 0
    small_loops: int = 0
    crosses_border: str | None = None
    border_paved: bool = False  # every border crossing of the loop is on a paved way


@dataclass(frozen=True, slots=True)
class LoopResult:
    """Selected loop variant with metrics ready for export and reporting."""

    file_name: str
    profile: LoopProfile
    target_km: float
    variant_index: int
    route: Route
    length_km: float
    green_share_pct: float
    unpaved_share_pct: float
    max_distance_from_start_km: float
    overlap_pct: float
    hotspots_used: int = 0
    narrowest_m: float | None = None
    width_estimated_pct: float | None = None
    turns_per_km: float | None = None
    sharp_turns_per_km: float | None = None
    node_ids: tuple[int, ...] = ()
    expected_stop_s: float = 0.0
    learned_items_used: int = 0
    # The planner's own score (profile wishes, turns, terrain, learning); higher is better.
    score: float | None = None
    # Small loops left in the route (laps, spurs); 0 unless no loop without them was found.
    small_loops: int = 0
    # The neighbouring country the loop runs into (ISO 3166-1 alpha-2, "?" when not known).
    crosses_border: str | None = None


@dataclass(frozen=True, slots=True)
class _EdgeTable:
    """Edges of the area graph (self-loops left out) with what every profile's cost needs."""

    u_idx: list[int]
    v_idx: list[int]
    data: list[dict[str, Any]]
    length_m: np.ndarray  # max(1, length), as compute_edge_cost uses it
    green_share: np.ndarray
    unpaved: np.ndarray
    key_idx: np.ndarray  # index into keys: (highways, bare sidewalk), the highway weight's inputs
    keys: list[tuple[tuple[str, ...], bool]]


def _destination_point(origin: Coordinate, bearing_deg: float, distance_m: float) -> Coordinate:
    """Compute WGS84 destination point given origin, bearing in degrees, and distance in meters."""
    lat1 = math.radians(origin.lat)
    lon1 = math.radians(origin.lon)
    brng = math.radians(bearing_deg)
    ang = distance_m / _EARTH_RADIUS_M

    sin_lat1, cos_lat1 = math.sin(lat1), math.cos(lat1)
    sin_ang, cos_ang = math.sin(ang), math.cos(ang)

    lat2 = math.asin(sin_lat1 * cos_ang + cos_lat1 * sin_ang * math.cos(brng))
    lon2 = lon1 + math.atan2(
        math.sin(brng) * sin_ang * cos_lat1,
        cos_ang - sin_lat1 * math.sin(lat2),
    )
    return Coordinate(lat=math.degrees(lat2), lon=math.degrees(lon2))


def cut_spurs(nodes: Sequence[int], lengths: Sequence[float]) -> list[int]:
    """Indices of the edges left after cutting out the spurs of a closed walk.

    Edge k runs from nodes[k] to nodes[k + 1]. A spur is a stretch that goes out and comes
    straight back over the same nodes (into a dead end, or to a via point and back). It is
    dropped when it is shorter than max(1 km, a quarter of the walk), at most half of the walk;
    a longer one is how the loop gets its length and stays, without its own smaller spurs.
    """
    total = float(sum(lengths))
    limit = min(max(SMALL_LOOP_MIN_M, SMALL_LOOP_SHARE * total), 0.5 * total)
    stack: list[int] = []
    close_of: dict[int, int] = {}  # first edge of an out-and-back stretch -> its last edge
    for k in range(len(lengths)):
        if stack and nodes[k + 1] == nodes[stack[-1]]:
            close_of[stack.pop()] = k
        else:
            stack.append(k)
    if not close_of:
        return list(range(len(lengths)))
    cum = [0.0]
    for x in lengths:
        cum.append(cum[-1] + x)

    dropped: set[int] = set()

    def judge(first: int, last: int) -> None:
        """Walk the spurs that tile edges first..last, each from its opening edge."""
        k = first
        while k <= last:
            close = close_of.get(k)
            if close is None:
                k += 1
                continue
            if cum[close + 1] - cum[k] < limit:
                dropped.update(range(k, close + 1))
            else:
                # Kept. Further along it is still the same spur until it forks; only what
                # branches off it is judged on its own.
                inner, inner_close = k + 1, close - 1
                while close_of.get(inner) == inner_close and inner < inner_close:
                    inner, inner_close = inner + 1, inner_close - 1
                judge(inner, inner_close)
            k = close + 1

    judge(0, len(lengths) - 1)
    return [k for k in range(len(lengths)) if k not in dropped]


def _longer(length_m: float, limit_m: float) -> bool:
    """Longer for certain: sums of lengths made in another order differ by a hair."""
    return length_m > limit_m + 1.0


def _thin_track(track: list[Coordinate], max_points: int) -> list[Coordinate]:
    """The track with at most max_points points, or as few as it takes without cutting corners.

    Every simplification shortens the line while the loop keeps its real length; more than
    _THIN_MAX_LOSS of it is never given up for fewer points.
    """
    thin = track
    if len(track) <= max_points:
        return thin
    shortest_m = path_length_m(track) * (1.0 - _THIN_MAX_LOSS)
    for tol_m in _THIN_STEPS_M:
        candidate = simplify_rdp(track, tol_m)
        if path_length_m(candidate) < shortest_m:
            break
        thin = candidate
        if len(thin) <= max_points:
            break
    return thin


def _canonical_edge(u: int, v: int) -> tuple[int, int]:
    return (u, v) if u <= v else (v, u)


def _km_label(target_km: float) -> str:
    formatted = f"{target_km:.1f}".rstrip("0").rstrip(".")
    return formatted or "0"


@dataclass(frozen=True, slots=True)
class _MapPart:
    """A connected part of the map, as seen from the start."""

    nodes: set[int]
    street_m: float  # to its nearest street on the start's side (on any side when behind)
    behind: int  # 0: some of it is on the start's side, 1: behind an internal border, 2: external


def _map_parts(graph: nx.MultiDiGraph | nx.Graph, start: Coordinate) -> list[_MapPart]:
    """The connected parts of the map and how far their streets are from the start."""
    if graph.is_directed():
        components = list(nx.strongly_connected_components(graph))
    else:
        components = list(nx.connected_components(graph))
    if not components:
        raise RoutingError("Graph has no connected components.")
    scale = np.array([111_320.0 * max(0.01, math.cos(math.radians(start.lat))), 110_540.0])
    here = np.array([start.lon, start.lat])
    index = {node: i for i, nodes in enumerate(components) for node in nodes}
    part_of = np.fromiter(index.values(), dtype=np.int64, count=len(index))
    lonlat = np.array([(graph.nodes[v]["x"], graph.nodes[v]["y"]) for v in index], dtype=float)
    away = (lonlat - here) * scale
    dist = np.hypot(away[:, 0], away[:, 1])

    borders = graph.graph.get("borders")
    over = np.zeros(len(index), dtype=np.int64)
    if borders:
        ways = shapely.linestrings(np.stack([np.broadcast_to(here, lonlat.shape), lonlat], axis=1))
        for node, lines in borders.crossed(ways).items():
            over[node] = 1 if all(line.internal for line in lines) else 2
    # The nearest node of every part: one over a border only where the part has no other.
    order = np.lexsort((dist, over > 0))
    _, first = np.unique(part_of[order], return_index=True)
    street_m: list[float] = dist[order[first]].tolist()
    behind: list[int] = over[order[first]].tolist()

    if len(components) > 1 or street_m[0] > _START_SNAP_MAX_M:
        # A start in the middle of a long street is at the street, however far its junctions are.
        # Further than the limit only the nearest part matters (how far it is, for the refusal).
        node_m = dict(zip(index, dist.tolist(), strict=True))
        limit = max(_START_SNAP_MAX_M, min(street_m))
        for u, v, data in graph.edges(data=True):
            i = index[u]
            if index[v] != i:
                continue
            length = data.get("length")
            if length is not None:
                # No point of a street is further than half its length from one of its ends.
                at_least = min(node_m[u], node_m[v]) - 0.51 * float(length) - 5.0
                if at_least >= limit or at_least >= street_m[i]:
                    continue
            xy = (shapely.get_coordinates(edge_linestring(graph, u, v, data)) - here) * scale
            line = shapely.LineString(xy)
            at = line.interpolate(line.project(shapely.Point(0.0, 0.0)))
            metres = math.hypot(at.x, at.y)
            if metres >= street_m[i]:
                continue
            if borders and behind[i] == 0 and metres > 0.0:
                sight = shapely.LineString([here, here + np.array([at.x, at.y]) / scale])
                if borders.crossed([sight]):
                    continue
            street_m[i] = metres
    return [_MapPart(*part) for part in zip(components, street_m, behind, strict=True)]


def _choose_part(
    graph: nx.MultiDiGraph | nx.Graph, parts: Sequence[_MapPart], loop_m: float
) -> _MapPart:
    """The part of the map to plan a loop of loop_m in: the one the start is at.

    The nearest part with enough streets for the loop, first of those on the start's side, then
    of those behind an internal border; never one behind an external border. When none is big
    enough, the largest on the start's side. A part further than _START_SNAP_MAX_M is taken only
    when nothing is nearer, and it is the caller's to refuse.
    """
    enough_m = _COMPONENT_STREETS * loop_m * (2.0 if graph.is_directed() else 1.0)

    def holds_a_loop(part: _MapPart) -> bool:
        total = 0.0
        for *_, length in graph.edges(part.nodes, data="length", default=0.0):
            total += float(length)
            if total >= enough_m:
                return True
        return False

    def rank(part: _MapPart) -> tuple[bool, int]:
        return part.street_m > _START_SNAP_MAX_M, part.behind

    order = sorted(parts, key=lambda part: (*rank(part), part.street_m))
    for part in order:
        if rank(part)[0] == rank(order[0])[0] and part.behind < 2 and holds_a_loop(part):
            return part
    return max((p for p in order if rank(p) == rank(order[0])), key=lambda p: len(p.nodes))


class LoopPlanner:
    """Generates closed running loops along a spectrum from nature-heavy to farthest reach."""

    def __init__(self, graph: nx.MultiDiGraph | nx.Graph) -> None:
        if graph.number_of_nodes() == 0:
            raise RoutingError("Graph contains no nodes.")
        self._raw_graph = graph
        self._graph: nx.MultiDiGraph | nx.Graph = graph
        self._node_ids: list[int] = []
        self._node_to_idx: dict[int, int] = {}
        self._node_coords: list[Coordinate] = []
        self._ky: float = 110_540.0
        self._kx: float = 111_320.0
        self._straightness: int = 0
        self._turn_penalties: tuple[float, float, float, float] = TURN_PENALTIES_M
        self._edge_graph: EdgeGraph | None = None
        self._edge_start: EdgeSearch | None = None
        self._leg_retries = 0
        self._oriented_geometry: dict[tuple[int, int], list[Coordinate] | None] = {}
        self._edge_table: _EdgeTable | None = None
        self._node_xy: np.ndarray = np.empty((0, 2), dtype=np.float64)
        self._kdtree: scipy.spatial.cKDTree | None = None
        self._through_idx: np.ndarray = np.zeros(0, dtype=np.int64)
        self._through_tree: scipy.spatial.cKDTree | None = None
        self._node_green_score: np.ndarray = np.zeros(0, dtype=np.float64)
        self._learned: LearnedModel | None = None
        self._tolerance = _SHAPE_CHECK_TOLERANCE  # of the wanted length, from build_loops
        self._abroad: Abroad | None = None  # None when everything is at home
        self.notes: list[str] = []  # what the runner should know about the last build_loops

    @staticmethod
    def _filter_graph_by_width(
        graph: nx.MultiDiGraph | nx.Graph,
        min_path_width_m: float,
        avoid_soft_surfaces: bool,
    ) -> nx.MultiDiGraph | nx.Graph:
        """Return a view of graph without edges that are too narrow (or soft when avoided)."""
        if graph.is_multigraph():
            edge_iter = (((u, v, k), d) for u, v, k, d in graph.edges(keys=True, data=True))
        else:
            edge_iter = (((u, v), d) for u, v, d in graph.edges(data=True))
        keep = []
        for key, data in edge_iter:
            if min_path_width_m > 0.0 and _edge_width_info(data)[0] < min_path_width_m:
                continue
            if avoid_soft_surfaces and _edge_is_soft(data):
                continue
            keep.append(key)
        if not keep:
            raise RoutingError(width_limit_hint(min_path_width_m, avoid_soft_surfaces))
        return graph.edge_subgraph(keep)

    @staticmethod
    def _filter_graph_by_learning(
        graph: nx.MultiDiGraph | nx.Graph, learned: LearnedModel
    ) -> nx.MultiDiGraph | nx.Graph:
        """Remove edges that earlier runs found permanently blocked, like the width filter."""
        if graph.is_multigraph():
            edge_iter = (((u, v, k), u, v, d) for u, v, k, d in graph.edges(keys=True, data=True))
        else:
            edge_iter = (((u, v), u, v, d) for u, v, d in graph.edges(data=True))
        keep = []
        removed = 0
        for key, u, v, data in edge_iter:
            entry = learned.edge_entry(u, v, _edge_way_id(data))
            if entry is not None and entry.blocked:
                removed += 1
                continue
            keep.append(key)
        if removed == 0:
            return graph
        if not keep:
            raise RoutingError(
                "Všechny cesty v okolí jsou podle dřívějších běhů zablokované. "
                "Zkus naplánovat trasu bez učení z běhů."
            )
        logger.info("Learned model removed %d permanently blocked edge(s)", removed)
        return graph.edge_subgraph(keep)

    def _prepare_for_area(
        self,
        start: Coordinate,
        pad_m: float | None,
        min_path_width_m: float = 0.0,
        avoid_soft_surfaces: bool = False,
        loop_m: float = 0.0,
    ) -> None:
        """Get the map around the start ready for a loop of loop_m (see _area and _use_part)."""
        area = self._area(start, pad_m, min_path_width_m, avoid_soft_surfaces)
        self._use_part(area, _choose_part(area, _map_parts(area, start), loop_m))

    def _area(
        self,
        start: Coordinate,
        pad_m: float | None,
        min_path_width_m: float = 0.0,
        avoid_soft_surfaces: bool = False,
    ) -> nx.MultiDiGraph | nx.Graph:
        """The cached graph cropped to start +/- pad_m.

        Edges excluded by the width / soft-surface limits are removed here, before the connected
        parts, the nearest-node index and the green scores are computed, so every profile,
        hotspot and the way back can only use allowed edges.
        """
        working_graph: nx.MultiDiGraph | nx.Graph = self._raw_graph
        if pad_m is not None:
            dlat = pad_m / 110_540.0
            kx_start = 111_320.0 * max(0.01, math.cos(math.radians(start.lat)))
            dlon = pad_m / kx_start
            min_lat, max_lat = start.lat - dlat, start.lat + dlat
            min_lon, max_lon = start.lon - dlon, start.lon + dlon
            pad_sq = pad_m * pad_m
            keep_nodes = [
                nid
                for nid, ndata in self._raw_graph.nodes(data=True)
                if min_lat <= float(ndata["y"]) <= max_lat
                and min_lon <= float(ndata["x"]) <= max_lon
                and ((float(ndata["x"]) - start.lon) * kx_start) ** 2
                + ((float(ndata["y"]) - start.lat) * 110_540.0) ** 2
                <= pad_sq
            ]
            if not keep_nodes:
                raise RoutingError(NO_STREETS_HINT)
            working_graph = self._raw_graph.subgraph(keep_nodes)

        if min_path_width_m > 0.0 or avoid_soft_surfaces:
            working_graph = self._filter_graph_by_width(
                working_graph, min_path_width_m, avoid_soft_surfaces
            )
        if self._learned is not None and self._learned.edges:
            working_graph = self._filter_graph_by_learning(working_graph, self._learned)
        return working_graph

    def _use_part(self, area: nx.MultiDiGraph | nx.Graph, part: _MapPart) -> None:
        """Plan in this part of the map from now on: build its spatial indices."""
        t0 = time.perf_counter()
        self._graph = area.subgraph(part.nodes).copy()
        if "crs" not in self._graph.graph:
            self._graph.graph["crs"] = "epsg:4326"

        self._oriented_geometry = {}
        self._edge_table = None
        self._node_ids = list(self._graph.nodes())
        self._node_to_idx = {nid: idx for idx, nid in enumerate(self._node_ids)}
        self._node_coords = [
            Coordinate(
                lat=float(self._graph.nodes[nid]["y"]),
                lon=float(self._graph.nodes[nid]["x"]),
            )
            for nid in self._node_ids
        ]
        lats = np.fromiter(
            (c.lat for c in self._node_coords), dtype=np.float64, count=len(self._node_coords)
        )
        lons = np.fromiter(
            (c.lon for c in self._node_coords), dtype=np.float64, count=len(self._node_coords)
        )
        mean_lat = float(np.mean(lats))
        self._ky = 110_540.0
        self._kx = 111_320.0 * max(0.01, math.cos(math.radians(mean_lat)))
        self._node_xy = np.column_stack((lons * self._kx, lats * self._ky))
        self._kdtree = scipy.spatial.cKDTree(self._node_xy)
        self._through_idx = self._through_nodes()
        self._through_tree = (
            scipy.spatial.cKDTree(self._node_xy[self._through_idx])
            if len(self._through_idx)
            else None
        )
        self._node_green_score = self._compute_node_green_scores(_GREEN_SCORE_RADIUS_M)
        logger.info(
            "Prepared routing subgraph (%d nodes, %d edges) in %.2fs",
            self._graph.number_of_nodes(),
            self._graph.number_of_edges(),
            time.perf_counter() - t0,
        )

    def _border_crossed(
        self, pg: _ProfileGraph, route_nodes: Sequence[int], route_edges: Sequence[int]
    ) -> tuple[str | None, bool]:
        """(country a loop runs into, all its border crossings are paved); None: stays home."""
        if self._abroad is None:
            return None, False
        over = [e for e in route_edges if e in pg.edge_border]
        if not over:
            return None, False
        behind = (self._abroad.country[i] for i in route_nodes)
        country = next(filter(None, behind), None) or next(
            (pg.edge_abroad[e] for e in over if e in pg.edge_abroad), None
        )
        return country, country is not None and not any(pg.edge_unpaved[e] for e in over)

    def _compute_node_green_scores(self, radius_m: float = _GREEN_SCORE_RADIUS_M) -> np.ndarray:
        """Compute once per graph the green length (m) of edges within radius_m of each node."""
        n = len(self._node_ids)
        if self._graph.number_of_edges() == 0:
            return np.zeros(n, dtype=np.float64)

        best_green_edges: dict[tuple[int, int], tuple[float, float, float]] = {}
        if self._graph.is_multigraph():
            edge_iter = ((u, v, data) for u, v, _, data in self._graph.edges(keys=True, data=True))
        else:
            edge_iter = ((u, v, data) for u, v, data in self._graph.edges(data=True))

        for u, v, data in edge_iter:
            u_idx = self._node_to_idx[u]
            v_idx = self._node_to_idx[v]
            if u_idx == v_idx:
                continue
            green_share = max(0.0, min(1.0, float(data.get("green_share", 0.0))))
            if green_share <= 0.0:
                continue
            raw_len = data.get("length")
            length_m = (
                float(raw_len)
                if raw_len is not None
                else haversine(self._node_coords[u_idx], self._node_coords[v_idx])
            )
            green_len = length_m * green_share
            if green_len <= 0.0:
                continue

            canon = _canonical_edge(u_idx, v_idx)
            prev = best_green_edges.get(canon)
            if prev is not None and green_len <= prev[0]:
                continue

            geom = data.get("geometry")
            if geom is not None and hasattr(geom, "interpolate"):
                mid = geom.interpolate(0.5, normalized=True)
                mx = float(mid.x) * self._kx
                my = float(mid.y) * self._ky
            else:
                mx = 0.5 * (self._node_xy[u_idx, 0] + self._node_xy[v_idx, 0])
                my = 0.5 * (self._node_xy[u_idx, 1] + self._node_xy[v_idx, 1])
            best_green_edges[canon] = (green_len, mx, my)

        if not best_green_edges:
            return np.zeros(n, dtype=np.float64)

        m = len(best_green_edges)
        edge_green_len = np.fromiter(
            (val[0] for val in best_green_edges.values()), dtype=np.float64, count=m
        )
        edge_mid_xy = np.empty((m, 2), dtype=np.float64)
        edge_mid_xy[:, 0] = np.fromiter(
            (val[1] for val in best_green_edges.values()), dtype=np.float64, count=m
        )
        edge_mid_xy[:, 1] = np.fromiter(
            (val[2] for val in best_green_edges.values()), dtype=np.float64, count=m
        )

        groups = self._kdtree.query_ball_point(edge_mid_xy, r=radius_m)
        counts = np.fromiter((len(g) for g in groups), dtype=np.int64, count=m)
        total_pairs = int(counts.sum())
        if total_pairs == 0:
            return np.zeros(n, dtype=np.float64)

        flat_nodes = np.fromiter(
            (idx for group in groups for idx in group),
            dtype=np.int64,
            count=total_pairs,
        )
        flat_weights = np.repeat(edge_green_len, counts)
        return np.bincount(flat_nodes, weights=flat_weights, minlength=n)

    def _nearest_node_idx(self, coord: Coordinate) -> int:
        _, idx = self._kdtree.query([coord.lon * self._kx, coord.lat * self._ky])
        return int(idx)

    @staticmethod
    def _check_start(part: _MapPart, width_limited: bool) -> None:
        """Refuse a start too far from every street of the part to plan in."""
        if part.street_m <= _START_SNAP_MAX_M:
            return
        if width_limited:
            raise RoutingError(
                f"Start je {part.street_m:.0f} m od nejbližší cesty, která vyhovuje omezení šířky "
                f"(limit {_START_SNAP_MAX_M:.0f} m). "
                "Zkus menší minimální šířku nebo jiný start."
            )
        raise RoutingError(
            f"Start je {part.street_m:.0f} m od nejbližší cesty, ze které jde vést okruh "
            f"(limit {_START_SNAP_MAX_M:.0f} m). Zvol start blíž k cestě."
        )

    def _start_idx(self, start: Coordinate) -> int:
        """The node nearest to the start, next to a border one on the same side of it."""
        if not self._graph.graph.get("borders"):
            return self._nearest_node_idx(start)
        away = self._node_xy - (start.lon * self._kx, start.lat * self._ky)
        order = np.argsort(np.hypot(away[:, 0], away[:, 1]), kind="stable")
        nearest = [self._node_ids[i] for i in order.tolist()]
        return self._node_to_idx[start_node(self._graph, start, nearest)]

    def _through_nodes(self) -> np.ndarray:
        """Indices of the nodes a loop can pass through: not in a dead-end branch.

        Dead ends are peeled off until every node left has two ways out (the 2-core). A via
        point there can always be left by another way than it was reached.
        """
        neighbours: dict[int, set[int]] = {i: set() for i in range(len(self._node_ids))}
        for u, v in self._graph.edges():
            if u != v:
                ui, vi = self._node_to_idx[u], self._node_to_idx[v]
                neighbours[ui].add(vi)
                neighbours[vi].add(ui)
        leaves = [i for i, near in neighbours.items() if len(near) < 2]
        while leaves:
            i = leaves.pop()
            near = neighbours.pop(i, None)
            if near is None:
                continue
            for j in near:
                other = neighbours.get(j)
                if other is not None:
                    other.discard(i)
                    if len(other) < 2:
                        leaves.append(j)
        return np.fromiter(sorted(neighbours), dtype=np.int64, count=len(neighbours))

    def _nearest_via_idx(self, xy: Sequence[float]) -> int:
        """The through node nearest to a planar point (any node when the map is all dead ends)."""
        if self._through_tree is None:
            _, idx = self._kdtree.query(xy)
            return int(idx)
        _, idx = self._through_tree.query(xy)
        return int(self._through_idx[int(idx)])

    def _via_idx(self, coord: Coordinate) -> int:
        return self._nearest_via_idx([coord.lon * self._kx, coord.lat * self._ky])

    def _nearest_node(self, coord: Coordinate) -> int:
        return self._node_ids[self._nearest_node_idx(coord)]

    def _orient_geometry(self, u_idx: int, data: dict[str, Any]) -> list[Coordinate] | None:
        """Edge geometry running from node u_idx; shared by every profile of this area.

        Called only for edges a loop uses, a small part of the map.
        """
        geom = data.get("geometry")
        if geom is None:
            return None
        key = (u_idx, id(geom))
        cached = self._oriented_geometry.get(key, _MISSING)
        if cached is not _MISSING:
            return cached
        if not hasattr(geom, "coords"):
            return None
        coords = np.asarray(geom.coords, dtype=np.float64)
        pts: list[Coordinate] | None = None
        if len(coords) >= 2:
            u = self._node_coords[u_idx]
            # Nearer end by a planar comparison: only the order matters, not the distance.
            ends = (coords[[0, -1], 0] - u.lon) * self._kx, (coords[[0, -1], 1] - u.lat) * self._ky
            first_sq, last_sq = ends[0] ** 2 + ends[1] ** 2
            if last_sq < first_sq:
                coords = coords[::-1]
            pts = [Coordinate(lat=float(lat), lon=float(lon)) for lon, lat in coords.tolist()]
        self._oriented_geometry[key] = pts
        return pts

    def _learned_coordinate_matches(
        self, learned: LearnedModel
    ) -> tuple[dict[tuple[int, int], LearnedEdge], dict[int, LearnedNode]]:
        """Match items whose node ids are gone (rebuilt map) to what is within 10 m now."""
        edge_hits: dict[tuple[int, int], LearnedEdge] = {}
        node_hits: dict[int, LearnedNode] = {}
        if self._kdtree is None:
            return edge_hits, node_hits

        for anchor in learned.node_anchors:
            if anchor.node is None or anchor.node in self._node_to_idx:
                continue  # either unusable or already matched by its node id
            entry = learned.nodes.get(anchor.node)
            if entry is None:
                continue
            px, py = anchor.lon * self._kx, anchor.lat * self._ky
            dist, idx = self._kdtree.query([px, py])
            if float(dist) <= FALLBACK_RADIUS_M:
                node_hits[int(idx)] = entry

        for anchor in learned.edge_anchors:
            key = anchor.edge
            if key is None or (key[0] in self._node_to_idx and key[1] in self._node_to_idx):
                continue
            entry = learned.edges.get(key)
            if entry is None:
                continue
            px, py = anchor.lon * self._kx, anchor.lat * self._ky
            best: tuple[float, tuple[int, int]] | None = None
            for near in self._kdtree.query_ball_point([px, py], r=FALLBACK_RADIUS_M + 200.0):
                node_id = self._node_ids[int(near)]
                for other in self._graph.neighbors(node_id):
                    u_idx = int(near)
                    v_idx = self._node_to_idx[other]
                    dist = _point_segment_dist_m(
                        px,
                        py,
                        self._node_xy[u_idx, 0],
                        self._node_xy[u_idx, 1],
                        self._node_xy[v_idx, 0],
                        self._node_xy[v_idx, 1],
                    )
                    if dist <= FALLBACK_RADIUS_M and (best is None or dist < best[0]):
                        best = (dist, (u_idx, v_idx))
            if best is not None:
                u_idx, v_idx = best[1]
                edge_hits[(u_idx, v_idx)] = entry
                edge_hits[(v_idx, u_idx)] = entry
        if edge_hits or node_hits:
            logger.info(
                "Learned model matched %d edge(s) and %d node(s) by coordinates",
                len(edge_hits),
                len(node_hits),
            )
        return edge_hits, node_hits

    def _learned_node_costs(
        self, learned: LearnedModel, node_hits: dict[int, LearnedNode]
    ) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
        """Expected waiting per node index: metre equivalents, seconds and item counts."""
        n = len(self._node_ids)
        cost = np.zeros(n, dtype=np.float64)
        seconds = np.zeros(n, dtype=np.float64)
        items = np.zeros(n, dtype=np.int32)
        for idx, node_id in enumerate(self._node_ids):
            entry = learned.node_entry(node_id) or node_hits.get(idx)
            if entry is None:
                continue
            cost[idx] = entry.cost_m
            seconds[idx] = entry.stop_s
            items[idx] = entry.items
        return cost, seconds, items

    def _area_edge_table(self) -> _EdgeTable:
        """The profile-independent part of every edge's cost, built once per area."""
        if self._edge_table is not None:
            return self._edge_table
        if self._graph.is_multigraph():
            edge_iter = ((u, v, data) for u, v, _, data in self._graph.edges(keys=True, data=True))
        else:
            edge_iter = ((u, v, data) for u, v, data in self._graph.edges(data=True))
        key_ids: dict[tuple[tuple[str, ...], bool], int] = {}
        u_list: list[int] = []
        v_list: list[int] = []
        data_list: list[dict[str, Any]] = []
        lengths: list[float] = []
        greens: list[float] = []
        unpaved: list[bool] = []
        key_idx: list[int] = []
        for u, v, data in edge_iter:
            u_idx = self._node_to_idx[u]
            v_idx = self._node_to_idx[v]
            if u_idx == v_idx:
                continue
            highways, is_sidewalk, green_share, is_unpaved = edge_cost_features(data)
            key = (highways, is_sidewalk and green_share < 0.2)
            u_list.append(u_idx)
            v_list.append(v_idx)
            data_list.append(data)
            lengths.append(max(1.0, float(data.get("length", 1.0))))
            greens.append(green_share)
            unpaved.append(is_unpaved)
            key_idx.append(key_ids.setdefault(key, len(key_ids)))
        self._edge_table = _EdgeTable(
            u_idx=u_list,
            v_idx=v_list,
            data=data_list,
            length_m=np.asarray(lengths, dtype=np.float64),
            green_share=np.asarray(greens, dtype=np.float64),
            unpaved=np.asarray(unpaved, dtype=bool),
            key_idx=np.asarray(key_idx, dtype=np.intp),
            keys=list(key_ids),
        )
        return self._edge_table

    def _prepare_profile_graph(self, profile: LoopProfile) -> _ProfileGraph:
        n = len(self._node_ids)
        best_edges: dict[tuple[int, int], tuple[float, dict[str, Any]]] = {}
        directed = self._graph.is_directed()
        learned = self._learned
        if learned is not None and learned.is_empty:
            learned = None
        edge_hits: dict[tuple[int, int], LearnedEdge] = {}
        node_hits: dict[int, LearnedNode] = {}
        if learned is not None:
            edge_hits, node_hits = self._learned_coordinate_matches(learned)
        learned_by_pair: dict[tuple[int, int], LearnedEdge] = {}

        table = self._area_edge_table()
        trail_factor = MARKED_TRAIL_COST_FACTOR.get(profile, 1.0)
        base = np.array(
            [profile_base_weight(hw, bare, profile) for hw, bare in table.keys], dtype=np.float64
        )
        costs = edge_costs(
            table.length_m,
            base[table.key_idx] if len(table.keys) else np.zeros(0),
            table.green_share,
            table.unpaved,
            profile,
        ).tolist()
        node_ids = self._node_ids

        for u_idx, v_idx, data, cost in zip(
            table.u_idx, table.v_idx, table.data, costs, strict=True
        ):
            if _truthy(data.get("restricted")):
                cost *= RESTRICTED_COST_FACTOR
            if trail_factor != 1.0 and data.get("marked_trail") == "yes":
                cost *= trail_factor
            if learned is not None:
                u, v = node_ids[u_idx], node_ids[v_idx]
                entry = learned.edge_entry(u, v, _edge_way_id(data)) or edge_hits.get(
                    (u_idx, v_idx)
                )
                if entry is not None:
                    cost *= entry.multiplier
                    learned_by_pair[(u_idx, v_idx)] = entry
                    if not directed:
                        learned_by_pair[(v_idx, u_idx)] = entry
            prev = best_edges.get((u_idx, v_idx))
            if prev is None or cost < prev[0]:
                best_edges[(u_idx, v_idx)] = (cost, data)
            if not directed:
                prev_rev = best_edges.get((v_idx, u_idx))
                if prev_rev is None or cost < prev_rev[0]:
                    best_edges[(v_idx, u_idx)] = (cost, data)

        rows = np.fromiter((uv[0] for uv in best_edges), dtype=np.int32, count=len(best_edges))
        cols = np.fromiter((uv[1] for uv in best_edges), dtype=np.int32, count=len(best_edges))
        costs = np.fromiter(
            (val[0] for val in best_edges.values()), dtype=np.float64, count=len(best_edges)
        )

        base_csr = scipy.sparse.csr_matrix((costs, (rows, cols)), shape=(n, n), dtype=np.float64)
        base_csr.sum_duplicates()
        base_csr.sort_indices()

        nnz = base_csr.nnz
        edge_idx_map: dict[tuple[int, int], int] = {}
        for u_idx in range(n):
            start_off = int(base_csr.indptr[u_idx])
            end_off = int(base_csr.indptr[u_idx + 1])
            for pos in range(start_off, end_off):
                v_idx = int(base_csr.indices[pos])
                edge_idx_map[(u_idx, v_idx)] = pos

        # Learned data enters here, at routing time: the edge multipliers are already in the
        # costs above, the node stop costs are added to every incoming edge, and edge_cost_arc
        # keeps the costs without them for the arc-transition form used by edge-based routing.
        node_stop_cost = np.zeros(n, dtype=np.float64)
        node_stop_s = np.zeros(n, dtype=np.float64)
        node_items = np.zeros(n, dtype=np.int32)
        edge_items = np.zeros(nnz, dtype=np.int32)
        edge_cost_arc = base_csr.data.copy()
        if learned is not None:
            node_stop_cost, node_stop_s, node_items = self._learned_node_costs(learned, node_hits)
            base_csr.data = base_csr.data + node_stop_cost[base_csr.indices]
            for pair, entry in learned_by_pair.items():
                pos = edge_idx_map.get(pair)
                if pos is not None:
                    edge_items[pos] = entry.items

        edge_rev_idx = np.full(nnz, -1, dtype=np.int32)
        edge_length = np.empty(nnz, dtype=np.float64)
        edge_green_share = np.empty(nnz, dtype=np.float64)
        edge_unpaved = np.empty(nnz, dtype=bool)
        edge_width = np.empty(nnz, dtype=np.float64)
        edge_width_estimated = np.empty(nnz, dtype=bool)
        edge_data: list[dict[str, Any]] = [{}] * nnz
        edge_canonical: list[tuple[int, int]] = [(0, 0)] * nnz
        edge_border: dict[int, str] = {}
        edge_abroad: dict[int, str] = {}

        for (u_idx, v_idx), (_, data) in best_edges.items():
            pos = edge_idx_map[(u_idx, v_idx)]
            edge_rev_idx[pos] = edge_idx_map.get((v_idx, u_idx), -1)
            seg_len = data.get("length")
            edge_length[pos] = (
                float(seg_len)
                if seg_len is not None
                else haversine(self._node_coords[u_idx], self._node_coords[v_idx])
            )
            edge_green_share[pos] = max(0.0, min(1.0, float(data.get("green_share", 0.0))))
            edge_unpaved[pos] = bool(data.get("unpaved", False))
            edge_width[pos], edge_width_estimated[pos] = _edge_width_info(data)
            edge_data[pos] = data
            edge_canonical[pos] = _canonical_edge(u_idx, v_idx)
            if data.get("border"):
                edge_border[pos] = data["border"]
                if data.get("abroad"):
                    edge_abroad[pos] = data["abroad"]

        return _ProfileGraph(
            base_csr=base_csr,
            edge_idx_map=edge_idx_map,
            edge_rev_idx=edge_rev_idx,
            edge_length=edge_length,
            edge_green_share=edge_green_share,
            edge_unpaved=edge_unpaved,
            edge_width=edge_width,
            edge_width_estimated=edge_width_estimated,
            edge_data=edge_data,
            edge_canonical=edge_canonical,
            edge_cost_arc=edge_cost_arc,
            node_stop_cost=node_stop_cost,
            node_stop_s=node_stop_s,
            edge_items=edge_items,
            node_items=node_items,
            learned=learned is not None,
            cost_per_m=_typical_cost_per_m(edge_cost_arc, edge_length),
            edge_border=edge_border,
            edge_abroad=edge_abroad,
        )

    def _edge_bearings(self, pg: _ProfileGraph) -> tuple[np.ndarray, np.ndarray]:
        """First and last segment heading in degrees for every edge of the profile CSR."""
        csr = pg.base_csr
        tails = np.repeat(np.arange(csr.shape[0]), np.diff(csr.indptr))
        delta = self._node_xy[csr.indices] - self._node_xy[tails]
        straight = np.degrees(np.arctan2(delta[:, 0], delta[:, 1]))
        first, last = straight.copy(), straight.copy()
        bent = [
            (e_idx, geom)
            for e_idx, data in enumerate(pg.edge_data)
            if isinstance(geom := data.get("geometry"), shapely.LineString)
        ]
        if not bent:
            return first, last
        edges = np.array([e_idx for e_idx, _ in bent], dtype=np.int64)
        geoms = np.array([geom for _, geom in bent], dtype=object)
        enough = shapely.get_num_coordinates(geoms) >= 3
        edges, geoms = edges[enough], geoms[enough]
        if not len(edges):
            return first, last
        xy = shapely.get_coordinates(geoms)
        stop = np.cumsum(shapely.get_num_coordinates(geoms))
        begin = stop - shapely.get_num_coordinates(geoms)

        # Which end lies nearer to the tail node, compared as _orient_geometry does.
        lon = np.array([c.lon for c in self._node_coords])[tails[edges]]
        lat = np.array([c.lat for c in self._node_coords])[tails[edges]]

        def dist_sq(at: np.ndarray) -> np.ndarray:
            return ((xy[at, 0] - lon) * self._kx) ** 2 + ((xy[at, 1] - lat) * self._ky) ** 2

        backwards = dist_sq(stop - 1) < dist_sq(begin)

        # The first and the last segment of each line that has any length.
        step = np.diff(xy, axis=0)
        moves = (step[:, 0] * self._kx != 0.0) | (step[:, 1] * self._ky != 0.0)
        moves[stop[:-1] - 1] = False  # from one line to the next
        moving = np.flatnonzero(moves)
        low, high = np.searchsorted(moving, begin), np.searchsorted(moving, stop - 1) - 1
        some = low <= high
        edges, backwards = edges[some], backwards[some]
        at_first, at_last = moving[low[some]], moving[high[some]]
        sign = np.where(backwards, -1.0, 1.0)
        for target, at in (
            (first, np.where(backwards, at_last, at_first)),
            (last, np.where(backwards, at_first, at_last)),
        ):
            # Adding 0.0 turns -0.0 (south or west by nothing) into 0.0, which atan2 tells apart.
            dx = step[at, 0] * sign * self._kx + 0.0
            dy = step[at, 1] * sign * self._ky + 0.0
            headings = map(math.atan2, dx.tolist(), dy.tolist())
            target[edges] = [math.degrees(heading) for heading in headings]
        return first, last

    def _activate_edge_routing(
        self,
        pg: _ProfileGraph,
        profile: LoopProfile,
        start_idx: int,
        min_path_width_m: float,
        avoid_soft_surfaces: bool,
        progress_cb: Callable[[str, float, str], None] | None,
    ) -> None:
        """Switch legs to turn-aware routing for this profile, or fall back to node-based."""
        self._edge_graph = None
        self._edge_start = None
        if self._straightness <= 0:
            return
        arcs = count_arcs(pg.base_csr)
        if arcs > MAX_ARCS:
            logger.warning(
                "Edge-based graph has %d arcs (limit %d); using node-based routing", arcs, MAX_ARCS
            )
            if progress_cb is not None:
                progress_cb(
                    "routing",
                    0.0,
                    f"Graf pro hladké trasy je příliš velký ({arcs / 1e6:.1f} mil. oblouků), "
                    "trasy se hledají rychlejším způsobem bez ohledu na zatáčky.",
                )
            return
        key = (
            profile.value,
            round(min_path_width_m, 3),
            avoid_soft_surfaces,
            self._straightness,
            self._turn_penalties,
            csr_digest(pg.base_csr),
        )

        def builder() -> EdgeGraph:
            first, last = self._edge_bearings(pg)
            return build_edge_graph(
                pg.base_csr, first, last, self._straightness, self._turn_penalties
            )

        self._edge_graph = cached_edge_graph(key, builder)
        logger.info(
            "Edge-based routing for %s: %d edges, %d arcs",
            profile.value,
            pg.base_csr.nnz,
            self._edge_graph.n_arcs,
        )
        self._edge_start = self._edge_graph.search(
            start_idx,
            pg.edge_cost_arc,
            node_cost=pg.node_stop_cost if pg.learned else None,
        )

    def _edge_leg(
        self,
        a: int,
        b: int,
        edge_cost: np.ndarray,
        node_cost: np.ndarray | None,
        cost_per_m: float,
    ) -> list[int] | None:
        """Node path a -> b; first searched only as far as a sensible leg reaches.

        The limited search is exact whenever it finds b, so the result never differs from a full
        search, which runs only when b lies beyond the limit (or cannot be reached at all).
        """
        assert self._edge_graph is not None
        straight_m = float(np.hypot(*(self._node_xy[a] - self._node_xy[b])))
        limit = (_LEG_LIMIT_DETOUR * straight_m + _LEG_LIMIT_SLACK_M) * cost_per_m
        search = self._edge_graph.search(a, edge_cost, node_cost=node_cost, limit=limit)
        if search is None:
            return None
        path = self._edge_graph.path_to(search, b)
        if path is None:
            self._leg_retries += 1
            full = self._edge_graph.search(a, edge_cost, node_cost=node_cost)
            path = None if full is None else self._edge_graph.path_to(full, b)
        return path

    @staticmethod
    def _fewest_small_loops(candidates: list[LoopCandidate], want: int = 1) -> list[LoopCandidate]:
        """Candidates without small loops; with fewer than `want` of those, also the ones with
        the fewest small loops, as few as it takes to have `want` to choose from."""
        kept: list[LoopCandidate] = []
        for count in sorted({c.small_loops for c in candidates}):
            if len(kept) >= max(1, want):
                break
            kept.extend(c for c in candidates if c.small_loops == count)
        return kept

    @staticmethod
    def _keep_border_loop(
        before: list[LoopCandidate], after: list[LoopCandidate]
    ) -> list[LoopCandidate]:
        """A filter never takes the last far loop over the border (the owner's wish)."""

        def over(cands: list[LoopCandidate]) -> list[LoopCandidate]:
            return [c for c in cands if c.profile == LoopProfile.FAR and c.crosses_border]

        lost = over(before)
        if not lost or over(after):
            return after
        return [*after, min(lost, key=lambda c: (c.small_loops, -c.score))]

    def _passes_hard_rules(self, cand: LoopCandidate) -> bool:
        """The independent check: a loop that breaks a hard rule is never handed out."""
        broken = hard_violations(check_route(self._graph, cand.node_ids))
        if broken:
            logger.error(
                "Loop dropped, it breaks the route rules: %s",
                ", ".join(f"{v.code} x{v.count}" for v in broken),
            )
        return not broken

    @staticmethod
    def _reject_sharp_turn_candidates(candidates: list[LoopCandidate]) -> list[LoopCandidate]:
        """Drop candidates with too many sharp turns, but never all of them."""
        kept = [
            c for c in candidates if (c.sharp_turns_per_km or 0.0) <= _SHARP_TURN_REJECT_PER_KM
        ]
        return kept if kept else candidates

    @staticmethod
    def _reconstruct_path(
        predecessors: np.ndarray, source_idx: int, target_idx: int
    ) -> list[int] | None:
        if source_idx == target_idx:
            return [source_idx]
        if predecessors[target_idx] < 0:
            return None
        path: list[int] = []
        cur = target_idx
        while cur != source_idx:
            path.append(cur)
            cur = int(predecessors[cur])
            if cur < 0:
                return None
        path.append(source_idx)
        path.reverse()
        return path

    def _evaluate_leg_sequence(
        self,
        profile_graph: _ProfileGraph,
        via_indices: Sequence[int],
        start_idx: int,
        start_predecessors: np.ndarray,
        profile: LoopProfile,
        target_km: float,
        hotspots_used: int = 0,
        max_points: int = 3500,
        direct: tuple[int, ...] = (),
        mirror: bool = False,
    ) -> LoopCandidate | None:
        """The loop start -> via points -> start. `direct`: two neighbouring nodes; a leg between
        them takes the edge that joins them, also when coming back over it costs extra.
        `mirror` (via points that read the same both ways): home exactly the way it went out."""
        n = len(self._node_ids)
        base_csr = profile_graph.base_csr
        work_data = base_csr.data.copy()
        work_csr = scipy.sparse.csr_matrix(
            (work_data, base_csr.indices, base_csr.indptr),
            shape=(n, n),
            copy=False,
        )

        # Node stop costs sit in work_csr (incoming edge) for node-based routing; arc routing
        # gets them separately, on the transition through the node, from work_arc.
        work_arc = profile_graph.edge_cost_arc.copy() if profile_graph.learned else work_data
        arc_node_cost = profile_graph.node_stop_cost if profile_graph.learned else None

        legs = [start_idx, *via_indices, start_idx]
        edge_idx_map = profile_graph.edge_idx_map
        edge_rev_idx = profile_graph.edge_rev_idx
        route_nodes: list[int] = [start_idx]
        route_edges: list[int] = []
        near_used = np.zeros(n, dtype=bool)
        leg_paths: dict[int, list[int]] = {}

        for leg_idx, (a, b) in enumerate(zip(legs, legs[1:], strict=False)):
            if a == b:
                continue

            if mirror and leg_idx >= len(legs) // 2:
                node_path = leg_paths[len(legs) - 2 - leg_idx][::-1]
            elif a in direct and b in direct:
                node_path = [a, b]
            elif self._edge_graph is not None:
                if leg_idx == 0 and not route_edges:
                    search = self._edge_start
                    node_path = None if search is None else self._edge_graph.path_to(search, b)
                else:
                    node_path = self._edge_leg(
                        a, b, work_arc, arc_node_cost, profile_graph.cost_per_m
                    )
            else:
                if leg_idx == 0 and not route_edges:
                    preds = start_predecessors
                else:
                    _, preds = scipy.sparse.csgraph.dijkstra(
                        work_csr,
                        directed=True,
                        indices=a,
                        return_predecessors=True,
                    )
                node_path = self._reconstruct_path(preds, a, b)
            if node_path is None:
                return None
            leg_paths[leg_idx] = node_path

            used_edge_positions: list[int] = []
            for u_idx, v_idx in zip(node_path, node_path[1:], strict=False):
                e_idx = edge_idx_map.get((u_idx, v_idx))
                if e_idx is None:
                    return None
                used_edge_positions.append(e_idx)
            route_edges.extend(used_edge_positions)
            route_nodes.extend(node_path[1:])

            for e_idx in used_edge_positions:
                work_csr.data[e_idx] *= _REUSE_PENALTY
                rev_idx = int(edge_rev_idx[e_idx])
                if rev_idx >= 0:
                    work_csr.data[rev_idx] *= _REUSE_PENALTY
                if work_arc is not work_data:
                    work_arc[e_idx] *= _REUSE_PENALTY
                    if rev_idx >= 0:
                        work_arc[rev_idx] *= _REUSE_PENALTY

            # Later legs also pay for running alongside this one (the other pavement of the
            # same street, the next path a few steps away): that is how laps and thin loops form.
            if profile != LoopProfile.FAR and leg_idx < len(legs) - 2:
                hits = self._kdtree.query_ball_point(self._node_xy[node_path], r=_NEAR_USED_M)
                fresh = np.zeros(n, dtype=bool)
                fresh[np.fromiter(itertools.chain.from_iterable(hits), dtype=np.int64)] = True
                # Not the nodes of the leg itself: coming back over it already costs, and
                # crossing it is fine.
                fresh[node_path] = False
                fresh &= ~near_used
                near_used |= fresh
                into = fresh[base_csr.indices]
                work_csr.data[into] *= _NEAR_USED_PENALTY
                if work_arc is not work_data:
                    work_arc[into] *= _NEAR_USED_PENALTY

        # A far loop is out and back by design; elsewhere a spur there and back is cut out.
        if profile != LoopProfile.FAR:
            edge_m = [float(profile_graph.edge_length[e]) for e in route_edges]
            keep = cut_spurs(route_nodes, edge_m)
            if not keep:
                return None
            if len(keep) < len(route_edges):
                route_edges = [route_edges[k] for k in keep]
                route_nodes = [route_nodes[keep[0]], *(route_nodes[k + 1] for k in keep)]

        expected_stop_s = 0.0
        learned_edges_seen: set[int] = set()
        learned_nodes_seen: set[int] = set()
        traversed_edges: list[tuple[int, int]] = []
        edge_lengths: list[float] = []
        green_lengths: list[float] = []
        unpaved_lengths: list[float] = []
        width_values: list[float] = []
        width_estimated_lengths: list[float] = []
        track: list[Coordinate] = []
        for e_idx, u_idx, v_idx in zip(
            route_edges, route_nodes[:-1], route_nodes[1:], strict=True
        ):
            seg_len = float(profile_graph.edge_length[e_idx])
            if profile_graph.learned:
                expected_stop_s += float(profile_graph.node_stop_s[v_idx])
                if profile_graph.node_items[v_idx]:
                    learned_nodes_seen.add(v_idx)
                if profile_graph.edge_items[e_idx]:
                    learned_edges_seen.add(e_idx)

            traversed_edges.append(profile_graph.edge_canonical[e_idx])
            edge_lengths.append(seg_len)
            green_lengths.append(seg_len * float(profile_graph.edge_green_share[e_idx]))
            unpaved_lengths.append(seg_len if bool(profile_graph.edge_unpaved[e_idx]) else 0.0)
            width_values.append(float(profile_graph.edge_width[e_idx]))
            width_estimated_lengths.append(
                seg_len if bool(profile_graph.edge_width_estimated[e_idx]) else 0.0
            )

            geom_coords = self._orient_geometry(u_idx, profile_graph.edge_data[e_idx])
            seg_coords = (
                geom_coords
                if geom_coords is not None
                else (self._node_coords[u_idx], self._node_coords[v_idx])
            )
            for coord in seg_coords:
                if not track or track[-1] != coord:
                    track.append(coord)
        route_node_ids = [self._node_ids[i] for i in route_nodes]

        if len(track) < 2:
            return None

        start_coord = self._node_coords[start_idx]
        if track[0] != start_coord:
            track.insert(0, start_coord)
        if track[-1] != start_coord:
            track.append(start_coord)

        total_edge_m = sum(edge_lengths)
        length_m = total_edge_m if total_edge_m > 0 else path_length_m(track)
        if length_m <= 0:
            return None

        green_frac = sum(green_lengths) / length_m
        unpaved_frac = sum(unpaved_lengths) / length_m
        narrowest_m = min(width_values) if width_values else None
        width_estimated_frac = min(1.0, sum(width_estimated_lengths) / length_m)

        counts: Counter[tuple[int, int]] = Counter()
        repeated_m = 0.0
        for edge, seg_len in zip(traversed_edges, edge_lengths, strict=False):
            counts[edge] += 1
            if counts[edge] > 1:
                repeated_m += seg_len
        overlap_frac = repeated_m / length_m

        max_dist_m = float(
            np.max(
                ox.distance.great_circle(
                    start_coord.lat,
                    start_coord.lon,
                    np.fromiter((pt.lat for pt in track), dtype=np.float64, count=len(track)),
                    np.fromiter((pt.lon for pt in track), dtype=np.float64, count=len(track)),
                )
            )
        )
        turn_metrics = compute_turn_metrics(track, length_m)

        simplified_track = _thin_track(track, max_points)
        simplified_track[0] = start_coord
        simplified_track[-1] = start_coord

        if profile == LoopProfile.NATURE:
            score = green_frac + 0.50 * unpaved_frac - 0.50 * overlap_frac
        elif profile == LoopProfile.MIXED:
            score = 0.55 * green_frac + 0.25 * unpaved_frac - 0.45 * overlap_frac
        else:
            reach_ratio = max_dist_m / max(target_km * 1000.0, 1.0)
            score = reach_ratio - 0.15 * overlap_frac
        if turn_metrics is not None:
            score -= _TURN_SCORE_WEIGHT * self._straightness * turn_metrics.turns_per_km

        small_loops = 0
        judged = max(self._tolerance, _SHAPE_CHECK_TOLERANCE) + 1e-9
        if abs(length_m / (target_km * 1000.0) - 1.0) <= judged:
            xy, levels = route_shape(self._graph, route_node_ids)
            small_loops = len(
                find_small_loops(
                    xy,
                    allow_out_and_back=profile == LoopProfile.FAR,
                    levels=levels,
                    water=water_index(self._graph),
                )
            )
            score -= _SMALL_LOOP_SCORE * small_loops

        crosses_border, border_paved = self._border_crossed(
            profile_graph, route_nodes, route_edges
        )
        route = Route(
            track=simplified_track,
            waypoints=[Waypoint("Start/Finish", start_coord)],
            length_m=length_m,
        )
        return LoopCandidate(
            profile=profile,
            target_km=target_km,
            route=route,
            length_km=length_m / 1000.0,
            green_share_pct=green_frac * 100.0,
            unpaved_share_pct=unpaved_frac * 100.0,
            max_distance_from_start_km=max_dist_m / 1000.0,
            overlap_pct=overlap_frac * 100.0,
            score=score,
            unique_edges=frozenset(traversed_edges),
            hotspots_used=hotspots_used,
            narrowest_m=narrowest_m,
            width_estimated_pct=width_estimated_frac * 100.0,
            turns_per_km=None if turn_metrics is None else turn_metrics.turns_per_km,
            sharp_turns_per_km=None if turn_metrics is None else turn_metrics.sharp_turns_per_km,
            node_ids=tuple(route_node_ids),
            expected_stop_s=expected_stop_s,
            learned_items_used=(
                sum(int(profile_graph.node_items[i]) for i in learned_nodes_seen)
                + sum(int(profile_graph.edge_items[e]) for e in learned_edges_seen)
            ),
            small_loops=small_loops,
            crosses_border=crosses_border,
            border_paved=border_paved,
        )

    def _find_green_hotspots(
        self,
        start_idx: int,
        target_km: float,
        max_hotspots: int = 8,
    ) -> list[int]:
        """Identify and rank spatial green-hotspot nodes at 0.15..0.45 * target_km from start."""
        target_m = target_km * 1000.0
        min_dist = 0.15 * target_m
        max_dist = 0.45 * target_m

        dists = np.linalg.norm(self._node_xy - self._node_xy[start_idx], axis=1)
        band_indices = np.flatnonzero((dists >= min_dist) & (dists <= max_dist))
        if len(band_indices) == 0:
            return []

        band_scores = self._node_green_score[band_indices]
        if float(np.max(band_scores)) <= 0.0:
            return []

        threshold = float(np.percentile(band_scores, 95.0))
        top_indices = band_indices[(band_scores >= threshold) & (band_scores > 0.0)]
        if len(top_indices) == 0:
            return []

        cluster_groups: list[np.ndarray] = []
        if len(top_indices) == 1:
            cluster_groups = [top_indices]
        else:
            coords_xy = self._node_xy[top_indices]
            labels = DBSCAN(eps=350.0, min_samples=2).fit_predict(coords_xy)
            cluster_groups = [
                top_indices[labels == lbl]
                for lbl in sorted(set(int(x) for x in labels))
                if lbl >= 0
            ]

            if not cluster_groups:
                n_clusters = min(5, len(top_indices))
                k_labels = KMeans(
                    n_clusters=n_clusters, n_init="auto", random_state=42
                ).fit_predict(coords_xy)
                cluster_groups = [
                    top_indices[k_labels == lbl]
                    for lbl in range(n_clusters)
                    if np.any(k_labels == lbl)
                ]
            elif len(cluster_groups) == 1 and len(top_indices) >= 6:
                spread = float(np.max(np.ptp(coords_xy, axis=0)))
                if spread > 450.0:
                    n_sub = min(4, len(top_indices) // 2)
                    k_labels = KMeans(n_clusters=n_sub, n_init="auto", random_state=42).fit_predict(
                        coords_xy
                    )
                    sub_groups = [
                        top_indices[k_labels == lbl]
                        for lbl in range(n_sub)
                        if np.any(k_labels == lbl)
                    ]
                    cluster_groups.extend(sub_groups)

        ranked_by_node: dict[int, float] = {}
        for grp in cluster_groups:
            weights = self._node_green_score[grp]
            total_green = float(np.sum(weights))
            if total_green <= 0.0:
                continue
            centroid = np.average(self._node_xy[grp], axis=0, weights=weights)
            snapped = self._nearest_via_idx(centroid)
            if snapped == start_idx:
                continue
            prev_score = ranked_by_node.get(snapped, 0.0)
            if total_green > prev_score:
                ranked_by_node[snapped] = total_green

        sorted_nodes = [
            node_idx
            for node_idx, _ in sorted(ranked_by_node.items(), key=lambda kv: kv[1], reverse=True)
        ]

        selected: list[int] = []
        for node_idx in sorted_nodes:
            if all(
                float(np.linalg.norm(self._node_xy[node_idx] - self._node_xy[prev])) >= 150.0
                for prev in selected
            ):
                selected.append(node_idx)
                if len(selected) >= max_hotspots:
                    break

        if not selected and sorted_nodes:
            selected = sorted_nodes[:max_hotspots]
        return selected

    def _bearing_from_start(self, start_idx: int, node_idx: int) -> float:
        dx = float(self._node_xy[node_idx, 0] - self._node_xy[start_idx, 0])
        dy = float(self._node_xy[node_idx, 1] - self._node_xy[start_idx, 1])
        return math.atan2(dy, dx)

    def _order_via_by_bearing(self, start_idx: int, via_nodes: Sequence[int]) -> list[int]:
        ordered = sorted(via_nodes, key=lambda idx: self._bearing_from_start(start_idx, idx))
        if len(ordered) == 2:
            a0 = self._bearing_from_start(start_idx, ordered[0])
            a1 = self._bearing_from_start(start_idx, ordered[1])
            if (a1 - a0) % (2.0 * math.pi) > math.pi:
                ordered.reverse()
        return ordered

    def _detour_candidates_for_short_loop(
        self,
        cand: LoopCandidate,
        via_indices: Sequence[int],
        start_idx: int,
        hotspots_used: int,
        profile_graph: _ProfileGraph,
        start_predecessors: np.ndarray,
        profile: LoopProfile,
        target_km: float,
        seen_via: set[tuple[int, ...]],
    ) -> list[tuple[list[int], LoopCandidate]]:
        """Insert a high-green detour node near the path to lengthen a short loop."""
        target_m = target_km * 1000.0
        pts = cand.route.track
        if len(pts) < 2:
            return []

        step = max(1, len(pts) // 50)
        sampled = pts[::step]
        track_xy = np.array(
            [[pt.lon * self._kx, pt.lat * self._ky] for pt in sampled],
            dtype=np.float64,
        )
        min_dists = scipy.spatial.distance.cdist(self._node_xy, track_xy).min(axis=1)

        excluded = set(via_indices) | {start_idx}
        max_offset = max(600.0, 0.25 * target_m)
        mask = (min_dists >= 150.0) & (min_dists <= max_offset) & (self._node_green_score > 0.0)
        through = np.zeros(len(mask), dtype=bool)
        through[self._through_idx] = True
        mask &= through
        for idx in excluded:
            mask[idx] = False

        cand_nodes = np.flatnonzero(mask)
        if len(cand_nodes) == 0:
            return []

        top_order = np.argsort(self._node_green_score[cand_nodes])[::-1][:2]
        detour_nodes = [int(cand_nodes[i]) for i in top_order]

        extended: list[tuple[list[int], LoopCandidate]] = []
        seq_nodes = [start_idx, *via_indices, start_idx]

        for d_idx in detour_nodes:
            d_xy = self._node_xy[d_idx]
            best_insert_pos = len(via_indices)
            best_leg_dist = float("inf")
            for pos, (u_idx, v_idx) in enumerate(zip(seq_nodes, seq_nodes[1:], strict=False)):
                mid_xy = 0.5 * (self._node_xy[u_idx] + self._node_xy[v_idx])
                dist = float(np.linalg.norm(d_xy - mid_xy))
                if dist < best_leg_dist:
                    best_leg_dist = dist
                    best_insert_pos = pos

            new_via = list(via_indices)
            new_via.insert(best_insert_pos, d_idx)
            key = tuple(new_via)
            if key in seen_via:
                continue
            seen_via.add(key)

            detour_cand = self._evaluate_leg_sequence(
                profile_graph,
                new_via,
                start_idx,
                start_predecessors,
                profile,
                target_km,
                hotspots_used=hotspots_used,
            )
            if detour_cand is not None:
                extended.append((new_via, detour_cand))

        return extended

    def _generate_hotspot_candidates(
        self,
        profile_graph: _ProfileGraph,
        start_idx: int,
        start_predecessors: np.ndarray,
        profile: LoopProfile,
        target_km: float,
        tolerance: float,
    ) -> list[LoopCandidate]:
        """Generate loop candidates visiting ranked green hotspots at 0.15..0.45 * target_km."""
        hotspots = self._find_green_hotspots(start_idx, target_km, max_hotspots=8)
        if not hotspots:
            return []

        target_m = target_km * 1000.0
        min_m = target_m * (1.0 - tolerance)
        max_m = target_m * (1.0 + tolerance)

        seen_via: set[tuple[int, ...]] = set()
        in_tolerance: list[LoopCandidate] = []
        short_candidates: list[tuple[list[int], int, LoopCandidate]] = []
        long_candidates: list[tuple[list[int], int]] = []

        def evaluate(via: Sequence[int], hotspots_used: int) -> LoopCandidate | None:
            key = tuple(via)
            if key in seen_via:
                return None
            seen_via.add(key)
            cand = self._evaluate_leg_sequence(
                profile_graph,
                via,
                start_idx,
                start_predecessors,
                profile,
                target_km,
                hotspots_used=hotspots_used,
            )
            if cand is None:
                return None
            actual_m = cand.route.length_m
            if min_m <= actual_m <= max_m:
                in_tolerance.append(cand)
            elif actual_m < min_m:
                short_candidates.append((list(via), hotspots_used, cand))
            else:
                long_candidates.append((list(via), hotspots_used))
            return cand

        for h in hotspots:
            evaluate([h], hotspots_used=1)

        pair_pool = hotspots[:6]
        for h_a, h_b in itertools.combinations(pair_pool, 2):
            ordered = self._order_via_by_bearing(start_idx, (h_a, h_b))
            evaluate(ordered, hotspots_used=2)

        if len(in_tolerance) < 4 and len(hotspots) >= 3:
            for h_a, h_b, h_c in itertools.islice(itertools.combinations(hotspots[:5], 3), 6):
                ordered = self._order_via_by_bearing(start_idx, (h_a, h_b, h_c))
                evaluate(ordered, hotspots_used=3)

        # If a multi-hotspot loop is too long, drop one hotspot at a time
        for via, used_count in long_candidates:
            if len(via) >= 2:
                for drop_idx in range(len(via)):
                    reduced = via[:drop_idx] + via[drop_idx + 1 :]
                    evaluate(reduced, hotspots_used=max(1, used_count - 1))

        # If a loop is too short, add another hotspot or a green detour near the path
        for via, used_count, cand in short_candidates:
            if len(via) < 3:
                for extra_h in hotspots[:5]:
                    if extra_h in via:
                        continue
                    extended_via = self._order_via_by_bearing(start_idx, (*via, extra_h))
                    evaluate(extended_via, hotspots_used=used_count + 1)
                    break

            for det_via, det_cand in self._detour_candidates_for_short_loop(
                cand,
                via,
                start_idx,
                used_count,
                profile_graph,
                start_predecessors,
                profile,
                target_km,
                seen_via,
            ):
                actual_m = det_cand.route.length_m
                if min_m <= actual_m <= max_m:
                    in_tolerance.append(det_cand)
                elif actual_m < min_m and len(det_via) < 4:
                    for _, det2_cand in self._detour_candidates_for_short_loop(
                        det_cand,
                        det_via,
                        start_idx,
                        used_count,
                        profile_graph,
                        start_predecessors,
                        profile,
                        target_km,
                        seen_via,
                    ):
                        if min_m <= det2_cand.route.length_m <= max_m:
                            in_tolerance.append(det2_cand)

        return in_tolerance

    def _generate_ring_candidates(
        self,
        profile_graph: _ProfileGraph,
        start_idx: int,
        start_coord: Coordinate,
        start_predecessors: np.ndarray,
        profile: LoopProfile,
        target_km: float,
        tolerance: float,
    ) -> list[LoopCandidate]:
        target_m = target_km * 1000.0
        candidates: list[LoopCandidate] = []

        for bearing_offset in _BEARINGS_DEG:
            radius_m = max(80.0, target_m / (2.0 * math.pi * 1.25))
            best_in_tol: LoopCandidate | None = None

            for _ in range(8):
                via_indices = [
                    self._via_idx(
                        _destination_point(start_coord, (bearing_offset + k * 120) % 360, radius_m)
                    )
                    for k in range(3)
                ]
                cand = self._evaluate_leg_sequence(
                    profile_graph,
                    via_indices,
                    start_idx,
                    start_predecessors,
                    profile,
                    target_km,
                    hotspots_used=0,
                )
                if cand is None:
                    radius_m *= 0.85
                    continue

                actual_m = cand.route.length_m
                rel_err = abs(actual_m - target_m) / target_m
                if rel_err <= tolerance:
                    if best_in_tol is None or cand.score > best_in_tol.score:
                        best_in_tol = cand
                    break

                if actual_m > 1.0:
                    scale = max(0.3, min(3.0, target_m / actual_m))
                    radius_m = max(50.0, radius_m * scale)
                else:
                    radius_m *= 1.8

            if best_in_tol is not None:
                candidates.append(best_in_tol)

        return candidates

    def _generate_far_candidates(
        self,
        profile_graph: _ProfileGraph,
        start_idx: int,
        start_coord: Coordinate,
        start_predecessors: np.ndarray,
        target_km: float,
        tolerance: float,
    ) -> list[LoopCandidate]:
        target_m = target_km * 1000.0
        candidates: list[LoopCandidate] = []
        longest_m = target_m * (1.0 + tolerance)
        reach = self._reach(profile_graph, start_idx)
        out_m = self._out_lengths(profile_graph, start_idx, start_predecessors)

        @functools.cache
        def evaluate(
            via: tuple[int, ...], direct: tuple[int, ...] = (), mirror: bool = False
        ) -> LoopCandidate | None:
            """The searches below come back to the same turning points again and again."""
            return self._evaluate_leg_sequence(
                profile_graph,
                via,
                start_idx,
                start_predecessors,
                LoopProfile.FAR,
                target_km,
                direct=direct,
                mirror=mirror,
            )

        for bearing in _BEARINGS_DEG:
            lo = 0.0
            hi = target_m * 0.52
            best_in_tol: LoopCandidate | None = None

            for _ in range(12):
                mid = 0.5 * (lo + hi)
                via_idx = self._via_idx(_destination_point(start_coord, bearing, mid))
                if _longer(out_m(via_idx) + float(reach.home[via_idx]), longest_m):
                    hi = mid  # too long whatever the way home: no need to look for one
                    continue
                cand = evaluate((via_idx,))
                if cand is None:
                    hi = mid
                    continue

                actual_m = cand.route.length_m
                if abs(actual_m - target_m) / target_m <= tolerance:
                    if (
                        best_in_tol is None
                        or cand.max_distance_from_start_km > best_in_tol.max_distance_from_start_km
                    ):
                        best_in_tol = cand

                if actual_m < target_m:
                    lo = mid
                else:
                    hi = mid

            if best_in_tol is not None:
                candidates.append(best_in_tol)

        candidates.extend(
            self._generate_border_candidates(
                profile_graph, start_idx, start_coord, target_km, tolerance, evaluate, out_m
            )
        )
        return candidates

    def _reach(self, pg: _ProfileGraph, start_idx: int) -> _Reach:
        if pg.reach is None:
            lengths = self._length_csr(pg)
            out, preds = scipy.sparse.csgraph.dijkstra(
                lengths, directed=True, indices=start_idx, return_predecessors=True
            )
            home = scipy.sparse.csgraph.dijkstra(lengths.T.tocsr(), indices=start_idx)
            pg.reach = _Reach(out, preds, home)
        return pg.reach

    @staticmethod
    def _length_csr(pg: _ProfileGraph) -> scipy.sparse.csr_matrix:
        csr = pg.base_csr
        return scipy.sparse.csr_matrix(
            (np.maximum(pg.edge_length, 0.01), csr.indices, csr.indptr), shape=csr.shape
        )

    def _out_lengths(
        self, pg: _ProfileGraph, start_idx: int, start_predecessors: np.ndarray
    ) -> Callable[[int], float]:
        """Length of the way a loop takes from the start to its first via point.

        That way is known without a search (infinite: there is none), and with the shortest way
        home it tells which turning points are too far.
        """

        @functools.cache
        def length(via_idx: int) -> float:
            if via_idx == start_idx:
                return 0.0
            if self._edge_graph is None:
                path = self._reconstruct_path(start_predecessors, start_idx, via_idx)
            elif self._edge_start is None:
                path = None
            else:
                path = self._edge_graph.path_to(self._edge_start, via_idx)
            if path is None:
                return math.inf
            steps = zip(path, path[1:], strict=False)
            return float(sum(pg.edge_length[pg.edge_idx_map[step]] for step in steps))

        return length

    def _turning_points(self, nodes: np.ndarray) -> np.ndarray:
        """Turn back in a dead end only when there is nothing else."""
        through = np.zeros(len(self._node_ids), dtype=bool)
        through[self._through_idx] = True
        return nodes[through[nodes]] if through[nodes].any() else nodes

    def _nearest_entries(
        self, pg: _ProfileGraph, start_idx: int, reach_m: float
    ) -> list[_BorderEntry]:
        """Ways over the border within reach, paved ones first, then the nearest.

        Behind each lie the nodes whose shortest way from the start leads over it.
        """
        assert self._abroad is not None
        abroad = self._abroad.nodes
        reach = self._reach(pg, start_idx)
        dist, preds = reach.out, reach.out_preds
        entry = np.full(len(dist), -1, dtype=np.int64)  # CSR position of the way over the border
        behind: dict[int, list[int]] = {}
        order = np.argsort(dist, kind="stable")
        for idx in order[: int((dist <= reach_m).sum())].tolist():
            before = int(preds[idx])
            if before < 0:
                continue
            entry[idx] = entry[before]
            if entry[idx] < 0:
                pos = pg.edge_idx_map[(before, idx)]
                if pos in pg.edge_border:
                    entry[idx] = pos
            if entry[idx] >= 0 and abroad[idx]:
                behind.setdefault(int(entry[idx]), []).append(idx)
        ranked = sorted(behind, key=lambda pos: (bool(pg.edge_unpaved[pos]), dist[behind[pos][0]]))
        nearest = []
        for pos in ranked[:_BORDER_ENTRIES]:
            nodes = self._turning_points(np.asarray(behind[pos], dtype=np.int64))
            nearest.append(_BorderEntry(nodes, dist[nodes]))
        return nearest

    def _paved_entries(
        self, pg: _ProfileGraph, start_idx: int, reach_m: float
    ) -> list[_BorderEntry]:
        """The nearest paved ways over the border with everything behind them: the shortest way
        may well lead over a field path next to them."""
        assert self._abroad is not None
        abroad, beyond_line = self._abroad.nodes, self._abroad.beyond
        dist = self._reach(pg, start_idx).out
        csr = pg.base_csr
        tails = np.repeat(np.arange(csr.shape[0]), np.diff(csr.indptr))
        over = [
            (float(dist[tails[pos]] + pg.edge_length[pos]), int(tails[pos]), int(csr.indices[pos]))
            for pos in pg.edge_border
            if not pg.edge_unpaved[pos]
            and beyond_line[csr.indices[pos]]
            and not beyond_line[tails[pos]]
        ]
        lengths = self._length_csr(pg)
        paved = []
        for so_far, home_end, far_end in sorted(over)[:_BORDER_PAVED_ENTRIES]:
            if so_far > reach_m:
                break
            beyond = scipy.sparse.csgraph.dijkstra(
                lengths, directed=True, indices=far_end, limit=reach_m - so_far
            )
            nodes = np.flatnonzero(np.isfinite(beyond) & abroad)
            if not len(nodes):
                continue
            nodes = self._turning_points(nodes[np.argsort(beyond[nodes], kind="stable")])
            paved.append(_BorderEntry(nodes, so_far + beyond[nodes], (home_end, far_end)))
        return paved

    def _generate_border_candidates(
        self,
        profile_graph: _ProfileGraph,
        start_idx: int,
        start_coord: Coordinate,
        target_km: float,
        tolerance: float,
        evaluate: Callable[..., LoopCandidate | None],
        out_m: Callable[[int], float],
    ) -> list[LoopCandidate]:
        """Far loops that turn back behind a state border (none without a border near by)."""
        if self._abroad is None:
            return []
        target_m = target_km * 1000.0
        reach_m = 0.5 * target_m * (1.0 + tolerance)
        longest_m = target_m * (1.0 + tolerance)
        reach = self._reach(profile_graph, start_idx)
        nearest = self._nearest_entries(profile_graph, start_idx, reach_m)
        too_short: list[int] = []  # turning points whose loop needs a longer way home

        def fits(cand: LoopCandidate) -> bool:
            in_length = abs(cand.route.length_m - target_m) / target_m <= tolerance
            return (
                in_length and cand.crosses_border is not None and self._passes_hard_rules(cand)
            )

        def too_long(entry: _BorderEntry, at: int) -> bool:
            """A loop home another way is too long already by the shortest way home."""
            turn = int(entry.nodes[at])
            first = entry.via[0] if entry.via else turn
            known_m = out_m(first) + float(entry.dist[at] - reach.out[first] + reach.home[turn])
            # With small loops it is also tried there and back, which may be shorter.
            slack = max(tolerance, _SHAPE_CHECK_TOLERANCE) if entry.via else tolerance
            return _longer(known_m, target_m * (1.0 + slack))

        def farthest(entry: _BorderEntry, back_same: bool = False) -> LoopCandidate | None:
            """The loop of the wanted length that turns back farthest behind one way over."""
            lo, hi = 0.0, reach_m
            best: LoopCandidate | None = None
            tried: dict[int, bool] = {}  # turning point -> its loop was too short
            for _ in range(_BORDER_SEARCH_STEPS):
                mid = 0.5 * (lo + hi)
                at = min(int(np.searchsorted(entry.dist, mid)), len(entry.nodes) - 1)
                turn = int(entry.nodes[at])
                if turn not in tried and not back_same and too_long(entry, at):
                    tried[turn] = False
                if turn not in tried:
                    via = (*entry.via, turn, *reversed(entry.via))
                    cand = evaluate(via, direct=entry.via, mirror=back_same)
                    if entry.via and cand is not None and cand.small_loops:
                        # Laps on either side of the one way over: rather there and back.
                        cand = evaluate(via, direct=entry.via, mirror=True)
                    tried[turn] = cand is not None and cand.route.length_m < target_m
                    if cand is not None and fits(cand):
                        if (
                            best is None
                            or cand.max_distance_from_start_km > best.max_distance_from_start_km
                        ):
                            best = cand
                    elif tried[turn] and cand is not None and cand.crosses_border is not None:
                        too_short.append(turn)
                if tried[turn]:
                    lo = mid
                else:
                    hi = mid
            return best

        candidates: list[LoopCandidate] = []
        paved: list[_BorderEntry] = []
        for entry in nearest:
            if len(candidates) >= _BORDER_ENTRIES_ENOUGH:
                break
            if (best := farthest(entry)) is not None:
                candidates.append(best)
        if not any(c.border_paved for c in candidates):
            # There and back over the same paved way (a far loop may do that).
            paved = self._paved_entries(profile_graph, start_idx, reach_m)
            found = (farthest(entry) for entry in paved)
            candidates.extend(c for c in found if c is not None)
        if not candidates:
            # The next way over is too far for a loop: there and back over the only one.
            for entry in [*nearest, *paved]:
                if (best := farthest(entry, back_same=True)) is not None:
                    candidates.append(best)
                    break
        if candidates or not too_short:
            return candidates

        # The land behind the border is too small for the length: come home the long way round.
        for turn in dict.fromkeys((too_short[-1], too_short[0])):
            # _bearing_from_start counts from the east leftwards, a compass bearing does not.
            out = 90.0 - math.degrees(self._bearing_from_start(start_idx, turn))
            from_turn = scipy.sparse.csgraph.dijkstra(
                self._length_csr(profile_graph), directed=True, indices=turn
            )
            for aside in _BORDER_HOME_BEARINGS_DEG:
                lo, hi = 0.0, 0.5 * target_m
                for _ in range(_BORDER_SEARCH_STEPS):
                    mid = 0.5 * (lo + hi)
                    point = _destination_point(start_coord, (out + aside) % 360.0, mid)
                    via_idx = self._via_idx(point)
                    known_m = out_m(turn) + float(from_turn[via_idx] + reach.home[via_idx])
                    cand = None if _longer(known_m, longest_m) else evaluate((turn, via_idx))
                    if cand is not None and fits(cand):
                        candidates.append(cand)
                        break
                    if cand is not None and cand.route.length_m < target_m:
                        lo = mid
                    else:
                        hi = mid
        return candidates

    @staticmethod
    def _filter_by_reach_ratio(
        candidates: list[LoopCandidate],
        min_reach_ratio: float,
    ) -> tuple[list[LoopCandidate], int]:
        if min_reach_ratio <= 0.0:
            return candidates, 0
        kept: list[LoopCandidate] = []
        rejected = 0
        for cand in candidates:
            reach_ratio = (
                cand.max_distance_from_start_km / cand.length_km
                if cand.length_km > 0.0
                else 0.0
            )
            if reach_ratio < min_reach_ratio:
                rejected += 1
            else:
                kept.append(cand)
        return kept, rejected

    @staticmethod
    def _shared_edge_ratio(a: LoopCandidate, b: LoopCandidate) -> float:
        denom = min(len(a.unique_edges), len(b.unique_edges))
        if denom == 0:
            return 0.0
        return len(a.unique_edges & b.unique_edges) / denom

    @staticmethod
    def _score_terrain(
        candidates: list[LoopCandidate], terrain: str, climb_of: ClimbOf
    ) -> tuple[list[LoopCandidate], bool]:
        """Shift the scores towards flat or hilly loops; unchanged when any climb is unknown.

        Returns the candidates and whether the terrain was taken into account.
        """
        if terrain == "any" or not candidates:
            return candidates, False
        sign = -1.0 if terrain == "flat" else 1.0
        shifted: list[LoopCandidate] = []
        for cand in candidates:
            try:
                ascent = climb_of(cand.route.track)
            except Exception:  # noqa: BLE001 - elevation is a nicety, never a failed job
                logger.warning("Climb of a candidate could not be computed", exc_info=True)
                ascent = None
            if ascent is None:
                # Mixing known and unknown climbs would rank by data coverage, not by terrain.
                return candidates, False
            per_km = min(ascent / max(cand.length_km, 0.1), _TERRAIN_CAP_M_PER_KM)
            shifted.append(
                replace(cand, score=cand.score + sign * _TERRAIN_SCORE_PER_M_PER_KM * per_km)
            )
        return shifted, True

    @classmethod
    def _select_variants(
        cls,
        candidates: list[LoopCandidate],
        variants: int,
    ) -> list[LoopCandidate]:
        """The best loops that differ enough. When a far loop crosses the border, one such is
        always among them, on a paved crossing if there is one (the owner's wish)."""
        ordered = sorted(candidates, key=lambda c: c.score, reverse=True)
        chosen: list[LoopCandidate] = []
        over = [c for c in ordered if c.profile == LoopProfile.FAR and c.crosses_border]
        if over:
            chosen.append(max(over, key=lambda c: (c.border_paved, c.score)))
        for cand in ordered:
            if len(chosen) >= variants:
                break
            if all(cls._shared_edge_ratio(cand, prev) < _MAX_SHARED_EDGE_RATIO for prev in chosen):
                chosen.append(cand)
        return sorted(chosen, key=lambda c: c.score, reverse=True)

    def build_loops(
        self,
        start: Coordinate,
        targets_km: Sequence[float],
        profiles: Sequence[LoopProfile] = (LoopProfile.NATURE, LoopProfile.MIXED, LoopProfile.FAR),
        variants: int = 2,
        tolerance: float = 0.07,
        min_reach_ratio: float = 0.12,
        progress_cb: Callable[[str, float, str], None] | None = None,
        min_path_width_m: float = 0.0,
        avoid_soft_surfaces: bool = False,
        straightness: int = 1,
        learned: LearnedModel | None = None,
        terrain: str = "any",
        climb_of: ClimbOf | None = None,
    ) -> list[LoopResult]:
        """Generate and select diverse running loops for each profile and target distance.

        min_path_width_m (0 = off, max 6) and avoid_soft_surfaces remove edges from the routing
        graph for all profiles; the start must be within 300 m of a street that is left. The loops
        start at its nearest junction; when that is far, `notes` says so (Czech, for the runner).

        straightness (0..3) adds turn penalties to the routing: 0 keeps plain node-based routing,
        1 to 3 route on directed edges and make turns progressively more expensive.

        learned, when given, makes the planner avoid what earlier runs taught it: edges get a
        multiplier, nodes an expected waiting cost, and permanently blocked edges are dropped.

        terrain ("any", "flat" or "hilly") with climb_of re-ranks the candidates of every profile
        and length by their climbing per kilometre before the variants are picked. Without
        elevation data the wish is skipped and a progress message says so.
        """
        if terrain not in TERRAINS:
            raise RoutingError(f"Neznámý terén: {terrain}.")
        terrain_wanted = terrain != "any" and climb_of is not None
        terrain_missed = False
        if any(not float(t) > 0.0 for t in targets_km):
            raise RoutingError("Délka trasy musí být větší než nula.")
        self._learned = learned if learned is not None and not learned.is_empty else None
        if not 0 <= straightness <= _MAX_STRAIGHTNESS:
            raise RoutingError(f"Hladkost tras musí být v rozmezí 0 až {_MAX_STRAIGHTNESS}.")
        self._straightness = int(straightness)
        self._tolerance = float(tolerance)
        if not 0.0 <= min_path_width_m <= MAX_MIN_PATH_WIDTH_M:
            raise RoutingError(
                f"Minimální šířka cesty musí být v rozmezí 0 až {MAX_MIN_PATH_WIDTH_M:g} m."
            )
        width_limited = min_path_width_m > 0.0 or avoid_soft_surfaces
        t_total = time.perf_counter()
        pad_m = (
            max(1200.0, max(float(t) for t in targets_km) * 1000.0 * 0.65 * (1.0 + tolerance))
            if targets_km
            else None
        )
        area = self._area(start, pad_m, min_path_width_m, avoid_soft_surfaces)
        parts = _map_parts(area, start)
        # A park by the start may hold the short loops while the long ones need the town next to
        # it: every length is planned in the part of the map that is big enough for it.
        plan: list[tuple[_MapPart, list[float]]] = []
        for target_km in targets_km:
            part = _choose_part(area, parts, float(target_km) * 1000.0)
            lengths = next((km for known, km in plan if known is part), None)
            if lengths is None:
                plan.append((part, [target_km]))
            else:
                lengths.append(target_km)
        self.notes = []

        def stages() -> Iterator[tuple[LoopProfile, list[float], int]]:
            """Every profile in every part planned in, with the planner ready for that part."""
            for part, lengths in plan:
                self._use_part(area, part)
                start_idx = self._start_idx(start)
                self._abroad = find_abroad(self._graph, self._node_ids, start_idx, start)
                self._check_start(part, width_limited)
                snap_m = haversine(start, self._node_coords[start_idx])
                if width_limited and progress_cb is not None:
                    progress_cb(
                        "routing",
                        completed_tasks / total_tasks,
                        f"Start přichycen na vyhovující cestu ve vzdálenosti {snap_m:.0f} m.",
                    )
                for profile in profiles:
                    yield profile, lengths, start_idx
                if snap_m > _START_NOTE_M and any(r.target_km in lengths for r in results):
                    which = " / ".join(_cs(km) for km in lengths)
                    self.notes.append(
                        (f"Délka {which} km: o" if len(plan) > 1 else "O")
                        + f"kruh začíná až na křižovatce {snap_m:.0f} m od zvoleného startu. "
                        "Cesta k ní není v délce trasy."
                    )

        results: list[LoopResult] = []
        total_rejected_reach = 0
        total_tasks = max(1, len(profiles) * len(targets_km))
        completed_tasks = 0

        for profile, part_targets, start_idx in stages():
            start_coord = self._node_coords[start_idx]
            t_prof = time.perf_counter()
            pg = self._prepare_profile_graph(profile)
            _, start_preds = scipy.sparse.csgraph.dijkstra(
                pg.base_csr,
                directed=True,
                indices=start_idx,
                return_predecessors=True,
            )
            self._activate_edge_routing(
                pg, profile, start_idx, min_path_width_m, avoid_soft_surfaces, progress_cb
            )
            for target_km in part_targets:
                if progress_cb is not None:
                    progress_cb(
                        "routing",
                        completed_tasks / total_tasks,
                        f"Hledám trasy {_PROFILE_CS[profile]} ({_cs(target_km)} km)…",
                    )
                if profile == LoopProfile.FAR:
                    cands = self._generate_far_candidates(
                        pg, start_idx, start_coord, start_preds, target_km, tolerance
                    )
                elif profile == LoopProfile.NATURE:
                    hotspot_cands = self._generate_hotspot_candidates(
                        pg, start_idx, start_preds, profile, target_km, tolerance
                    )
                    cands, rejected = self._filter_by_reach_ratio(hotspot_cands, min_reach_ratio)
                    if not cands:
                        ring_cands = self._generate_ring_candidates(
                            pg, start_idx, start_coord, start_preds, profile, target_km, tolerance
                        )
                        cands, ring_rejected = self._filter_by_reach_ratio(
                            ring_cands, min_reach_ratio
                        )
                        rejected += ring_rejected
                    total_rejected_reach += rejected
                    logger.info(
                        "Profile %s (%.1f km): rejected %d candidate(s) with reach ratio < %.2f",
                        profile.value,
                        target_km,
                        rejected,
                        min_reach_ratio,
                    )
                else:
                    hotspot_cands = self._generate_hotspot_candidates(
                        pg, start_idx, start_preds, profile, target_km, tolerance
                    )
                    ring_cands = self._generate_ring_candidates(
                        pg, start_idx, start_coord, start_preds, profile, target_km, tolerance
                    )
                    cands, rejected = self._filter_by_reach_ratio(
                        hotspot_cands + ring_cands, min_reach_ratio
                    )
                    total_rejected_reach += rejected
                    logger.info(
                        "Profile %s (%.1f km): rejected %d candidate(s) with reach ratio < %.2f",
                        profile.value,
                        target_km,
                        rejected,
                        min_reach_ratio,
                    )

                completed_tasks += 1
                if self._straightness >= _MAX_STRAIGHTNESS:
                    cands = self._keep_border_loop(cands, self._reject_sharp_turn_candidates(cands))
                if terrain_wanted and climb_of is not None:
                    cands, terrain_used = self._score_terrain(cands, terrain, climb_of)
                    terrain_missed = terrain_missed or (bool(cands) and not terrain_used)
                cands = self._keep_border_loop(cands, self._fewest_small_loops(cands, variants))
                picked = self._select_variants(cands, variants)
                while picked and not all(self._passes_hard_rules(c) for c in picked):
                    cands = [c for c in cands if self._passes_hard_rules(c)]
                    picked = self._select_variants(cands, variants)
                if not picked:
                    logger.warning(
                        "No loop within %.0f%% tolerance for profile=%s target=%.1f km",
                        tolerance * 100,
                        profile.value,
                        target_km,
                    )
                    continue

                km_str = _km_label(target_km)
                for idx, cand in enumerate(picked, start=1):
                    results.append(
                        LoopResult(
                            file_name=f"{profile.value}_{km_str}km_{idx}.gpx",
                            profile=cand.profile,
                            target_km=cand.target_km,
                            variant_index=idx,
                            route=cand.route,
                            length_km=cand.length_km,
                            green_share_pct=cand.green_share_pct,
                            unpaved_share_pct=cand.unpaved_share_pct,
                            max_distance_from_start_km=cand.max_distance_from_start_km,
                            overlap_pct=cand.overlap_pct,
                            hotspots_used=cand.hotspots_used,
                            narrowest_m=cand.narrowest_m,
                            width_estimated_pct=cand.width_estimated_pct,
                            turns_per_km=cand.turns_per_km,
                            sharp_turns_per_km=cand.sharp_turns_per_km,
                            node_ids=cand.node_ids,
                            expected_stop_s=cand.expected_stop_s,
                            learned_items_used=cand.learned_items_used,
                            score=cand.score,
                            small_loops=cand.small_loops,
                            crosses_border=cand.crosses_border,
                        )
                    )

            prof_elapsed = time.perf_counter() - t_prof
            logger.info("Routing profile %s finished in %.2fs", profile.value, prof_elapsed)
            if progress_cb is not None:
                progress_cb(
                    "routing",
                    completed_tasks / total_tasks,
                    f"Trasy {_PROFILE_CS[profile]}: hotovo za {_cs(prof_elapsed)} s",
                )

        self._edge_graph = None
        self._edge_start = None

        if min_reach_ratio > 0.0 and any(p != LoopProfile.FAR for p in profiles):
            logger.info(
                "Total candidates rejected by --min-reach-ratio (%.2f): %d",
                min_reach_ratio,
                total_rejected_reach,
            )

        profile_order = {
            LoopProfile.NATURE: 0,
            LoopProfile.MIXED: 1,
            LoopProfile.FAR: 2,
        }
        results.sort(
            key=lambda r: (
                profile_order.get(r.profile, 99),
                -r.green_share_pct,
                r.max_distance_from_start_km,
                r.target_km,
                r.variant_index,
            )
        )
        total_elapsed = time.perf_counter() - t_total
        logger.info("Routing completed %d loop(s) in %.2fs", len(results), total_elapsed)
        if progress_cb is not None:
            if not results and width_limited:
                progress_cb(
                    "routing", 1.0, width_limit_hint(min_path_width_m, avoid_soft_surfaces)
                )
            else:
                progress_cb(
                    "routing", 1.0, f"Nalezené trasy: {len(results)} (za {_cs(total_elapsed)} s)"
                )
            used = sum(r.learned_items_used for r in results)
            if self._learned is not None and used:
                progress_cb("routing", 1.0, learning_used_hint(used))
            if terrain_missed:
                progress_cb("routing", 1.0, TERRAIN_MISSED_HINT)
        self._learned = None
        return results

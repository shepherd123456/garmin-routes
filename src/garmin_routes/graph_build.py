"""Build the walkable graph from OSM ways and apply the rules of garmin_routes.rules.

Ways join only at shared OSM nodes. On top of that:
- closed ways, ways inside closed areas and ways through closed barriers are left out;
- in the middle of a bridge or tunnel, ways on another level get their own copy of the node;
- a walkable way is cut where a motorway or trunk road runs through its node on the same level;
- restricted ways and areas stay, marked `restricted` (the planner makes them expensive);
- two nodes are joined by one edge at most and no edge returns to its own node: a ring and the
  longer of two streets between the same junctions are split at inner nodes.

The graph remembers what the route checker needs: graph.graph["closed_areas"],
graph.graph["motor_blocked"], graph.graph["mid_structures"] (nodes in the middle of a bridge or
tunnel and its levels), graph.graph["water_areas"] (ponds a small loop may go around) and the
node attribute `split` (where a ring or a parallel street was split).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field, replace
from typing import Any

import networkx as nx
import numpy as np
import shapely
from scipy.spatial import cKDTree

from garmin_routes import rules
from garmin_routes.geometry import haversine
from garmin_routes.models import Coordinate

WayNodes = list[tuple[int, float, float]]  # (node id, lon, lat)
Way = tuple[WayNodes, dict[str, str]]

KEEP_WAY_KEYS: tuple[str, ...] = (
    "highway",
    "surface",
    "tracktype",
    "smoothness",
    "sac_scale",
    "footway",
    "sidewalk",
    "name",
    "width",
    "est_width",
    "marked_trail",  # "yes" on a way of a marked trail (rules.is_trail_relation)
    *rules.WAY_RULE_KEYS,
)
_LAT_M = 110_540.0
_LON_M = 111_320.0
# Ids of nodes put in the middle of a straight street: below those of all level copies (which
# would need an OSM id over 2^43 to get here) and within the whole numbers JavaScript can hold.
_MIDPOINT_ID_BASE = 2**48
_MAX_WAY_NODES = 2**11  # OSM allows 2000 nodes on a way
_EARTH_M = 6_371_008.8
# Gaps in a stretch inside closed areas: rounding within one; between two that touch, each
# shrunk by the inset (wider where the way crosses their common fence at a slant).
_SAME_STRETCH_M = 0.5
_AREA_JOINT_M = 15.0
_ALONGSIDE_RAD = math.radians(15.0)  # two ways this near in direction do not cross


@dataclass(frozen=True, slots=True)
class Area:
    """An outline with the tags the rules read."""

    geom: Any  # shapely polygon
    tags: dict[str, str]


@dataclass(frozen=True, slots=True)
class MotorNode:
    """One node of a motorway, trunk road or slip road closed to walkers."""

    node_id: int
    lon: float
    lat: float
    kind: str  # motorway, trunk or link
    level: int
    ends: int  # 2 inside the way, 1 at its end


@dataclass(slots=True)
class MapFeatures:
    """Everything besides the ways that the rules look at."""

    areas: list[Area] = field(default_factory=list)
    barriers: dict[int, dict[str, str]] = field(default_factory=dict)
    motor_nodes: list[MotorNode] = field(default_factory=list)
    crossings: list[tuple[int, float, float]] = field(default_factory=list)  # id, lon, lat


def motor_nodes_of_way(nodes: WayNodes, tags: dict[str, str]) -> list[MotorNode]:
    """The MotorNode rows of a way, or nothing when walkers may use it."""
    kind = rules.motor_road_kind(tags)
    if kind is None or len(nodes) < 2:
        return []
    level = rules.way_level(tags)
    last = len(nodes) - 1
    return [
        MotorNode(nid, lon, lat, kind, level, 1 if i in (0, last) else 2)
        for i, (nid, lon, lat) in enumerate(nodes)
    ]


def level_node_id(node_id: int, level: int) -> int:
    """A stable stand-in id for an OSM node on another level (negative: OSM ids are positive)."""
    return -(node_id * 32 + (level + 16) % 32)


def osm_node_id(node_id: int) -> int:
    """The OSM node a graph node stands for (level copies lead back to theirs)."""
    return -node_id // 32 if -_MIDPOINT_ID_BASE < node_id < 0 else node_id


@dataclass(frozen=True, slots=True)
class _Arm:
    """One way leaving a node, as a unit vector in metres."""

    dx: float
    dy: float
    level: int
    kind: str  # bridge, tunnel or "" on the ground
    road: tuple[str, str]  # highway and name: what the pieces of one bent bridge share

    def cos(self, other: _Arm) -> float:
        return self.dx * other.dx + self.dy * other.dy

    @property
    def angle(self) -> float:
        return math.atan2(self.dy, self.dx)


def _arm(nodes: WayNodes, at: int, towards: int, tags: dict[str, str]) -> _Arm | None:
    """The arm from nodes[at] to nodes[towards]; None when they lie at one place."""
    _, lon, lat = nodes[at]
    _, lon2, lat2 = nodes[towards]
    kx = _LON_M * max(0.01, math.cos(math.radians(lat)))
    dx, dy = (lon2 - lon) * kx, (lat2 - lat) * _LAT_M
    norm = math.hypot(dx, dy)
    if norm <= 0.0:
        return None
    return _Arm(
        dx / norm,
        dy / norm,
        rules.way_level(tags),
        rules.structure_kind(tags),
        (rules.tag(tags, "highway"), rules.tag(tags, "name")),
    )


def _runs_between(under: tuple[_Arm, _Arm], a: _Arm, b: _Arm) -> bool:
    """True when the way through the node (its two arms) has a on one side and b on the other."""
    start = under[0].angle
    sector = (under[1].angle - start) % math.tau
    sides = []
    for arm in (a, b):
        turn = (arm.angle - start) % math.tau
        if min(abs(turn), abs(turn - sector), math.tau - turn) < _ALONGSIDE_RAD:
            return False  # goes on along that way, not across it
        sides.append(turn < sector)
    return sides[0] != sides[1]


def _mid_structure_levels(
    ways: Sequence[Way], levels_at: Mapping[int, set[int]]
) -> dict[int, frozenset[int]]:
    """Nodes in the middle of a bridge or tunnel -> the levels of that structure.

    A node is in the middle when a structure way passes through it, or when two structure ways
    end there and continue each other (a bridge drawn in several pieces; every piece counts,
    also one closed to walkers). Two pieces continue each other when they leave the node about
    straight on, or when they bend, are the same road and another way runs through between
    them. The pieces may have different levels if both are bridges or both tunnels. Where
    several structures meet, the one with most ends there wins, but one walkers use (levels_at:
    node -> levels of the open ways there) goes before one closed to them.
    """
    through: dict[int, Counter[int]] = defaultdict(Counter)
    ends: dict[int, list[_Arm]] = defaultdict(list)
    for nodes, tags in ways:
        if len(nodes) < 2 or not rules.is_structure(tags):
            continue
        level = rules.way_level(tags)
        for nid, _, _ in nodes[1:-1]:
            through[nid][level] += 2
        last = len(nodes) - 1
        for at, towards in ((0, 1), (last, last - 1)):
            arm = _arm(nodes, at, towards, tags)
            if arm is not None:
                ends[nodes[at][0]].append(arm)
    ends = {nid: arms for nid, arms in ends.items() if len(arms) > 1}

    # What else runs through those nodes: a way that passes, or two that continue each other.
    # Closed ones count too: a bridge over a motorway is a bridge all the same.
    passing: dict[int, list[tuple[_Arm, _Arm]]] = defaultdict(list)
    ending: dict[int, list[_Arm]] = defaultdict(list)
    for nodes, tags in ways:
        last = len(nodes) - 1
        if last < 1 or rules.joins_levels(tags):
            continue
        for i, (nid, _, _) in enumerate(nodes):
            if nid not in ends:
                continue
            before = _arm(nodes, i, i - 1, tags) if i > 0 else None
            after = _arm(nodes, i, i + 1, tags) if i < last else None
            if before is not None and after is not None:
                passing[nid].append((before, after))
            elif before is not None or after is not None:
                ending[nid].append(before or after)

    linked: dict[int, set[tuple[int, int]]] = defaultdict(set)
    for nid, arms in ends.items():
        unders = passing[nid] + [
            (g, h)
            for i, g in enumerate(ending[nid])
            for h in ending[nid][i + 1 :]
            if g.level == h.level and g.cos(h) <= rules.THROUGH_MAX_COS
        ]

        def continues(a: _Arm, b: _Arm, unders: list[tuple[_Arm, _Arm]] = unders) -> bool:
            if a.cos(b) <= rules.THROUGH_MAX_COS:
                return True
            return (
                a.cos(b) <= rules.BENT_THROUGH_MAX_COS
                and a.road == b.road
                and any(
                    u[0].level not in (a.level, b.level) and _runs_between(u, a, b)
                    for u in unders
                )
            )

        pairs = [(i, j) for i in range(len(arms)) for j in range(i + 1, len(arms))]
        alone = set(range(len(arms)))
        for level in {a.level for a in arms}:
            same = [(i, j) for i, j in pairs if arms[i].level == arms[j].level == level]
            matched = {k for i, j in same if continues(arms[i], arms[j]) for k in (i, j)}
            if matched:
                through[nid][level] += sum(a.level == level for a in arms)
                alone -= matched
        for i, j in pairs:
            a, b = arms[i], arms[j]
            if {i, j} <= alone and a.level != b.level and a.kind == b.kind and continues(a, b):
                through[nid][a.level] += 1
                through[nid][b.level] += 1
                linked[nid].add((a.level, b.level))

    found: dict[int, frozenset[int]] = {}
    for nid, levels in through.items():
        walked = levels.keys() & levels_at.get(nid, set())
        main = min(walked or levels, key=lambda lv: (-levels[lv], lv))
        group = {main}
        for pair in sorted(linked.get(nid, ())):
            if main in pair:
                group.update(pair)
        found[nid] = frozenset(group)
    return found


def _motor_rules(
    features: MapFeatures,
) -> tuple[dict[int, set[int]], set[tuple[int, int]]]:
    """(node -> levels where walkable ways are cut, (node, level) of slip-road mouths)."""
    ends: Counter[tuple[int, int]] = Counter()
    kinds: dict[tuple[int, int], set[str]] = defaultdict(set)
    where: dict[int, tuple[float, float]] = {}
    for m in features.motor_nodes:
        if m.kind in rules.CROSSABLE_MOTOR_KINDS:
            continue
        ends[(m.node_id, m.level)] += m.ends
        kinds[(m.node_id, m.level)].add(m.kind)
        where[m.node_id] = (m.lon, m.lat)
    if not ends:
        return {}, set()

    crossing_ids = {c[0] for c in features.crossings}
    tree = None
    if features.crossings:
        lat0 = features.crossings[0][2]
        kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
        tree = cKDTree([(lon * kx, lat * _LAT_M) for _, lon, lat in features.crossings])

        def near_crossing(node_id: int) -> bool:
            lon, lat = where[node_id]
            dist, _ = tree.query((lon * kx, lat * _LAT_M))
            return bool(dist <= rules.SLIP_ROAD_CROSSING_NEAR_M)
    else:

        def near_crossing(node_id: int) -> bool:
            return False

    blocked: dict[int, set[int]] = defaultdict(set)
    mouths: set[tuple[int, int]] = set()
    for (node_id, level), count in ends.items():
        marked = node_id in crossing_ids or near_crossing(node_id)
        if count >= 2:
            # The carriageway runs through: a motorway is never crossed on the level, a slip
            # road only at a marked crossing. Other roads (trunk too) are crossed anywhere.
            if "motorway" in kinds[(node_id, level)] or not marked:
                blocked[node_id].add(level)
        elif not marked:
            mouths.add((node_id, level))
    return dict(blocked), mouths


def _to_mercator(lonlat: np.ndarray) -> np.ndarray:
    """Conformal plane: every length is too long by 1 / cos(latitude), in all directions."""
    lat = np.radians(np.clip(lonlat[:, 1], -85.0, 85.0))
    return np.column_stack((np.radians(lonlat[:, 0]), np.arcsinh(np.tan(lat)))) * _EARTH_M


def _true_scale(geoms: np.ndarray) -> np.ndarray:
    """What turns a Mercator length at each geometry (lon/lat) into metres."""
    bounds = shapely.bounds(geoms)
    return np.cos(np.radians((bounds[:, 1] + bounds[:, 3]) / 2.0))


def measure_inside(lines: np.ndarray, polygons: Sequence[Any]) -> tuple[np.ndarray, np.ndarray]:
    """(share of every line inside the polygons, its longest stretch inside in metres).

    The polygons are shrunk by the inset. Where they overlap, a line counts once; a stretch
    that passes from one of them into its neighbour goes on. The result depends only on the
    line and the polygons it meets, so the planner and the checker always agree.
    """
    shares = np.zeros(len(lines), dtype=np.float64)
    longest = np.zeros(len(lines), dtype=np.float64)
    if not len(lines) or not len(polygons):
        return shares, longest
    areas = np.asarray(polygons, dtype=object)
    line_idx, area_idx = shapely.STRtree(areas).query(lines, predicate="intersects")
    if not len(line_idx):
        return shares, longest

    near, area_at = np.unique(area_idx, return_inverse=True)
    shrunk = shapely.buffer(
        shapely.transform(areas[near], _to_mercator),
        -rules.AREA_INSET_M / _true_scale(areas[near]),
    )
    met, line_at = np.unique(line_idx, return_inverse=True)
    flat = shapely.transform(lines[met], _to_mercator)
    scale = _true_scale(lines[met])
    parts = shapely.intersection(flat[line_at], shrunk[area_at])
    metres = shapely.length(parts) * scale[line_at]
    total = np.bincount(line_at, weights=metres, minlength=len(met))
    areas_met = np.bincount(line_at, weights=metres > 0.0, minlength=len(met))
    # The sum is the answer for a line in one area; only a longer stretch needs a closer look.
    closer = (areas_met > 1) | (total > rules.AREA_INSIDE_MAX_M)
    stretch = total.copy()
    pairs_of: dict[int, list[int]] = defaultdict(list)
    for pair in np.flatnonzero(closer[line_at] & (metres > 0.0)).tolist():
        pairs_of[int(line_at[pair])].append(pair)
    for k, pairs in pairs_of.items():
        spans = sorted(
            (lo * scale[k], hi * scale[k], int(area_at[pair]))
            for pair in pairs
            for lo, hi in _spans_on(flat[k], parts[pair])
        )
        total[k], stretch[k] = _measure_spans(spans)
    length = shapely.length(flat) * scale
    shares[met] = np.minimum(1.0, total / np.where(length > 0.0, length, 1.0))
    longest[met] = stretch
    return shares, longest


def _spans_on(line: Any, part: Any) -> list[tuple[float, float]]:
    """Where the pieces of a line cut by an area begin and end along it."""
    spans: list[tuple[float, float]] = []
    for piece in shapely.get_parts(part):
        length = float(piece.length)
        if length <= 0.0:
            continue
        ends = shapely.get_point(piece, [0, -1])
        spot = float(min(shapely.line_locate_point(line, ends)))
        spans.append((spot, spot + length))
    return spans


def _measure_spans(spans: Sequence[tuple[float, float, int]]) -> tuple[float, float]:
    """(metres covered, longest stretch) of sorted spans (begin, end, area)."""
    covered = longest = 0.0
    begin, end, area = spans[0]
    covered = end - begin
    for lo, hi, other in spans[1:]:
        covered += max(0.0, hi - max(lo, end))
        gap = _AREA_JOINT_M if other != area else _SAME_STRETCH_M
        if lo - end > gap:
            longest = max(longest, end - begin)
            begin = lo
        if hi >= end:
            end, area = hi, other
    return covered, max(longest, end - begin)


def outside_areas(points: Sequence[tuple[float, float]], polygons: Sequence[Any]) -> np.ndarray:
    """True for every point (lon, lat) that lies in none of the polygons."""
    outside = np.ones(len(points), dtype=bool)
    if len(points) and len(polygons):
        tree = shapely.STRtree(np.asarray(polygons, dtype=object))
        outside[tree.query(shapely.points(points), predicate="intersects")[0]] = False
    return outside


@dataclass(frozen=True, slots=True)
class _Segment:
    """A stretch of one way between two junctions: an edge of the graph."""

    nodes: WayNodes
    attrs: dict[str, Any]
    through_areas: bool
    way_id: int
    at: int  # index of its first node on the way
    way_no: int = 0  # the way among those the graph is built from (an id may be missing)

    @property
    def end(self) -> int:
        return self.at + len(self.nodes) - 1

    @property
    def is_ring(self) -> bool:
        return self.nodes[0][0] == self.nodes[-1][0]

    def part(self, first: int, last: int) -> _Segment:
        return replace(self, nodes=self.nodes[first : last + 1], at=self.at + first)

    def along(self) -> list[float]:
        """Metres from its beginning to every node."""
        metres = [0.0]
        for a, b in zip(self.nodes, self.nodes[1:], strict=False):
            metres.append(
                metres[-1]
                + haversine(Coordinate(lat=a[2], lon=a[1]), Coordinate(lat=b[2], lon=b[1]))
            )
        return metres


def _nearest_index(metres: Sequence[float], target: float, first: int, last: int) -> int:
    return min(range(first, last + 1), key=lambda i: (abs(metres[i] - target), i))


def _line(nodes: WayNodes) -> Any:
    return shapely.LineString([(lon, lat) for _, lon, lat in nodes])


def _outside_closed_areas(
    segments: Sequence[_Segment], polygons: Sequence[Any]
) -> list[_Segment]:
    """The segments no closed area shuts: mostly inside, or with a long stretch inside.

    A stretch goes on over a junction. Where neighbours on one way have only together more
    inside than AREA_INSIDE_MAX_M, the one with most of it goes, until no long stretch is left.
    """
    judged = [k for k, s in enumerate(segments) if not s.through_areas]
    if not judged or not polygons:
        return list(segments)
    shares, longest = measure_inside(
        np.array([_line(segments[k].nodes) for k in judged], dtype=object), polygons
    )
    closed: set[int] = set()
    inside_m: dict[int, float] = {}  # of what stays so far
    for k, share, stretch in zip(judged, shares.tolist(), longest.tolist(), strict=True):
        if share > rules.AREA_INSIDE_SHARE or stretch > rules.AREA_INSIDE_MAX_M:
            closed.add(k)
        elif share > 0.0:
            inside_m[k] = share * segments[k].along()[-1]
    by_way: dict[int, list[int]] = defaultdict(list)
    for k in inside_m:
        by_way[segments[k].way_no].append(k)
    for on_way in by_way.values():
        # Half the limit: a stretch also counts the gap between two areas that touch.
        while sum(inside_m[k] for k in on_way) > rules.AREA_INSIDE_MAX_M / 2.0:
            shut = _run_shut(segments, on_way, polygons)
            if not shut:
                break
            worst = max(shut, key=lambda k: inside_m[k])
            closed.add(worst)
            on_way.remove(worst)
    return [s for k, s in enumerate(segments) if k not in closed]


def _run_shut(
    segments: Sequence[_Segment], on_way: Sequence[int], polygons: Sequence[Any]
) -> list[int]:
    """Neighbouring segments of one way (in order) with a long stretch inside; [] if none."""
    runs: list[list[int]] = []
    for k in on_way:
        if runs and segments[runs[-1][-1]].end == segments[k].at:
            runs[-1].append(k)
        else:
            runs.append([k])
    first, last = segments[runs[0][0]], segments[runs[-1][-1]]
    if len(runs) > 1 and first.at == 0 and first.nodes[0][0] == last.nodes[-1][0]:
        runs[0] = runs.pop() + runs[0]  # a closed way goes on over its first node
    for run in runs:
        nodes = list(segments[run[0]].nodes)
        for k in run[1:]:
            nodes += segments[k].nodes[1:]
        if nodes[0][0] == nodes[-1][0]:  # a whole ring: measured from a node outside
            free = np.flatnonzero(outside_areas([(x, y) for _, x, y in nodes], polygons))
            at = int(free[0]) if len(free) else 0
            nodes = [*nodes[at:-1], *nodes[: at + 1]]
        elif len(run) == 1:
            continue  # measured already
        _, longest = measure_inside(np.array([_line(nodes)], dtype=object), polygons)
        if longest[0] > rules.AREA_INSIDE_MAX_M:
            return run
    return []


def _without_parallels(segments: Sequence[_Segment]) -> tuple[list[_Segment], set[int]]:
    """Split rings and parallel streets so that at most one segment joins two nodes.

    The planner and the run matcher know an edge by its two nodes: of two streets between the
    same junctions they would see one, and a ring that returns to its only junction not at all.
    The shorter street keeps its pair of nodes (what runs taught about the pair was learned on
    it); the others get one of their own OSM nodes in the middle as a graph node. Such a node
    lies on no other way, or the segment would end there. A straight street has none and gets a
    midpoint, whose id comes from the way and the place on it. Returns the nodes of the splits
    too: the checker puts the parts together again before it judges them.
    """
    opened: list[_Segment] = []
    splits: set[int] = set()
    for seg in segments:
        last = len(seg.nodes) - 1
        if not seg.is_ring:
            opened.append(seg)
        elif last == 2:  # out to one node and back along the same line
            opened.append(seg.part(0, 1))
        else:
            metres = seg.along()
            one = _nearest_index(metres, metres[-1] / 3.0, 1, last - 2)
            two = _nearest_index(metres, metres[-1] * 2.0 / 3.0, one + 1, last - 1)
            opened += [seg.part(0, one), seg.part(one, two), seg.part(two, last)]
            splits |= {seg.nodes[one][0], seg.nodes[two][0]}

    by_pair: dict[tuple[int, int], list[_Segment]] = defaultdict(list)
    for seg in opened:
        u, v = seg.nodes[0][0], seg.nodes[-1][0]
        by_pair[(min(u, v), max(u, v))].append(seg)
    result: list[_Segment] = []
    midpoints: set[int] = set()
    for group in by_pair.values():
        if len(group) == 1:
            result.append(group[0])
            continue
        measured = [(seg, seg.along()) for seg in group]
        # To 10 cm, so that two drawings of one line do not take turns by rounding errors.
        measured.sort(
            key=lambda m: (round(m[1][-1], 1), len(m[0].nodes) > 2, m[0].way_id, m[0].at)
        )
        result.append(measured[0][0])
        for seg, metres in measured[1:]:
            last = len(seg.nodes) - 1
            if last > 1:
                mid = _nearest_index(metres, metres[-1] / 2.0, 1, last - 1)
                result += [seg.part(0, mid), seg.part(mid, last)]
                splits.add(seg.nodes[mid][0])
                continue
            (_, lon, lat), (_, lon2, lat2) = seg.nodes
            node_id = -(_MIDPOINT_ID_BASE + seg.way_id * _MAX_WAY_NODES + seg.at)
            while node_id in midpoints:  # only ways without an id
                node_id -= 1
            midpoints.add(node_id)
            middle = (node_id, (lon + lon2) / 2.0, (lat + lat2) / 2.0)
            result += [
                replace(seg, nodes=[seg.nodes[0], middle]),
                replace(seg, nodes=[middle, seg.nodes[1]]),
            ]
    return result, splits | midpoints


def build_graph(
    ways: Sequence[Way],
    center: Coordinate | None = None,
    pad_m: float | None = None,
    features: MapFeatures | None = None,
) -> nx.MultiDiGraph:
    """Walkable graph of the ways under the rules; see the module docstring."""
    features = features or MapFeatures()
    barrier_blocked = {
        nid for nid, tags in features.barriers.items() if rules.barrier_blocks(tags)
    }
    motor_blocked, motor_mouths = _motor_rules(features)
    closed_polys = [a.geom for a in features.areas if rules.area_access(a.tags) == rules.CLOSED]
    restricted_polys = [
        a.geom for a in features.areas if rules.area_access(a.tags) == rules.RESTRICTED
    ]

    # Per way: its nodes under their final ids, which of them cut the way and which are the
    # mouth of a slip road.
    usable: list[tuple[WayNodes, dict[str, str], list[bool], list[bool]]] = []
    open_ways = [(nodes, tags) for nodes, tags in ways if rules.way_access(tags) != rules.CLOSED]
    # Closed ways count too: a bridge goes on where walkers may not. Only where some open way
    # is on the structure does anything need keeping apart.
    levels_at: dict[int, set[int]] = {
        nid: set() for nodes, tags in ways if rules.is_structure(tags) for nid, _, _ in nodes
    }
    for nodes, tags in open_ways:
        if not rules.joins_levels(tags):
            level = rules.way_level(tags)
            for nid, _, _ in nodes:
                if nid in levels_at:
                    levels_at[nid].add(level)
    mid_levels = _mid_structure_levels(ways, levels_at)
    mid_levels = {nid: lvs for nid, lvs in mid_levels.items() if lvs & levels_at[nid]}
    for nodes, tags in open_ways:
        if len(nodes) < 2:
            continue
        level = rules.way_level(tags)
        joins = rules.joins_levels(tags)
        final: WayNodes = []
        cut: list[bool] = []
        mouth: list[bool] = []
        for nid, lon, lat in nodes:
            cut.append(nid in barrier_blocked or level in motor_blocked.get(nid, ()))
            mouth.append((nid, level) in motor_mouths)
            structure = mid_levels.get(nid)
            if structure is not None and level not in structure and not joins:
                nid = level_node_id(nid, level)
            final.append((nid, lon, lat))
        usable.append((final, tags, cut, mouth))

    node_counts: Counter[int] = Counter()
    for nodes, _, cut, _ in usable:
        node_counts[nodes[0][0]] += 2
        node_counts[nodes[-1][0]] += 2
        for (nid, _, _), is_cut in zip(nodes[1:-1], cut[1:-1], strict=True):
            node_counts[nid] += 2 if is_cut else 1

    segments: list[_Segment] = []
    for way_no, (nodes, tags, cut, mouth) in enumerate(usable):
        split_indices = [0]
        for idx in range(1, len(nodes) - 1):
            if node_counts[nodes[idx][0]] > 1:
                split_indices.append(idx)
        split_indices.append(len(nodes) - 1)

        edge_attrs: dict[str, Any] = {k: tags[k] for k in KEEP_WAY_KEYS if tags.get(k) is not None}
        if tags.get("way_id") is not None:
            edge_attrs["way_id"] = int(tags["way_id"])
        if rules.way_access(tags) == rules.RESTRICTED:
            edge_attrs["restricted"] = True
        through_areas = rules.passes_through_areas(tags)

        for i0, i1 in zip(split_indices, split_indices[1:], strict=False):
            seg = nodes[i0 : i1 + 1]
            if seg[0][0] == seg[-1][0] and len(seg) < 3:
                continue
            if cut[i0] or cut[i1]:
                continue
            if center is not None and pad_m is not None:
                first = Coordinate(lat=seg[0][2], lon=seg[0][1])
                last = Coordinate(lat=seg[-1][2], lon=seg[-1][1])
                if haversine(center, first) > pad_m and haversine(center, last) > pad_m:
                    continue
            # Only the stretch that touches the mouth, not the whole street.
            attrs = {**edge_attrs, "restricted": True} if any(mouth[i0 : i1 + 1]) else edge_attrs
            way_id = int(edge_attrs.get("way_id", 0))
            segments.append(_Segment(seg, attrs, through_areas, way_id, i0, way_no))

    # Areas judge whole streets; what is split after that inherits the result.
    segments = _outside_closed_areas(segments, closed_polys)
    judged = np.array([not s.through_areas for s in segments], dtype=bool)
    if restricted_polys and judged.any():
        lines = np.array([_line(s.nodes) for s in segments], dtype=object)
        shares, _ = measure_inside(lines[judged], restricted_polys)
        for k in np.flatnonzero(judged)[shares > rules.AREA_INSIDE_SHARE].tolist():
            attrs = {**segments[k].attrs, "restricted": True}
            segments[k] = replace(segments[k], attrs=attrs)
    segments, splits = _without_parallels(segments)

    graph = nx.MultiDiGraph(crs="epsg:4326")
    graph.graph["closed_areas"] = closed_polys
    graph.graph["water_areas"] = [a.geom for a in features.areas if rules.is_water_area(a.tags)]
    graph.graph["motor_blocked"] = {nid: sorted(levels) for nid, levels in motor_blocked.items()}
    graph.graph["mid_structures"] = {nid: sorted(lvs) for nid, lvs in mid_levels.items()}
    graph.graph["rules_version"] = rules.RULES_VERSION
    for segment in segments:
        seg, attrs = segment.nodes, segment.attrs
        u_id, u_lon, u_lat = seg[0]
        v_id, v_lon, v_lat = seg[-1]
        length_m = segment.along()[-1]
        geom_fwd = _line(seg)
        geom_rev = _line(seg[::-1])
        graph.add_node(u_id, x=u_lon, y=u_lat)
        graph.add_node(v_id, x=v_lon, y=v_lat)
        graph.add_edge(u_id, v_id, length=length_m, geometry=geom_fwd, **attrs)
        graph.add_edge(v_id, u_id, length=length_m, geometry=geom_rev, **attrs)
    for node_id in splits:
        graph.nodes[node_id]["split"] = "yes"
    return graph

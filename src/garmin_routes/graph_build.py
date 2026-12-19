"""Build the walkable graph from OSM ways and apply the rules of garmin_routes.rules.

Ways join only at shared OSM nodes. On top of that:
- closed ways, ways inside closed areas and ways through closed barriers are left out;
- in the middle of a bridge or tunnel, ways on another level get their own copy of the node;
- a walkable way is cut where a motorway or trunk road runs through its node on the same level;
- restricted ways and areas stay, marked `restricted` (the planner makes them expensive).

The graph remembers what the route checker needs: graph.graph["closed_areas"],
graph.graph["motor_blocked"] and graph.graph["water_areas"] (ponds a small loop may go around).
"""

from __future__ import annotations

import math
from collections import Counter, defaultdict
from collections.abc import Sequence
from dataclasses import dataclass, field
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


def _mid_structure_levels(ways: Sequence[Way]) -> dict[int, int]:
    """Nodes in the middle of a bridge or tunnel -> the level of that structure.

    A node is in the middle when a structure way passes through it, or when two structure ways
    of one level end there and continue each other (a bridge drawn in several pieces). Where
    structures of several levels meet, the one with most ends there wins.
    """
    through: dict[int, Counter[int]] = defaultdict(Counter)
    ends: dict[tuple[int, int], list[tuple[float, float]]] = defaultdict(list)
    for nodes, tags in ways:
        if len(nodes) < 2 or not rules.is_structure(tags):
            continue
        level = rules.way_level(tags)
        for nid, _, _ in nodes[1:-1]:
            through[nid][level] += 2
        for (nid, lon, lat), (_, lon2, lat2) in ((nodes[0], nodes[1]), (nodes[-1], nodes[-2])):
            kx = _LON_M * max(0.01, math.cos(math.radians(lat)))
            dx, dy = (lon2 - lon) * kx, (lat2 - lat) * _LAT_M
            norm = math.hypot(dx, dy)
            if norm > 0.0:
                ends[(nid, level)].append((dx / norm, dy / norm))
    for (nid, level), dirs in ends.items():
        if len(dirs) < 2:
            continue
        if any(
            a[0] * b[0] + a[1] * b[1] <= rules.THROUGH_MAX_COS
            for i, a in enumerate(dirs)
            for b in dirs[i + 1 :]
        ):
            through[nid][level] += len(dirs)
    return {
        nid: min(levels, key=lambda lv: (-levels[lv], lv)) for nid, levels in through.items()
    }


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


def _shares_inside(lines: np.ndarray, polygons: Sequence[Any]) -> np.ndarray:
    """Share of every line's length that lies inside the polygons (shrunk by the inset)."""
    shares = np.zeros(len(lines), dtype=np.float64)
    if not len(lines) or not polygons:
        return shares
    inset_deg = rules.AREA_INSET_M / _LAT_M
    shrunk = shapely.buffer(np.asarray(polygons, dtype=object), -inset_deg)
    shrunk = shrunk[~shapely.is_empty(shrunk)]
    if not len(shrunk):
        return shares
    tree = shapely.STRtree(shrunk)
    line_idx, poly_idx = tree.query(lines, predicate="intersects")
    if not len(line_idx):
        return shares
    inside = shapely.length(shapely.intersection(lines[line_idx], shrunk[poly_idx]))
    np.add.at(shares, line_idx, inside)
    lengths = shapely.length(lines)
    return np.minimum(1.0, shares / np.where(lengths > 0.0, lengths, 1.0))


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

    # Per way: its nodes under their final ids, and which of them cut the way.
    usable: list[tuple[WayNodes, dict[str, str], list[bool], bool]] = []
    open_ways = [(nodes, tags) for nodes, tags in ways if rules.way_access(tags) != rules.CLOSED]
    mid_level = _mid_structure_levels(open_ways)
    for nodes, tags in open_ways:
        if len(nodes) < 2:
            continue
        level = rules.way_level(tags)
        joins = rules.joins_levels(tags)
        final: WayNodes = []
        cut: list[bool] = []
        restricted = rules.way_access(tags) == rules.RESTRICTED
        for nid, lon, lat in nodes:
            cut.append(nid in barrier_blocked or level in motor_blocked.get(nid, ()))
            if (nid, level) in motor_mouths:
                restricted = True
            structure = mid_level.get(nid)
            if structure is not None and structure != level and not joins:
                nid = level_node_id(nid, level)
            final.append((nid, lon, lat))
        usable.append((final, tags, cut, restricted))

    node_counts: Counter[int] = Counter()
    for nodes, _, cut, _ in usable:
        node_counts[nodes[0][0]] += 2
        node_counts[nodes[-1][0]] += 2
        for (nid, _, _), is_cut in zip(nodes[1:-1], cut[1:-1], strict=True):
            node_counts[nid] += 2 if is_cut else 1

    segments: list[tuple[WayNodes, dict[str, Any], bool]] = []  # nodes, attrs, through areas
    for nodes, tags, cut, restricted in usable:
        split_indices = [0]
        for idx in range(1, len(nodes) - 1):
            if node_counts[nodes[idx][0]] > 1:
                split_indices.append(idx)
        split_indices.append(len(nodes) - 1)

        edge_attrs: dict[str, Any] = {k: tags[k] for k in KEEP_WAY_KEYS if tags.get(k) is not None}
        if tags.get("way_id") is not None:
            edge_attrs["way_id"] = int(tags["way_id"])
        if restricted:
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
            segments.append((seg, edge_attrs, through_areas))

    lines = np.array(
        [shapely.LineString([(lon, lat) for _, lon, lat in seg]) for seg, _, _ in segments],
        dtype=object,
    )
    judged = np.array([not through for _, _, through in segments], dtype=bool)
    in_closed = np.zeros(len(segments), dtype=bool)
    in_restricted = np.zeros(len(segments), dtype=bool)
    if judged.any():
        in_closed[judged] = _shares_inside(lines[judged], closed_polys) > rules.AREA_INSIDE_SHARE
        in_restricted[judged] = (
            _shares_inside(lines[judged], restricted_polys) > rules.AREA_INSIDE_SHARE
        )

    graph = nx.MultiDiGraph(crs="epsg:4326")
    graph.graph["closed_areas"] = closed_polys
    graph.graph["water_areas"] = [a.geom for a in features.areas if rules.is_water_area(a.tags)]
    graph.graph["motor_blocked"] = {nid: sorted(levels) for nid, levels in motor_blocked.items()}
    graph.graph["rules_version"] = rules.RULES_VERSION
    for k, (seg, edge_attrs, _) in enumerate(segments):
        if in_closed[k]:
            continue
        attrs = {**edge_attrs, "restricted": True} if in_restricted[k] else edge_attrs
        u_id, u_lon, u_lat = seg[0]
        v_id, v_lon, v_lat = seg[-1]
        length_m = sum(
            haversine(Coordinate(lat=a[2], lon=a[1]), Coordinate(lat=b[2], lon=b[1]))
            for a, b in zip(seg, seg[1:], strict=False)
        )
        geom_fwd = lines[k]
        geom_rev = shapely.LineString([(lon, lat) for _, lon, lat in reversed(seg)])
        graph.add_node(u_id, x=u_lon, y=u_lat)
        graph.add_node(v_id, x=v_lon, y=v_lat)
        graph.add_edge(u_id, v_id, length=length_m, geometry=geom_fwd, **attrs)
        graph.add_edge(v_id, u_id, length=length_m, geometry=geom_rev, **attrs)
    return graph

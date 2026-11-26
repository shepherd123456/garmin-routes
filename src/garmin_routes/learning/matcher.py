"""Map matching of a trace (and of old plans) onto the walkable graph with leuvenmapmatching."""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from typing import Any

import networkx as nx
import numpy as np
import shapely
from leuvenmapmatching.map.inmem import InMemMap
from leuvenmapmatching.matcher.distance import DistanceMatcher

from garmin_routes.learning.models import AnalysisError, Edge, EdgeVisit, MatchResult, Trace

logger = logging.getLogger(__name__)

CORRIDOR_M = 150.0
SIMPLIFY_M = 4.0
MIN_POINT_SPACING_M = 6.0
_LAT_M = 110_540.0
_LON_M = 111_320.0


def _edge_coords(
    graph: nx.MultiDiGraph, u: int, v: int, data: dict[str, Any]
) -> list[tuple[float, float]]:
    """Geometry of a directed edge as (lon, lat) pairs oriented from u to v."""
    geom = data.get("geometry")
    if geom is not None:
        coords = [(float(x), float(y)) for x, y in geom.coords]
        start = (graph.nodes[u]["x"], graph.nodes[u]["y"])
        end = (graph.nodes[v]["x"], graph.nodes[v]["y"])
        d_fwd = math.hypot(coords[0][0] - start[0], coords[0][1] - start[1])
        d_rev = math.hypot(coords[0][0] - end[0], coords[0][1] - end[1])
        return coords if d_fwd <= d_rev else coords[::-1]
    return [
        (float(graph.nodes[u]["x"]), float(graph.nodes[u]["y"])),
        (float(graph.nodes[v]["x"]), float(graph.nodes[v]["y"])),
    ]


def best_edges(graph: nx.MultiDiGraph) -> dict[Edge, dict[str, Any]]:
    """The shortest parallel edge for every directed node pair."""
    best: dict[Edge, dict[str, Any]] = {}
    if graph.is_multigraph():
        edge_iter = ((u, v, d) for u, v, _k, d in graph.edges(keys=True, data=True))
    else:
        edge_iter = graph.edges(data=True)
    for u, v, data in edge_iter:
        cur = best.get((u, v))
        if cur is None or float(data.get("length", 0.0)) < float(cur.get("length", 0.0)):
            best[(u, v)] = data
    return best


def edge_length_m(data: dict[str, Any], coords: Sequence[tuple[float, float]]) -> float:
    if data.get("length") is not None:
        return float(data["length"])
    lat0 = coords[0][1]
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
    return sum(
        math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * _LAT_M)
        for a, b in zip(coords, coords[1:], strict=False)
    )


def corridor_edges(
    graph: nx.MultiDiGraph, lat: np.ndarray, lon: np.ndarray, margin_m: float = CORRIDOR_M
) -> set[Edge]:
    """Directed edges that pass within margin_m of the polyline lat/lon."""
    lat0 = float(lat.mean())
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
    pts = np.column_stack((lon * kx, lat * _LAT_M))
    line = shapely.linestrings(pts) if len(pts) > 1 else shapely.points(pts[0])
    zone = shapely.buffer(line, margin_m)
    edges = list(best_edges(graph).items())
    geoms = shapely.linestrings(
        [[(x * kx, y * _LAT_M) for x, y in _edge_coords(graph, u, v, d)] for (u, v), d in edges]
    )
    hits = shapely.intersects(geoms, zone)
    return {edge for (edge, _), hit in zip(edges, hits, strict=True) if hit}


class MatchMap:
    """An InMemMap plus the bookkeeping to translate matcher labels back to graph edges."""

    def __init__(self, graph: nx.MultiDiGraph, allowed: set[Edge]) -> None:
        self.graph = graph
        self.map = InMemMap("garmin", use_latlon=True, use_rtree=True, index_edges=True)
        self.mid_edge: dict[int, Edge] = {}
        self._next_mid = -1
        best = best_edges(graph)
        added: set[int] = set()

        def add_node(label: int, lon: float, lat: float) -> None:
            if label not in added:
                self.map.add_node(label, (lat, lon))
                added.add(label)

        for u, v in allowed:
            data = best.get((u, v))
            if data is None:
                continue
            coords = _edge_coords(graph, u, v, data)
            if len(coords) > 2:
                simple = shapely.simplify(shapely.linestrings(coords), SIMPLIFY_M / _LAT_M)
                coords = [(float(x), float(y)) for x, y in shapely.get_coordinates(simple)]
            labels = [u]
            for _ in coords[1:-1]:
                labels.append(self._next_mid)
                self.mid_edge[self._next_mid] = (u, v)
                self._next_mid -= 1
            labels.append(v)
            add_node(u, *coords[0])
            add_node(v, *coords[-1])
            for label, (lon, lat) in zip(labels[1:-1], coords[1:-1], strict=True):
                add_node(label, lon, lat)
            for a, b in zip(labels, labels[1:], strict=False):
                self.map.add_edge(a, b)

    def label_edge(self, a: int, b: int | None) -> Edge | None:
        """Graph edge a matcher state (a -> b) lies on, or None at a plain junction."""
        if b is not None and a >= 0 and b >= 0:
            return (a, b)
        if a < 0:
            return self.mid_edge.get(a)
        if b is not None and b < 0:
            return self.mid_edge.get(b)
        return None


def _thin(x: np.ndarray, y: np.ndarray, spacing_m: float) -> list[int]:
    kept = [0]
    for i in range(1, len(x)):
        if math.hypot(x[i] - x[kept[-1]], y[i] - y[kept[-1]]) >= spacing_m:
            kept.append(i)
    if kept[-1] != len(x) - 1:
        kept.append(len(x) - 1)
    return kept


def _path_to_edges(match_map: MatchMap, labels: Sequence[int]) -> list[Edge]:
    path: list[Edge] = []
    for a, b in zip(labels, labels[1:], strict=False):
        edge = match_map.label_edge(a, b)
        if edge is not None and (not path or path[-1] != edge):
            path.append(edge)
    return path


def match_polyline(
    graph: nx.MultiDiGraph, lat: np.ndarray, lon: np.ndarray
) -> tuple[list[Edge | None], list[Edge]]:
    """Snap a polyline to the graph; return (edge per input point, ordered edge path)."""
    allowed = corridor_edges(graph, lat, lon)
    if not allowed:
        raise AnalysisError("V okolí záznamu nejsou v mapě žádné cesty.")
    match_map = MatchMap(graph, allowed)
    lat0 = float(lat.mean())
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
    keep = _thin(lon * kx, lat * _LAT_M, MIN_POINT_SPACING_M)
    observations = [(float(lat[i]), float(lon[i])) for i in keep]
    matcher = DistanceMatcher(
        match_map.map,
        max_dist=60,
        obs_noise=12,
        obs_noise_ne=24,
        non_emitting_states=True,
        max_lattice_width=6,
        min_prob_norm=0.0001,
    )
    try:
        matcher.match(observations)
    except Exception as exc:  # leuvenmapmatching raises a family of exceptions
        logger.warning("Map matching failed: %s", exc)
        raise AnalysisError("Záznam se nepodařilo přiřadit k mapě.") from exc
    per_kept: dict[int, Edge | None] = {}
    for state in matcher.lattice_best:
        if getattr(state, "obs_ne", 0) != 0:
            continue
        seg = state.edge_m
        per_kept[state.obs] = match_map.label_edge(seg.l1, seg.l2)
    edges: list[Edge | None] = []
    last: Edge | None = None
    kept_pos = 0
    for i in range(len(lat)):
        while kept_pos + 1 < len(keep) and keep[kept_pos + 1] <= i:
            kept_pos += 1
        edge = per_kept.get(kept_pos)
        last = edge if edge is not None else last
        edges.append(edge if edge is not None else last)
    path = _path_to_edges(match_map, matcher.path_pred_onlynodes)
    path = _prune_glitch_spurs(path, edges, lon * kx, lat * _LAT_M)
    if not path:
        raise AnalysisError("Záznam se nepodařilo přiřadit k mapě.")
    return edges, path


GLITCH_SPUR_M = 25.0


def _prune_glitch_spurs(
    path: list[Edge],
    point_edges: list[Edge | None],
    x: np.ndarray,
    y: np.ndarray,
) -> list[Edge]:
    """Drop A->B, B->A back-and-forth the runner barely touched (GPS noise at a junction)."""
    pruned: list[Edge] = []
    i = 0
    while i < len(path):
        edge = path[i]
        nxt = path[i + 1] if i + 1 < len(path) else None
        if nxt is not None and nxt == (edge[1], edge[0]):
            idx = [k for k, e in enumerate(point_edges) if e == edge]
            extent = sum(
                math.hypot(x[b] - x[a], y[b] - y[a]) for a, b in zip(idx, idx[1:], strict=False)
            )
            if extent < GLITCH_SPUR_M:
                fallback = pruned[-1] if pruned else None
                for k in idx:
                    point_edges[k] = fallback
                i += 2
                continue
        pruned.append(edge)
        i += 1
    return pruned


def _visits(point_edges: Sequence[Edge | None]) -> list[EdgeVisit]:
    visits: list[EdgeVisit] = []
    for i, edge in enumerate(point_edges):
        if edge is None:
            continue
        if visits and visits[-1].edge == edge and visits[-1].last_idx >= i - 1:
            visits[-1].last_idx = i
        else:
            visits.append(EdgeVisit(edge, i, i))
    return visits


def match_trace(graph: nx.MultiDiGraph, trace: Trace) -> MatchResult:
    """Snap a trace to the graph."""
    point_edges, path = match_polyline(graph, trace.lat, trace.lon)
    return MatchResult(point_edges=point_edges, edge_path=path, visits=_visits(point_edges))


def plan_edges_from_nodes(graph: nx.MultiDiGraph, node_ids: Sequence[int]) -> list[Edge]:
    """Directed plan edges from consecutive graph node ids (missing links are skipped)."""
    return [
        (a, b)
        for a, b in zip(node_ids, node_ids[1:], strict=False)
        if a != b and graph.has_edge(a, b)
    ]


def plan_edges_from_polyline(
    graph: nx.MultiDiGraph, coords: Sequence[tuple[float, float]], spacing_m: float = 15.0
) -> list[Edge]:
    """Plan edges for a job without stored node ids: match its densified polyline."""
    arr = np.array(coords, dtype=np.float64)
    kx = _LON_M * max(0.01, math.cos(math.radians(float(arr[:, 1].mean()))))
    pts = [arr[0]]
    for a, b in zip(arr, arr[1:], strict=False):
        length = math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * _LAT_M)
        steps = max(1, int(length // spacing_m))
        pts.extend(a + (b - a) * (k / steps) for k in range(1, steps + 1))
    dense = np.array(pts)
    _, path = match_polyline(graph, dense[:, 1], dense[:, 0])
    return path

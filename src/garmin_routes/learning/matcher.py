"""Map matching of a trace (and of old plans) onto the walkable graph with leuvenmapmatching."""

from __future__ import annotations

import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import numpy as np
import shapely
from leuvenmapmatching.map.inmem import InMemMap
from leuvenmapmatching.matcher.distance import DistanceMatcher
from scipy.spatial import cKDTree

from garmin_routes.learning.models import AnalysisError, Edge, EdgeVisit, MatchResult, Trace

logger = logging.getLogger(__name__)

CORRIDOR_M = 150.0
SIMPLIFY_M = 4.0
CORRIDOR_SAMPLE_M = 20.0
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


def _edge_bounds(graph: nx.MultiDiGraph, u: int, v: int, data: dict[str, Any]) -> tuple[
    float, float, float, float
]:
    geom = data.get("geometry")
    if geom is not None:
        return geom.bounds
    a, b = graph.nodes[u], graph.nodes[v]
    return (min(a["x"], b["x"]), min(a["y"], b["y"]), max(a["x"], b["x"]), max(a["y"], b["y"]))


def _densify(xy: np.ndarray, owner: np.ndarray, spacing_m: float) -> tuple[np.ndarray, np.ndarray]:
    """Points at most spacing_m apart along every polyline (rows of xy grouped by owner)."""
    if len(xy) < 2:
        return xy, owner
    a, b = xy[:-1], xy[1:]
    same = owner[:-1] == owner[1:]
    seg_len = np.hypot(*(b - a).T)
    steps = np.where(same, np.maximum(1, np.ceil(seg_len / spacing_m)), 0).astype(np.int64)
    seg = np.repeat(np.arange(len(a)), steps)
    first = np.cumsum(steps) - steps
    t = (np.arange(len(seg)) - np.repeat(first, steps)) / np.repeat(steps, steps)
    points = a[seg] + (b[seg] - a[seg]) * t[:, None]
    last = np.append(owner[1:] != owner[:-1], True)  # the final vertex of each polyline
    return (
        np.vstack((points, xy[last])),
        np.concatenate((owner[seg], owner[last])),
    )


def corridor_edges(
    graph: nx.MultiDiGraph, lat: np.ndarray, lon: np.ndarray, margin_m: float = CORRIDOR_M
) -> set[Edge]:
    """Directed edges that pass within margin_m of the polyline lat/lon (about, +20 m)."""
    lat0 = float(lat.mean())
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))

    # Most of the graph lies far from the trace: a cheap box test first.
    pad_x, pad_y = margin_m / kx, margin_m / _LAT_M
    x_lo, x_hi = float(lon.min()) - pad_x, float(lon.max()) + pad_x
    y_lo, y_hi = float(lat.min()) - pad_y, float(lat.max()) + pad_y
    near: list[tuple[Edge, dict[str, Any]]] = []
    for edge, data in best_edges(graph).items():
        min_x, min_y, max_x, max_y = _edge_bounds(graph, edge[0], edge[1], data)
        if max_x >= x_lo and min_x <= x_hi and max_y >= y_lo and min_y <= y_hi:
            near.append((edge, data))
    if not near:
        return set()

    # Then a nearest-point test on points sampled along trace and edges (a KD-tree, not a
    # polygon buffer: buffering a long trace made this step take many seconds).
    flat: list[tuple[float, float]] = []
    owner_list: list[int] = []
    for i, ((u, v), data) in enumerate(near):
        for x, y in _edge_coords(graph, u, v, data):
            flat.append((x * kx, y * _LAT_M))
            owner_list.append(i)
    edge_xy, edge_owner = _densify(np.asarray(flat), np.asarray(owner_list), CORRIDOR_SAMPLE_M)
    trace_xy = np.column_stack((lon * kx, lat * _LAT_M))
    trace_xy, _ = _densify(trace_xy, np.zeros(len(trace_xy), dtype=np.int64), CORRIDOR_SAMPLE_M)

    reach = margin_m + CORRIDOR_SAMPLE_M
    distance, _ = cKDTree(trace_xy).query(edge_xy, distance_upper_bound=reach)
    hit_owner = np.unique(edge_owner[np.isfinite(distance)])
    return {near[i][0] for i in hit_owner}


class MatchMap:
    """An InMemMap plus the bookkeeping to translate matcher labels back to graph edges."""

    def __init__(self, graph: nx.MultiDiGraph, allowed: set[Edge]) -> None:
        self.graph = graph
        self.map = InMemMap("garmin", use_latlon=True, use_rtree=True, index_edges=True)
        self.mid_edge: dict[int, Edge] = {}
        # Shape points get labels below every graph node id: graph ids may be negative too
        # (a node's copy for a way on another level than the bridge it shares the node with).
        self._next_mid = min(0, min(graph.nodes, default=0)) - 1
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
        if a in self.mid_edge:
            return self.mid_edge[a]
        if b is None:
            return None
        return self.mid_edge.get(b, (a, b))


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


def _new_matcher(match_map: MatchMap) -> DistanceMatcher:
    return DistanceMatcher(
        match_map.map,
        max_dist=60,
        obs_noise=12,
        obs_noise_ne=24,
        non_emitting_states=True,
        max_lattice_width=6,
        min_prob_norm=0.0001,
    )


@dataclass(slots=True)
class _Pieces:
    """What the matcher made of the observations, piece by piece."""

    per_obs: dict[int, Edge | None] = field(default_factory=dict)  # matched observation -> edge
    path: list[Edge] = field(default_factory=list)
    spans: list[tuple[int, int]] = field(default_factory=list)  # first and last obs of a piece


# After the matcher raises, the next try starts this many points later; after this many
# errors in one run the rest is left unmatched (each try costs a pass over the remaining run).
MATCH_ERROR_SKIP = 25
MATCH_MAX_ERRORS = 20


def _match_in_pieces(match_map: MatchMap, observations: list[tuple[float, float]]) -> _Pieces:
    """Match the observations; where the matcher gives up, start again further on.

    The matcher stops for good at the first point it cannot reach (a path the map does not
    have, a GPS jump). Without restarting, everything after it would be lost: the rest of the
    run would teach nothing and its time would land on the last matched edge.
    """
    pieces = _Pieces()
    start = 0
    errors = 0
    while start < len(observations) - 1:
        matcher = _new_matcher(match_map)
        try:
            _, last = matcher.match(observations[start:])
        except Exception as exc:  # noqa: BLE001 - leuvenmapmatching raises a family of exceptions
            errors += 1
            logger.warning("Map matching failed from observation %d: %s", start, exc)
            if errors >= MATCH_MAX_ERRORS:
                logger.warning("Map matching gave up after %d errors", errors)
                break
            start += MATCH_ERROR_SKIP
            continue
        best = matcher.lattice_best or []
        if last < 1 or not best:
            start += 1  # this point cannot start a match: try the next one
            continue
        for state in best:
            if getattr(state, "obs_ne", 0) != 0:
                continue
            seg = state.edge_m
            pieces.per_obs[start + state.obs] = match_map.label_edge(seg.l1, seg.l2)
        for edge in _path_to_edges(match_map, matcher.path_pred_onlynodes):
            if not pieces.path or pieces.path[-1] != edge:
                pieces.path.append(edge)
        pieces.spans.append((start, start + last))
        start += last + 1
    return pieces


def match_polyline(
    graph: nx.MultiDiGraph, lat: np.ndarray, lon: np.ndarray
) -> tuple[list[Edge | None], list[Edge]]:
    """Snap a polyline to the graph; return (edge per input point, ordered edge path).

    A point the matcher could not place (between two matched pieces) gets None.
    """
    allowed = corridor_edges(graph, lat, lon)
    if not allowed:
        raise AnalysisError("V okolí záznamu nejsou v mapě žádné cesty.")
    match_map = MatchMap(graph, allowed)
    lat0 = float(lat.mean())
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
    keep = _thin(lon * kx, lat * _LAT_M, MIN_POINT_SPACING_M)
    observations = [(float(lat[i]), float(lon[i])) for i in keep]
    pieces = _match_in_pieces(match_map, observations)
    if len(pieces.spans) > 1:
        matched = sum(b - a + 1 for a, b in pieces.spans)
        logger.info(
            "Map matching in %d pieces, %d of %d points matched",
            len(pieces.spans),
            matched,
            len(observations),
        )
    in_piece = np.zeros(len(observations), dtype=bool)
    for a, b in pieces.spans:
        in_piece[a : b + 1] = True
    edges: list[Edge | None] = []
    last: Edge | None = None
    kept_pos = 0
    for i in range(len(lat)):
        while kept_pos + 1 < len(keep) and keep[kept_pos + 1] <= i:
            kept_pos += 1
        if not in_piece[kept_pos]:
            last = None
            edges.append(None)
            continue
        edge = pieces.per_obs.get(kept_pos)
        last = edge if edge is not None else last
        edges.append(edge if edge is not None else last)
    path = _prune_glitch_spurs(pieces.path, edges, lon * kx, lat * _LAT_M)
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

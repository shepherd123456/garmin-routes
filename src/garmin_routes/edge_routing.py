"""Edge-based shortest paths: every directed edge is a node, turns between edges cost extra."""
from __future__ import annotations

import hashlib
from collections import OrderedDict
from dataclasses import dataclass

import numpy as np
import scipy.sparse
import scipy.sparse.csgraph

# Penalty in metre equivalents for turn angle below 20, 20-45, 45-90 and above 90 degrees.
TURN_PENALTIES_M: tuple[float, float, float, float] = (0.0, 8.0, 25.0, 60.0)
TURN_ANGLE_BINS_DEG: tuple[float, float, float] = (20.0, 45.0, 90.0)
LEVEL_MULTIPLIER: dict[int, float] = {1: 1.0, 2: 2.0, 3: 4.0}
MAX_ARCS = 6_000_000
_CACHE_SIZE = 4
_EDGE_GRAPH_CACHE: OrderedDict[tuple, EdgeGraph] = OrderedDict()


def turn_angle_deg(bearing_in: np.ndarray, bearing_out: np.ndarray) -> np.ndarray:
    """Absolute change of heading in degrees (0 = straight on, 180 = U-turn)."""
    return np.abs((bearing_out - bearing_in + 180.0) % 360.0 - 180.0)


def turn_penalty_m(
    angle_deg: np.ndarray,
    level: int,
    penalties: tuple[float, float, float, float] = TURN_PENALTIES_M,
) -> np.ndarray:
    """Penalty per turn angle: level 1 uses the table, level 2 doubles it, level 3 quadruples."""
    bins = np.digitize(angle_deg, TURN_ANGLE_BINS_DEG)
    return np.asarray(penalties, dtype=np.float64)[bins] * LEVEL_MULTIPLIER[level]


def count_arcs(base_csr: scipy.sparse.csr_matrix) -> int:
    """Upper bound of arcs of the edge-based graph (U-turns not yet removed)."""
    degree = np.diff(base_csr.indptr)
    return int(degree[base_csr.indices].sum())


def csr_digest(base_csr: scipy.sparse.csr_matrix) -> str:
    """Content hash of a CSR matrix, used so cached edge graphs never leak between areas."""
    h = hashlib.blake2b(digest_size=16)
    for arr in (base_csr.indptr, base_csr.indices, base_csr.data):
        h.update(np.ascontiguousarray(arr).tobytes())
    return h.hexdigest()


@dataclass(slots=True)
class EdgeSearch:
    """Result of one edge-based Dijkstra run from a graph node."""

    dist: np.ndarray
    preds: np.ndarray
    edge_cost: np.ndarray
    limit: float = np.inf


@dataclass(slots=True)
class EdgeGraph:
    """Static structure of the edge-based graph; costs are supplied per search."""

    indptr: np.ndarray  # node CSR row pointers (edge positions of every node)
    edge_tail: np.ndarray
    edge_head: np.ndarray
    arc_src: np.ndarray
    arc_dst: np.ndarray
    arc_indptr: np.ndarray
    arc_penalty: np.ndarray
    in_ptr: np.ndarray
    in_idx: np.ndarray

    @property
    def n_arcs(self) -> int:
        return int(self.arc_dst.shape[0])

    def search(
        self,
        source: int,
        edge_cost: np.ndarray,
        node_cost: np.ndarray | None = None,
        limit: float = np.inf,
    ) -> EdgeSearch | None:
        """Dijkstra from graph node source. edge_cost is indexed by node-CSR edge position.

        An arc e1 -> e2 carries cost(e1) + penalty(e1, e2), so every source edge starts at 0
        and the cost of the last edge is added when the target node is read out. node_cost,
        when given, adds the cost of the node the transition passes through (learned waiting).
        With a finite limit the search stops there; path_to then answers only for targets
        within it, and those answers are exact.
        """
        first, last = int(self.indptr[source]), int(self.indptr[source + 1])
        if first == last:
            return None
        m = self.edge_head.shape[0]
        data = edge_cost[self.arc_src] + self.arc_penalty
        if node_cost is not None:
            data = data + node_cost[self.edge_head[self.arc_src]]
        graph = scipy.sparse.csr_matrix((data, self.arc_dst, self.arc_indptr), shape=(m, m))
        dist, preds, _ = scipy.sparse.csgraph.dijkstra(
            graph,
            directed=True,
            indices=np.arange(first, last),
            return_predecessors=True,
            min_only=True,
            limit=limit,
        )
        return EdgeSearch(dist=dist, preds=preds, edge_cost=edge_cost, limit=limit)

    def path_to(self, search: EdgeSearch, target: int) -> list[int] | None:
        """Node path ending at graph node target, or None if it is unreachable."""
        incoming = self.in_idx[self.in_ptr[target] : self.in_ptr[target + 1]]
        if incoming.size == 0:
            return None
        total = search.dist[incoming] + search.edge_cost[incoming]
        best = int(np.argmin(total))
        # Beyond the limit a better way may exist through an edge the search did not settle.
        if not np.isfinite(total[best]) or total[best] > search.limit:
            return None
        edges = [int(incoming[best])]
        while search.preds[edges[-1]] >= 0:
            edges.append(int(search.preds[edges[-1]]))
        edges.reverse()
        return [int(self.edge_tail[edges[0]]), *(int(self.edge_head[e]) for e in edges)]


def build_edge_graph(
    base_csr: scipy.sparse.csr_matrix,
    first_bearing: np.ndarray,
    last_bearing: np.ndarray,
    level: int,
    penalties: tuple[float, float, float, float] = TURN_PENALTIES_M,
) -> EdgeGraph:
    """Build the edge-based graph with numpy only (no Python loop per arc).

    first_bearing / last_bearing hold, per node-CSR edge, the heading in degrees of its first
    and last segment. U-turns are dropped except at dead ends.
    """
    n = base_csr.shape[0]
    m = base_csr.nnz
    indptr = base_csr.indptr.astype(np.int64)
    heads = base_csr.indices.astype(np.int64)
    degree = np.diff(indptr)
    tails = np.repeat(np.arange(n, dtype=np.int64), degree)

    counts = degree[heads]
    arc_src = np.repeat(np.arange(m, dtype=np.int64), counts)
    offsets = np.concatenate(([0], np.cumsum(counts)))
    within = np.arange(int(offsets[-1]), dtype=np.int64) - np.repeat(offsets[:-1], counts)
    arc_dst = np.repeat(indptr[heads], counts) + within

    is_uturn = heads[arc_dst] == tails[arc_src]
    at_dead_end = degree[heads[arc_src]] == 1
    keep = ~is_uturn | at_dead_end
    arc_src, arc_dst = arc_src[keep], arc_dst[keep]

    arc_indptr = np.concatenate(([0], np.cumsum(np.bincount(arc_src, minlength=m))))
    angle = turn_angle_deg(last_bearing[arc_src], first_bearing[arc_dst])
    penalty = turn_penalty_m(angle, level, penalties)

    order = np.argsort(heads, kind="stable")
    in_ptr = np.searchsorted(heads[order], np.arange(n + 1))
    return EdgeGraph(
        indptr=indptr,
        edge_tail=tails.astype(np.int32),
        edge_head=heads.astype(np.int32),
        arc_src=arc_src.astype(np.int32),
        arc_dst=arc_dst.astype(np.int32),
        # The same type as arc_dst: otherwise every search converts all arcs first.
        arc_indptr=arc_indptr.astype(np.int32),
        arc_penalty=penalty,
        in_ptr=in_ptr.astype(np.int64),
        in_idx=order.astype(np.int32),
    )


def cached_edge_graph(key: tuple, builder) -> EdgeGraph:  # type: ignore[no-untyped-def]
    """Return the edge graph for key, building it once per worker process (small LRU)."""
    cached = _EDGE_GRAPH_CACHE.get(key)
    if cached is not None:
        _EDGE_GRAPH_CACHE.move_to_end(key)
        return cached
    graph = builder()
    _EDGE_GRAPH_CACHE[key] = graph
    while len(_EDGE_GRAPH_CACHE) > _CACHE_SIZE:
        _EDGE_GRAPH_CACHE.popitem(last=False)
    return graph

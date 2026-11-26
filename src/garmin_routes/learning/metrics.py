"""Run-level metrics and per-edge statistics."""

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Sequence
from typing import Any

import networkx as nx
import numpy as np
import shapely

from garmin_routes.learning.events import STOP_SPEED_MS
from garmin_routes.learning.matcher import _edge_coords, best_edges
from garmin_routes.learning.models import Edge, EdgeStat, Event, MatchResult, Trace

_LAT_M = 110_540.0
_LON_M = 111_320.0


def _undirected(edge: Edge) -> Edge:
    return (edge[0], edge[1]) if edge[0] <= edge[1] else (edge[1], edge[0])


def _max_deviation_m(
    trace: Trace, graph: nx.MultiDiGraph, plan_edges: Sequence[Edge]
) -> float | None:
    """Largest distance of any trace point from the planned route, in metres."""
    data = best_edges(graph)
    kx = _LON_M * max(0.01, math.cos(math.radians(float(trace.lat.mean()))))
    lines = [
        [(x * kx, y * _LAT_M) for x, y in _edge_coords(graph, u, v, data[(u, v)])]
        for u, v in plan_edges
        if (u, v) in data
    ]
    if not lines:
        return None
    plan = shapely.multilinestrings([shapely.linestrings(c) for c in lines])
    points = shapely.points(np.column_stack((trace.lon * kx, trace.lat * _LAT_M)))
    return float(shapely.distance(points, plan).max())


def compute_metrics(
    trace: Trace,
    events: Sequence[Event],
    match: MatchResult,
    plan_edges: Sequence[Edge] | None,
    graph: nx.MultiDiGraph,
) -> dict[str, Any]:
    """Metrics of one run; the plan-related ones are None when there is no plan."""
    data = best_edges(graph)

    def length(edge: Edge) -> float:
        d = data.get(edge) or data.get((edge[1], edge[0])) or {}
        return float(d.get("length", 0.0))

    speed = trace.speed
    moving = np.isfinite(speed) & (speed >= STOP_SPEED_MS)
    dt = np.diff(trace.t)
    step = np.diff(trace.dist)
    counted = moving[1:] & ~trace.gap_before[1:]
    moving_time = float(dt[counted].sum())
    moving_dist = float(step[counted].sum())
    stops = [e for e in events if e.kind == "stop"]
    stopped_time = float(sum(e.magnitude for e in stops))
    slow_lost = float(
        sum(e.extra.get("time_lost_s", 0.0) for e in events if e.kind == "slow_segment")
    )
    metrics: dict[str, Any] = {
        "distance_km": trace.distance_m / 1000.0,
        "duration_s": float(trace.t[-1]),
        "moving_time_s": moving_time,
        "stopped_time_s": stopped_time,
        "stops_count": len(stops),
        "avg_pace_moving_s_per_km": moving_time / (moving_dist / 1000.0)
        if moving_dist > 0
        else None,
        "time_lost_s": stopped_time + slow_lost,
        "plan_followed_pct": None,
        "extra_km": None,
        "deviation_events": None,
        "max_deviation_m": None,
    }
    if plan_edges:
        plan_len = sum(length(e) for e in plan_edges)
        visited = {_undirected(e) for e in match.edge_path}
        followed = sum(length(e) for e in plan_edges if _undirected(e) in visited)
        plan_keys = {_undirected(e) for e in plan_edges}
        off_plan_len = sum(length(e) for e in match.edge_path if _undirected(e) not in plan_keys)
        metrics["plan_followed_pct"] = 100.0 * followed / plan_len if plan_len > 0 else None
        metrics["extra_km"] = off_plan_len / 1000.0  # distance run on edges that were not planned
        metrics["deviation_events"] = sum(
            1 for e in events if e.kind in ("skipped_segment", "detour", "reversed")
        )
        metrics["max_deviation_m"] = _max_deviation_m(trace, graph, plan_edges)
    return metrics


def compute_edge_stats(trace: Trace, match: MatchResult, graph: nx.MultiDiGraph) -> list[EdgeStat]:
    """Aggregate time and speed per directed edge over all visits."""
    data = best_edges(graph)
    time_s: dict[Edge, float] = defaultdict(float)
    speeds: dict[Edge, list[float]] = defaultdict(list)
    counts: dict[Edge, int] = defaultdict(int)
    for visit in match.visits:
        sl = slice(visit.first_idx, visit.last_idx + 1)
        time_s[visit.edge] += float(trace.t[visit.last_idx] - trace.t[visit.first_idx])
        counts[visit.edge] += visit.last_idx - visit.first_idx + 1
        values = trace.speed[sl]
        speeds[visit.edge].extend(float(v) for v in values[np.isfinite(values)])
    stats = []
    for edge, seconds in time_s.items():
        d = data.get(edge, {})
        stats.append(
            EdgeStat(
                u=edge[0],
                v=edge[1],
                way_id=None if d.get("way_id") is None else int(d["way_id"]),
                length_m=float(d.get("length", 0.0)),
                time_s=seconds,
                median_speed=float(np.median(speeds[edge])) if speeds[edge] else None,
                n_points=counts[edge],
            )
        )
    return stats

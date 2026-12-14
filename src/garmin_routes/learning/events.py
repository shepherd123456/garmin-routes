"""Detect stops, skipped segments, detours, reversed legs and slow segments on a matched run."""

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import networkx as nx
import numpy as np
from scipy.spatial import cKDTree

from garmin_routes.learning.context import ContextIndex
from garmin_routes.learning.matcher import _edge_coords, best_edges
from garmin_routes.learning.models import Edge, Event, MatchResult, Trace

STOP_SPEED_MS = 0.8
STOP_MIN_S = 6.0
STOP_MERGE_M = 25.0
STOP_MERGE_GAP_S = 120.0
SKIPPED_MIN_M = 80.0
# A planned stretch the matched path avoids still counts as run when the recording passes this
# close to most of it: the matcher took a parallel way (a sidewalk next to the road).
SKIPPED_COVERED_M = 20.0
SKIPPED_COVERED_SHARE = 0.8
SKIPPED_SAMPLE_M = 10.0
# How far along the plan to look for the matched edges around a missing stretch.
SKIPPED_NEIGHBOUR_EDGES = 10
SUSPECT_BLOCKED_STOP_S = 60.0
SUSPECT_BLOCKED_RADIUS_M = 40.0
DETOUR_MIN_M = 50.0
DETOUR_MAX_M = 400.0
REVERSED_MIN_M = 300.0
SLOW_MIN_M = 80.0
SLOW_RATIO = 0.6
SLOW_MIN_POINTS = 3


@dataclass(slots=True)
class Stop:
    """A (merged) stop: first/last trace index, stopped seconds and its location."""

    first_idx: int
    last_idx: int
    duration_s: float
    lat: float
    lon: float
    t_s: float


def _undirected(edge: Edge) -> Edge:
    return (edge[0], edge[1]) if edge[0] <= edge[1] else (edge[1], edge[0])


def _runs(mask: np.ndarray) -> list[tuple[int, int]]:
    padded = np.concatenate(([False], mask, [False]))
    changes = np.flatnonzero(padded[1:] != padded[:-1])
    return [(int(a), int(b) - 1) for a, b in zip(changes[::2], changes[1::2], strict=True)]


def find_stops(trace: Trace) -> list[Stop]:
    """Stops: smoothed speed under 0.8 m/s for at least 6 s; neighbours within 25 m are merged."""
    stopped = np.nan_to_num(trace.speed, nan=np.inf) < STOP_SPEED_MS
    raw: list[Stop] = []
    for first, last in _runs(stopped):
        duration = float(trace.t[last] - trace.t[first])
        if duration < STOP_MIN_S:
            continue
        sl = slice(first, last + 1)
        raw.append(
            Stop(
                first,
                last,
                duration,
                float(trace.lat[sl].mean()),
                float(trace.lon[sl].mean()),
                float(trace.t[first]),
            )
        )
    merged: list[Stop] = []
    for stop in raw:
        prev = merged[-1] if merged else None
        if prev is not None:
            gap = stop.t_s - float(trace.t[prev.last_idx])
            mid_a = (prev.first_idx + prev.last_idx) // 2
            mid_b = (stop.first_idx + stop.last_idx) // 2
            near = math.hypot(trace.x[mid_a] - trace.x[mid_b], trace.y[mid_a] - trace.y[mid_b])
            if gap <= STOP_MERGE_GAP_S and near <= STOP_MERGE_M:
                prev.last_idx = stop.last_idx
                prev.duration_s += stop.duration_s
                continue
        merged.append(stop)
    return merged


class _Detector:
    def __init__(
        self,
        trace: Trace,
        match: MatchResult,
        plan_edges: Sequence[Edge] | None,
        graph: nx.MultiDiGraph,
        context: ContextIndex,
    ) -> None:
        self.trace, self.match, self.graph, self.context = trace, match, graph, context
        self.plan = list(plan_edges or [])
        self.edge_data = best_edges(graph)
        self.plan_directed = set(self.plan)
        self.plan_keys = {_undirected(e) for e in self.plan}
        self.stops = find_stops(trace)
        self._kx = 111_320.0 * math.cos(math.radians(float(trace.lat[0])))
        self._trace_xy = np.column_stack((trace.lon * self._kx, trace.lat * 110_540.0))
        self._point_keys = [None if e is None else _undirected(e) for e in match.point_edges]

    def _points_on(self, edges: Sequence[Edge]) -> list[int]:
        """Trace points matched to the first of these plan edges the matcher placed any on."""
        for edge in edges:
            key = _undirected(edge)
            hits = [i for i, k in enumerate(self._point_keys) if k == key]
            if hits:
                return hits
        return []

    def _window(self, first: int, last: int) -> slice:
        """Trace points between the plan edges around plan[first..last], else the whole run.

        Without it, any time the run came near the stretch would count, also a street run
        alongside it at another time.
        """
        reach = SKIPPED_NEIGHBOUR_EDGES
        before = self._points_on(self.plan[max(0, first - reach) : first][::-1])
        after = self._points_on(self.plan[last + 1 : last + 1 + reach])
        pairs = [(a - b, b, a) for b in before for a in after[np.searchsorted(after, b) :][:1]]
        if not pairs:
            return slice(None)
        _, b, a = min(pairs)
        return slice(b, a + 1)

    def _ran_along(self, edges: Sequence[Edge], window: slice = slice(None)) -> bool:
        """Did the recording pass close to most of these edges (whatever the matcher chose)?"""
        points = self._trace_xy[window]
        if len(points) == 0:
            return False
        samples: list[tuple[float, float]] = []
        for u, v in edges:
            data = self.edge_data.get((u, v))
            if data is None:
                data, (u, v) = self.edge_data.get((v, u)), (v, u)
            if data is None:
                continue
            geometry = _edge_coords(self.graph, u, v, data)
            coords = [(x * self._kx, y * 110_540.0) for x, y in geometry]
            for (ax, ay), (bx, by) in zip(coords, coords[1:], strict=False):
                steps = max(1, int(math.hypot(bx - ax, by - ay) // SKIPPED_SAMPLE_M))
                samples += [
                    (ax + (bx - ax) * k / steps, ay + (by - ay) * k / steps) for k in range(steps)
                ]
        if not samples:
            return False
        dist, _ = cKDTree(points).query(np.asarray(samples))
        return float(np.mean(dist <= SKIPPED_COVERED_M)) >= SKIPPED_COVERED_SHARE

    def length(self, edge: Edge) -> float:
        data = self.edge_data.get(edge) or self.edge_data.get((edge[1], edge[0])) or {}
        return float(data.get("length", 0.0))

    def way_id(self, edge: Edge | None) -> int | None:
        if edge is None:
            return None
        data = self.edge_data.get(edge)
        return None if not data or data.get("way_id") is None else int(data["way_id"])

    def node_xy(self, node: int) -> tuple[float, float]:
        data = self.graph.nodes[node]
        return float(data["y"]), float(data["x"])  # lat, lon

    def nearest_point(self, lat: float, lon: float) -> int:
        kx = 111_320.0 * math.cos(math.radians(float(self.trace.lat[0])))
        dx = (self.trace.lon - lon) * kx
        dy = (self.trace.lat - lat) * 110_540.0
        return int(np.argmin(np.hypot(dx, dy)))

    def stop_events(self) -> list[Event]:
        events = []
        for stop in self.stops:
            mid = (stop.first_idx + stop.last_idx) // 2
            edge = self.match.point_edges[mid]
            events.append(
                Event(
                    kind="stop",
                    lat=stop.lat,
                    lon=stop.lon,
                    t_s=stop.t_s,
                    magnitude=stop.duration_s,
                    u=edge[0] if edge else None,
                    v=edge[1] if edge else None,
                    way_id=self.way_id(edge),
                    context=self.context.kind_near(stop.lat, stop.lon),
                )
            )
        return events

    def skipped_events(self) -> list[Event]:
        visited = {_undirected(e) for e in self.match.edge_path}
        missing = np.array([_undirected(e) not in visited for e in self.plan], dtype=bool)
        events = []
        for first, last in _runs(missing):
            if first == 0 or last == len(self.plan) - 1:
                continue  # the plan ended or began there: nothing "else" was run
            length = sum(self.length(e) for e in self.plan[first : last + 1])
            stretch = self.plan[first : last + 1]
            if length < SKIPPED_MIN_M or self._ran_along(stretch, self._window(first, last)):
                continue
            edge = self.plan[first]
            lat, lon = self.node_xy(edge[0])
            idx = self.nearest_point(lat, lon)
            blocked = any(
                s.duration_s >= SUSPECT_BLOCKED_STOP_S
                and self._dist_m(lat, lon, s.lat, s.lon) <= SUSPECT_BLOCKED_RADIUS_M
                for s in self.stops
            )
            events.append(
                Event(
                    kind="skipped_segment",
                    lat=lat,
                    lon=lon,
                    t_s=float(self.trace.t[idx]),
                    magnitude=length,
                    u=edge[0],
                    v=edge[1],
                    way_id=self.way_id(edge),
                    extra={"suspect_blocked": blocked},
                )
            )
        return events

    @staticmethod
    def _dist_m(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
        kx = 111_320.0 * math.cos(math.radians((lat1 + lat2) / 2))
        return math.hypot((lon1 - lon2) * kx, (lat1 - lat2) * 110_540.0)

    def detour_events(self) -> list[Event]:
        path = self.match.edge_path
        nodes = [path[0][0], *(e[1] for e in path)] if path else []
        events = []
        i = 0
        while i < len(path):
            travelled = 0.0
            found = None
            for j in range(i + 1, len(nodes)):
                if j - 1 > i and path[j - 1][0] != path[j - 2][1]:
                    break  # a gap between matched pieces: no way back is known across it
                travelled += self.length(path[j - 1])
                if travelled > DETOUR_MAX_M:
                    break
                if nodes[j] == nodes[i]:
                    found = (j, travelled)
                    break
            if found is not None:
                j, travelled = found
                spur = path[i:j]
                if travelled >= DETOUR_MIN_M and all(
                    _undirected(e) not in self.plan_keys for e in spur
                ):
                    lat, lon = self.node_xy(nodes[i])
                    events.append(
                        Event(
                            kind="detour",
                            lat=lat,
                            lon=lon,
                            t_s=float(self.trace.t[self.nearest_point(lat, lon)]),
                            magnitude=travelled,
                            u=spur[0][0],
                            v=spur[0][1],
                            way_id=self.way_id(spur[0]),
                        )
                    )
                    i = j
                    continue
            i += 1
        return events

    def reversed_events(self) -> list[Event]:
        flags = np.array(
            [
                e not in self.plan_directed and (e[1], e[0]) in self.plan_directed
                for e in self.match.edge_path
            ],
            dtype=bool,
        )
        events = []
        for first, last in _runs(flags):
            run = self.match.edge_path[first : last + 1]
            length = sum(self.length(e) for e in run)
            if length < REVERSED_MIN_M:
                continue
            lat, lon = self.node_xy(run[0][0])
            events.append(
                Event(
                    kind="reversed",
                    lat=lat,
                    lon=lon,
                    t_s=float(self.trace.t[self.nearest_point(lat, lon)]),
                    magnitude=length,
                    u=run[0][0],
                    v=run[0][1],
                    way_id=self.way_id(run[0]),
                )
            )
        return events

    def slow_events(self) -> tuple[list[Event], float | None]:
        speed = self.trace.speed
        in_stop = np.zeros(len(self.trace), dtype=bool)
        for s in self.stops:
            in_stop[s.first_idx : s.last_idx + 1] = True
        moving = speed[np.isfinite(speed) & (speed >= STOP_SPEED_MS)]
        if moving.size == 0:
            return [], None
        run_median = float(np.median(moving))
        groups: list[list[tuple[int, int]]] = []
        current: list[tuple[int, int]] = []
        for visit in self.match.visits:
            sl = slice(visit.first_idx, visit.last_idx + 1)
            vals = speed[sl][np.isfinite(speed[sl]) & ~in_stop[sl]]
            slow = vals.size >= SLOW_MIN_POINTS and float(np.median(vals)) < SLOW_RATIO * run_median
            if slow:
                current.append((visit.first_idx, visit.last_idx))
            elif current:
                groups.append(current)
                current = []
        if current:
            groups.append(current)
        events = []
        for group in groups:
            length = sum(
                float(self.trace.dist[last] - self.trace.dist[first]) for first, last in group
            )
            if length < SLOW_MIN_M:
                continue
            vals = np.concatenate(
                [
                    speed[a : b + 1][np.isfinite(speed[a : b + 1]) & ~in_stop[a : b + 1]]
                    for a, b in group
                ]
            )
            first_idx = group[0][0]
            elapsed = sum(float(self.trace.t[b] - self.trace.t[a]) for a, b in group)
            lost = max(0.0, elapsed - length / run_median)
            edge = self.match.point_edges[first_idx]
            events.append(
                Event(
                    kind="slow_segment",
                    lat=float(self.trace.lat[first_idx]),
                    lon=float(self.trace.lon[first_idx]),
                    t_s=float(self.trace.t[first_idx]),
                    magnitude=float(np.median(vals)) / run_median * 100.0,
                    u=edge[0] if edge else None,
                    v=edge[1] if edge else None,
                    way_id=self.way_id(edge),
                    extra={"length_m": length, "time_lost_s": lost},
                )
            )
        return events, run_median


def detect_events(
    trace: Trace,
    match: MatchResult,
    plan_edges: Sequence[Edge] | None,
    graph: nx.MultiDiGraph,
    context: ContextIndex,
) -> tuple[list[Event], float | None]:
    """Return (events sorted by time, run median moving speed in m/s)."""
    det = _Detector(trace, match, plan_edges, graph, context)
    events = det.stop_events()
    slow, run_median = det.slow_events()
    events += slow
    if det.plan:
        events += det.skipped_events() + det.detour_events() + det.reversed_events()
    events.sort(key=lambda e: e.t_s)
    return events, run_median

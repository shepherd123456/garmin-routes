"""Closed running loop generator across nature, mixed, and far profiles."""
from __future__ import annotations

import logging
import math
from collections import Counter
from collections.abc import Sequence
from dataclasses import dataclass
from typing import Any

import networkx as nx
import osmnx as ox

from garmin_routes.config import LoopProfile, compute_edge_cost
from garmin_routes.exceptions import RoutingError
from garmin_routes.geometry import haversine, path_length_m, simplify_rdp
from garmin_routes.models import Coordinate, Route, Waypoint

logger = logging.getLogger(__name__)

_EARTH_RADIUS_M = 6_371_000.0
_BEARINGS_DEG: tuple[int, ...] = tuple(range(0, 360, 30))
_REUSE_PENALTY = 5.0
_MAX_SHARED_EDGE_RATIO = 0.60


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


def _canonical_edge(u: int, v: int) -> tuple[int, int]:
    return (u, v) if u <= v else (v, u)


def _km_label(target_km: float) -> str:
    formatted = f"{target_km:.1f}".rstrip("0").rstrip(".")
    return formatted or "0"


class LoopPlanner:
    """Generates closed running loops along a spectrum from nature-heavy to farthest reach."""

    def __init__(self, graph: nx.MultiDiGraph | nx.Graph) -> None:
        if graph.number_of_nodes() == 0:
            raise RoutingError("Graph contains no nodes.")
        self._graph = self._largest_connected_component(graph)
        if "crs" not in self._graph.graph:
            self._graph.graph["crs"] = "epsg:4326"

    @staticmethod
    def _largest_connected_component(graph: nx.MultiDiGraph | nx.Graph) -> nx.MultiDiGraph | nx.Graph:
        if graph.is_directed():
            components = list(nx.strongly_connected_components(graph))
        else:
            components = list(nx.connected_components(graph))
        if not components:
            raise RoutingError("Graph has no connected components.")
        largest = max(components, key=len)
        return graph.subgraph(largest).copy()

    def _node_coord(self, node_id: int) -> Coordinate:
        data = self._graph.nodes[node_id]
        return Coordinate(lat=float(data["y"]), lon=float(data["x"]))

    def _nearest_node(self, coord: Coordinate) -> int:
        node_id = ox.nearest_nodes(self._graph, coord.lon, coord.lat)
        return int(node_id.item() if hasattr(node_id, "item") else node_id)

    def _prepare_profile_graph(self, profile: LoopProfile) -> nx.MultiDiGraph | nx.Graph:
        work = self._graph.copy()
        if work.is_multigraph():
            for _, _, _, data in work.edges(keys=True, data=True):
                data["cost"] = compute_edge_cost(data, profile)
        else:
            for _, _, data in work.edges(data=True):
                data["cost"] = compute_edge_cost(data, profile)
        return work

    @staticmethod
    def _best_edge_data(graph: nx.MultiDiGraph | nx.Graph, u: int, v: int) -> dict[str, Any]:
        edge_data = graph.get_edge_data(u, v)
        if not edge_data:
            return {}
        if graph.is_multigraph():
            return min(
                edge_data.values(),
                key=lambda d: float(d.get("cost", d.get("length", float("inf")))),
            )
        return edge_data

    @staticmethod
    def _penalize_edge_both_directions(
        graph: nx.MultiDiGraph | nx.Graph,
        u: int,
        v: int,
        factor: float = _REUSE_PENALTY,
    ) -> None:
        for a, b in ((u, v), (v, u)):
            edge_data = graph.get_edge_data(a, b)
            if not edge_data:
                continue
            if graph.is_multigraph():
                for data in edge_data.values():
                    data["cost"] = float(data.get("cost", 1.0)) * factor
            else:
                edge_data["cost"] = float(edge_data.get("cost", 1.0)) * factor

    def _segment_coords(
        self,
        graph: nx.MultiDiGraph | nx.Graph,
        u: int,
        v: int,
    ) -> list[Coordinate]:
        data = self._best_edge_data(graph, u, v)
        geom = data.get("geometry")
        if geom is not None and hasattr(geom, "coords"):
            pts = [Coordinate(lat=float(lat), lon=float(lon)) for lon, lat in geom.coords]
            if len(pts) >= 2:
                u_coord = self._node_coord(u)
                if haversine(u_coord, pts[-1]) < haversine(u_coord, pts[0]):
                    pts.reverse()
                return pts
        return [self._node_coord(u), self._node_coord(v)]

    def _evaluate_leg_sequence(
        self,
        base_graph: nx.MultiDiGraph | nx.Graph,
        via_nodes: Sequence[int],
        start_node: int,
        profile: LoopProfile,
        target_km: float,
        max_points: int = 3500,
    ) -> LoopCandidate | None:
        work = base_graph.copy()
        legs = [start_node, *via_nodes, start_node]

        traversed_edges: list[tuple[int, int]] = []
        edge_lengths: list[float] = []
        green_lengths: list[float] = []
        unpaved_lengths: list[float] = []
        track: list[Coordinate] = []

        for a, b in zip(legs, legs[1:]):
            if a == b:
                continue
            try:
                node_path = nx.shortest_path(work, a, b, weight="cost")
            except nx.NetworkXNoPath:
                return None

            for u, v in zip(node_path, node_path[1:]):
                data = self._best_edge_data(work, u, v)
                seg_len = float(data.get("length", haversine(self._node_coord(u), self._node_coord(v))))
                green_share = max(0.0, min(1.0, float(data.get("green_share", 0.0))))
                is_unpaved = bool(data.get("unpaved", False))

                traversed_edges.append(_canonical_edge(u, v))
                edge_lengths.append(seg_len)
                green_lengths.append(seg_len * green_share)
                unpaved_lengths.append(seg_len if is_unpaved else 0.0)

                for coord in self._segment_coords(work, u, v):
                    if not track or track[-1] != coord:
                        track.append(coord)

            for u, v in zip(node_path, node_path[1:]):
                self._penalize_edge_both_directions(work, u, v)

        if len(track) < 2:
            return None

        start_coord = self._node_coord(start_node)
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

        counts: Counter[tuple[int, int]] = Counter()
        repeated_m = 0.0
        for edge, seg_len in zip(traversed_edges, edge_lengths):
            counts[edge] += 1
            if counts[edge] > 1:
                repeated_m += seg_len
        overlap_frac = repeated_m / length_m

        max_dist_m = max(haversine(start_coord, pt) for pt in track)

        tol = 1.0
        simplified_track = track
        while len(simplified_track) > max_points and tol < 20.0:
            simplified_track = simplify_rdp(simplified_track, tol)
            tol += 1.0
        simplified_track[0] = start_coord
        simplified_track[-1] = start_coord

        if profile == LoopProfile.NATURE:
            score = 0.65 * green_frac + 0.35 * unpaved_frac - 0.50 * overlap_frac
        elif profile == LoopProfile.MIXED:
            score = 0.55 * green_frac + 0.25 * unpaved_frac - 0.45 * overlap_frac
        else:
            reach_ratio = max_dist_m / max(target_km * 1000.0, 1.0)
            score = reach_ratio - 0.15 * overlap_frac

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
        )

    def _generate_ring_candidates(
        self,
        base_graph: nx.MultiDiGraph | nx.Graph,
        start_node: int,
        start_coord: Coordinate,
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
                via_nodes = [
                    self._nearest_node(
                        _destination_point(start_coord, (bearing_offset + k * 120) % 360, radius_m)
                    )
                    for k in range(3)
                ]
                cand = self._evaluate_leg_sequence(
                    base_graph, via_nodes, start_node, profile, target_km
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
        base_graph: nx.MultiDiGraph | nx.Graph,
        start_node: int,
        start_coord: Coordinate,
        target_km: float,
        tolerance: float,
    ) -> list[LoopCandidate]:
        target_m = target_km * 1000.0
        candidates: list[LoopCandidate] = []

        for bearing in _BEARINGS_DEG:
            lo = 0.0
            hi = target_m * 0.52
            best_in_tol: LoopCandidate | None = None

            for _ in range(12):
                mid = 0.5 * (lo + hi)
                via_node = self._nearest_node(_destination_point(start_coord, bearing, mid))
                cand = self._evaluate_leg_sequence(
                    base_graph, [via_node], start_node, LoopProfile.FAR, target_km
                )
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

        return candidates

    @staticmethod
    def _shared_edge_ratio(a: LoopCandidate, b: LoopCandidate) -> float:
        denom = min(len(a.unique_edges), len(b.unique_edges))
        if denom == 0:
            return 0.0
        return len(a.unique_edges & b.unique_edges) / denom

    @classmethod
    def _select_variants(
        cls,
        candidates: list[LoopCandidate],
        variants: int,
    ) -> list[LoopCandidate]:
        ordered = sorted(candidates, key=lambda c: c.score, reverse=True)
        chosen: list[LoopCandidate] = []
        for cand in ordered:
            if all(cls._shared_edge_ratio(cand, prev) < _MAX_SHARED_EDGE_RATIO for prev in chosen):
                chosen.append(cand)
                if len(chosen) >= variants:
                    break
        return chosen

    def build_loops(
        self,
        start: Coordinate,
        targets_km: Sequence[float],
        profiles: Sequence[LoopProfile] = (LoopProfile.NATURE, LoopProfile.MIXED, LoopProfile.FAR),
        variants: int = 2,
        tolerance: float = 0.07,
    ) -> list[LoopResult]:
        """Generate and select diverse running loops for each profile and target distance."""
        start_node = self._nearest_node(start)
        start_coord = self._node_coord(start_node)

        profile_graphs = {
            profile: self._prepare_profile_graph(profile)
            for profile in profiles
        }

        results: list[LoopResult] = []
        for profile in profiles:
            base_graph = profile_graphs[profile]
            for target_km in targets_km:
                if profile == LoopProfile.FAR:
                    cands = self._generate_far_candidates(
                        base_graph, start_node, start_coord, target_km, tolerance
                    )
                else:
                    cands = self._generate_ring_candidates(
                        base_graph, start_node, start_coord, profile, target_km, tolerance
                    )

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
                        )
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
        return results

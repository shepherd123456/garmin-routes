"""Route planning logic built on top of NetworkX graphs."""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence

import networkx as nx

from new_app.config import QUIET_HIGHWAY_WEIGHTS, RouteMode
from new_app.exceptions import RoutingError
from new_app.geometry import haversine, path_length_m, simplify_rdp
from new_app.models import Coordinate, Route, Waypoint

logger = logging.getLogger(__name__)


class RoutePlanner:
    """Computes loop walking/running routes through waypoints on an OSM graph."""

    def __init__(
        self,
        graph: nx.Graph,
        quiet_weights: Mapping[str, float] = QUIET_HIGHWAY_WEIGHTS,
        max_snap_distance_m: float = 300.0,
    ) -> None:
        self._graph = graph
        self._quiet_weights = quiet_weights
        self._max_snap_distance_m = max_snap_distance_m

    def nearest_node(self, coord: Coordinate) -> tuple[int, float]:
        """Find the nearest graph node and distance in meters to coord."""
        if self._graph.number_of_nodes() == 0:
            raise RoutingError("Graf neobsahuje zadne uzly.")

        best_node = None
        best_dist = float("inf")
        for node_id, data in self._graph.nodes(data=True):
            dist = haversine(coord, Coordinate(lat=data["y"], lon=data["x"]))
            if dist < best_dist:
                best_node, best_dist = node_id, dist

        assert best_node is not None
        return best_node, best_dist

    def _node_coord(self, node_id: int) -> Coordinate:
        data = self._graph.nodes[node_id]
        return Coordinate(lat=data["y"], lon=data["x"])

    def _apply_edge_costs(self, mode: RouteMode) -> None:
        for _, _, data in self._graph.edges(data=True):
            multiplier = (
                1.0
                if mode == RouteMode.SHORTEST
                else self._quiet_weights.get(data.get("highway", ""), 1.1)
            )
            data["cost"] = data["length"] * multiplier

    def _route_through(self, node_ids: Sequence[int], weight: str = "cost") -> list[Coordinate]:
        points: list[Coordinate] = []
        for a, b in zip(node_ids, node_ids[1:]):
            if a == b:
                continue
            for node_id in nx.shortest_path(self._graph, a, b, weight=weight):
                coord = self._node_coord(node_id)
                if not points or points[-1] != coord:
                    points.append(coord)
        return points

    def _select_waypoints(self, start_node: int, wp_nodes: Sequence[int], target_m: float) -> list[int]:
        def path_len(a: int, b: int) -> float:
            try:
                return float(nx.shortest_path_length(self._graph, a, b, weight="length"))
            except nx.NetworkXNoPath:
                return float("inf")

        remaining = list(wp_nodes)
        chosen: list[int] = []
        cur = start_node
        used_m = 0.0

        while remaining:
            remaining.sort(key=lambda n: path_len(cur, n))
            fit = [n for n in remaining if used_m + path_len(cur, n) + path_len(n, start_node) <= target_m]
            if not fit:
                break
            nxt = fit[0]
            used_m += path_len(cur, nxt)
            chosen.append(nxt)
            remaining.remove(nxt)
            cur = nxt
        return chosen

    def _order_greedy(self, start_node: int, wp_nodes: Sequence[int]) -> list[int]:
        remaining = list(wp_nodes)
        ordered: list[int] = []
        cur = start_node
        while remaining:
            cur_coord = self._node_coord(cur)
            remaining.sort(key=lambda n: haversine(cur_coord, self._node_coord(n)))
            cur = remaining.pop(0)
            ordered.append(cur)
        return ordered

    def build_route(
        self,
        start: Coordinate,
        waypoints: Sequence[Waypoint],
        mode: RouteMode = RouteMode.QUIET,
        target_km: float | None = None,
        reorder: bool = True,
        max_points: int = 3000,
    ) -> Route:
        """Build a closed-loop Route starting and ending near start."""
        self._apply_edge_costs(mode)
        start_node, start_dist = self.nearest_node(start)
        if start_dist > self._max_snap_distance_m:
            logger.warning("Start je %.0f m od nejblizsi cesty.", start_dist)

        named: dict[int, str] = {}
        for wp in waypoints:
            node_id, dist = self.nearest_node(wp.coord)
            if dist > self._max_snap_distance_m:
                logger.warning("'%s' je %.0f m od nejblizsi cesty - preskakuji.", wp.name, dist)
                continue
            named[node_id] = wp.name

        nodes = list(named)
        if target_km is not None:
            nodes = self._select_waypoints(start_node, nodes, target_km * 1000.0)
        elif reorder:
            nodes = self._order_greedy(start_node, nodes)

        track = self._route_through([start_node, *nodes, start_node])
        length_m = path_length_m(track)

        tol = 1.0
        while len(track) > max_points and tol < 20.0:
            track = simplify_rdp(track, tol)
            tol += 1.0

        out_waypoints = [Waypoint("Start/Cil", self._node_coord(start_node))] + [
            Waypoint(named[n], self._node_coord(n)) for n in nodes
        ]
        return Route(track=track, waypoints=out_waypoints, length_m=length_m)

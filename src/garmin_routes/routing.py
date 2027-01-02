"""Route planning logic built on top of OSMnx and NetworkX graphs."""
from __future__ import annotations

import logging
from collections.abc import Mapping, Sequence
from typing import Any

import networkx as nx
import osmnx as ox

from garmin_routes.borders import start_node as node_on_this_side
from garmin_routes.config import QUIET_HIGHWAY_WEIGHTS, RouteMode
from garmin_routes.exceptions import RoutingError
from garmin_routes.geometry import haversine, path_length_m, simplify_rdp
from garmin_routes.models import Coordinate, Route, Waypoint
from garmin_routes.route_check import check_route, hard_violations

logger = logging.getLogger(__name__)


class RoutePlanner:
    """Computes loop walking/running routes through waypoints on an OSM graph."""

    def __init__(
        self,
        graph: nx.MultiDiGraph | nx.Graph,
        quiet_weights: Mapping[str, float] = QUIET_HIGHWAY_WEIGHTS,
        max_snap_distance_m: float = 300.0,
    ) -> None:
        self._graph = graph
        if "crs" not in self._graph.graph:
            self._graph.graph["crs"] = "epsg:4326"
        self._quiet_weights = quiet_weights
        self._max_snap_distance_m = max_snap_distance_m

    def nearest_node(self, coord: Coordinate) -> tuple[int, float]:
        """Find the nearest graph node and distance in meters to coord."""
        if self._graph.number_of_nodes() == 0:
            raise RoutingError("Graf neobsahuje zadne uzly.")

        node_id, dist = ox.nearest_nodes(
            self._graph,
            coord.lon,
            coord.lat,
            return_dist=True,
        )
        resolved_id = node_id.item() if hasattr(node_id, "item") else node_id
        return resolved_id, float(dist)

    def _snap(self, coord: Coordinate) -> tuple[int, float]:
        """The nearest node that is not behind a state border, and its distance in metres."""
        if not self._graph.graph.get("borders"):
            return self.nearest_node(coord)
        away = {node: haversine(coord, self._node_coord(node)) for node in self._graph}
        if not away:
            raise RoutingError("Graf neobsahuje zadne uzly.")
        node = node_on_this_side(self._graph, coord, sorted(away, key=away.__getitem__))
        return node, away[node]

    def _reachable(self, start_node: int) -> set[int]:
        """The nodes with a way there and back from the start."""
        if not self._graph.is_directed():
            return nx.node_connected_component(self._graph, start_node)
        there = nx.descendants(self._graph, start_node)
        return (there & nx.ancestors(self._graph, start_node)) | {start_node}

    def _node_coord(self, node_id: int) -> Coordinate:
        data = self._graph.nodes[node_id]
        return Coordinate(lat=float(data["y"]), lon=float(data["x"]))

    def _highway_multiplier(self, highway: str | Sequence[str] | None) -> float:
        if isinstance(highway, (list, tuple)):
            if not highway:
                return 1.1
            return max(self._quiet_weights.get(str(h), 1.1) for h in highway)
        if highway is None:
            return 1.1
        return self._quiet_weights.get(str(highway), 1.1)

    def _apply_edge_costs(self, mode: RouteMode) -> None:
        for _, _, data in self._graph.edges(data=True):
            multiplier = (
                1.0
                if mode == RouteMode.SHORTEST
                else self._highway_multiplier(data.get("highway"))
            )
            data["cost"] = float(data["length"]) * multiplier

    def _best_edge_data(self, u: int, v: int, weight: str) -> dict[str, Any]:
        edge_data = self._graph.get_edge_data(u, v)
        if not edge_data:
            return {}
        if self._graph.is_multigraph():
            return min(
                edge_data.values(),
                key=lambda d: float(d.get(weight, d.get("length", float("inf")))),
            )
        return edge_data

    def _segment_coords(self, u: int, v: int, weight: str) -> list[Coordinate]:
        data = self._best_edge_data(u, v, weight)
        geom = data.get("geometry")
        if geom is not None and hasattr(geom, "coords"):
            pts = [Coordinate(lat=float(lat), lon=float(lon)) for lon, lat in geom.coords]
            if len(pts) >= 2:
                u_coord = self._node_coord(u)
                if haversine(u_coord, pts[-1]) < haversine(u_coord, pts[0]):
                    pts.reverse()
                return pts
        return [self._node_coord(u), self._node_coord(v)]

    def _route_through(
        self, node_ids: Sequence[int], weight: str = "cost"
    ) -> tuple[list[Coordinate], list[int]]:
        """The track through the nodes and every node it passes."""
        points: list[Coordinate] = []
        passed: list[int] = [node_ids[0]]
        for a, b in zip(node_ids, node_ids[1:], strict=False):
            if a == b:
                continue
            path = ox.shortest_path(self._graph, a, b, weight=weight)
            if path is None:
                raise RoutingError(f"Nelze najit trasu mezi uzly {a} a {b}.")
            passed += path[1:]
            for u, v in zip(path, path[1:], strict=False):
                for coord in self._segment_coords(u, v, weight):
                    if not points or points[-1] != coord:
                        points.append(coord)
        return points, passed

    def _select_waypoints(
        self,
        start_node: int,
        wp_nodes: Sequence[int],
        target_m: float,
    ) -> list[int]:
        def path_len(a: int, b: int) -> float:
            if a == b:
                return 0.0
            path = ox.shortest_path(self._graph, a, b, weight="length")
            if not path:
                return float("inf")
            total = 0.0
            for u, v in zip(path, path[1:], strict=False):
                data = self._best_edge_data(u, v, "length")
                if not data:
                    return float("inf")
                total += float(data.get("length", 0.0))
            return total

        remaining = list(wp_nodes)
        chosen: list[int] = []
        cur = start_node
        used_m = 0.0

        while remaining:
            remaining.sort(key=lambda n: path_len(cur, n))
            fit = [
                n
                for n in remaining
                if used_m + path_len(cur, n) + path_len(n, start_node) <= target_m
            ]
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
        """Build a closed-loop Route starting and ending near start.

        Neither the start nor a waypoint is moved over a state border. A waypoint with no way
        there and back is left out, and a route that breaks a hard rule is refused.
        """
        self._apply_edge_costs(mode)
        start_node, start_dist = self._snap(start)
        if start_dist > self._max_snap_distance_m:
            logger.warning("Start je %.0f m od nejblizsi cesty.", start_dist)

        named: dict[int, str] = {}
        reachable = self._reachable(start_node)
        unreachable = 0
        for wp in waypoints:
            try:
                node_id, dist = self._snap(wp.coord)
            except RoutingError:  # every street near it is behind an external border
                node_id, dist = None, 0.0
            if dist > self._max_snap_distance_m:
                logger.warning("'%s' je %.0f m od nejblizsi cesty - preskakuji.", wp.name, dist)
                continue
            if node_id is None or node_id not in reachable:
                logger.warning("Na místo '%s' nevede povolená cesta, vynechávám.", wp.name)
                unreachable += 1
                continue
            named[node_id] = wp.name
        if unreachable and not named:
            raise RoutingError("Na žádné ze zadaných míst od startu nevede povolená cesta.")

        nodes = list(named)
        if target_km is not None:
            nodes = self._select_waypoints(start_node, nodes, target_km * 1000.0)
        elif reorder:
            nodes = self._order_greedy(start_node, nodes)

        track, passed = self._route_through([start_node, *nodes, start_node])
        broken = hard_violations(check_route(self._graph, passed))
        if broken:
            raise RoutingError(
                "Trasa by porušila pravidla pro chodce ("
                + ", ".join(f"{v.code} x{v.count}" for v in broken)
                + "). Zvol jiná místa."
            )
        length_m = path_length_m(track)

        tol = 1.0
        while len(track) > max_points and tol < 20.0:
            track = simplify_rdp(track, tol)
            tol += 1.0

        out_waypoints = [Waypoint("Start/Cil", self._node_coord(start_node))] + [
            Waypoint(named[n], self._node_coord(n)) for n in nodes
        ]
        return Route(track=track, waypoints=out_waypoints, length_m=length_m)

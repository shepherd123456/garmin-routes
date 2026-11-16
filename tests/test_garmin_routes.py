"""Offline unit tests for the new_app package."""
from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

from new_app.config import RouteMode
from new_app.geocoding import NominatimGeocoder
from new_app.geometry import simplify_rdp
from new_app.gpx import GPX_NS, GpxExporter
from new_app.models import Coordinate, Waypoint
from new_app.osm import OsmGraphLoader
from new_app.routing import RoutePlanner


def _fake_overpass_data(n: int = 15, step: float = 0.0009, lat0: float = 49.5938, lon0: float = 17.2509):
    def pos(i: int, j: int) -> Coordinate:
        return Coordinate(
            lat=lat0 + (i - n // 2) * step,
            lon=lon0 + (j - n // 2) * step * 1.55,
        )

    elements = []
    wid = 1

    def add_way(cells: list[tuple[int, int]], highway: str) -> None:
        nonlocal wid
        wid += 1
        elements.append(
            {
                "type": "way",
                "id": wid,
                "nodes": [i * 100 + j + 1 for i, j in cells],
                "geometry": [{"lat": pos(i, j).lat, "lon": pos(i, j).lon} for i, j in cells],
                "tags": {"highway": highway},
            }
        )

    for i in range(n):
        add_way([(i, j) for j in range(n)], "primary" if i == 7 else "residential")
    for j in range(n):
        add_way([(i, j) for i in range(n)], "footway" if j == 3 else "residential")

    return {"elements": elements}, pos


class RoutePlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.data, self.pos = _fake_overpass_data()
        self.loader = OsmGraphLoader()

    def test_loop_route_and_gpx_export(self) -> None:
        graph = self.loader.parse(self.data)
        planner = RoutePlanner(graph)
        waypoints = [
            Waypoint("A", self.pos(2, 3)),
            Waypoint("B", self.pos(12, 11)),
            Waypoint("C", self.pos(12, 3)),
        ]
        route = planner.build_route(self.pos(7, 7), waypoints)

        self.assertEqual(route.track[0], route.track[-1])
        self.assertGreater(route.length_m, 1000)
        self.assertEqual(len(route.waypoints), 4)

        with tempfile.TemporaryDirectory() as tmpdir:
            gpx_path = Path(tmpdir) / "test.gpx"
            GpxExporter().write(gpx_path, "Selftest", route)
            root = ET.parse(gpx_path).getroot()
            ns = {"g": GPX_NS}
            self.assertEqual(len(root.findall(".//g:trkpt", ns)), len(route.track))
            self.assertEqual(len(root.findall("g:wpt", ns)), 4)

        simplified = simplify_rdp(route.track, 5.0)
        self.assertEqual(simplified[0], route.track[0])
        self.assertEqual(simplified[-1], route.track[-1])

    def test_target_km_budget(self) -> None:
        planner = RoutePlanner(self.loader.parse(self.data))
        waypoints = [
            Waypoint("A", self.pos(2, 3)),
            Waypoint("B", self.pos(12, 11)),
            Waypoint("C", self.pos(12, 3)),
        ]
        route = planner.build_route(self.pos(7, 7), waypoints, target_km=3.5)
        self.assertTrue(1 <= len(route.waypoints) - 1 < 3)
        self.assertLessEqual(route.length_m, 3500 * 1.35)

        empty_route = planner.build_route(self.pos(7, 7), waypoints, target_km=0.5)
        self.assertEqual(empty_route.length_m, 0.0)
        self.assertEqual(len(empty_route.waypoints), 1)

    def test_quiet_avoids_primary_road(self) -> None:
        def primary_share(mode: RouteMode) -> float:
            planner = RoutePlanner(self.loader.parse(self.data))
            route = planner.build_route(
                self.pos(7, 1),
                [Waypoint("X", self.pos(7, 13))],
                mode=mode,
            )
            primary_lat = self.pos(7, 0).lat
            return sum(abs(pt.lat - primary_lat) < 1e-7 for pt in route.track) / len(route.track)

        self.assertLess(primary_share(RouteMode.QUIET), primary_share(RouteMode.SHORTEST))

    def test_geocoder_parses_coordinates(self) -> None:
        geocoder = NominatimGeocoder()
        self.assertEqual(geocoder.geocode("49.59, 17.26"), Coordinate(49.59, 17.26))


if __name__ == "__main__":
    unittest.main()

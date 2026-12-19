"""Offline unit tests for the garmin_routes package."""
from __future__ import annotations

import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import patch

import networkx as nx
import osmnx as ox
import requests
from click.testing import CliRunner

from garmin_routes.cli import main
from garmin_routes.config import RouteMode
from garmin_routes.exceptions import OverpassError
from garmin_routes.geocoding import NominatimGeocoder
from garmin_routes.geometry import haversine, simplify_rdp
from garmin_routes.gpx import GPX_NS, GpxExporter
from garmin_routes.models import Coordinate, Waypoint
from garmin_routes.osm import OsmGraphLoader, OverpassClient, normalize_overpass_url
from garmin_routes.routing import RoutePlanner


def tiny_osm(at: Coordinate) -> str:
    """One footpath from an invented point, as Overpass would send it."""
    return f"""<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="1" lat="{at.lat}" lon="{at.lon}"/>
  <node id="2" lat="{at.lat + 0.001}" lon="{at.lon}"/>
  <way id="1"><nd ref="1"/><nd ref="2"/><tag k="highway" v="path"/></way>
</osm>
"""


def _synthetic_walk_graph(
    n: int = 15,
    step: float = 0.0009,
    lat0: float = 49.5938,
    lon0: float = 17.2509,
) -> tuple[nx.MultiDiGraph, object]:
    def pos(i: int, j: int) -> Coordinate:
        return Coordinate(
            lat=lat0 + (i - n // 2) * step,
            lon=lon0 + (j - n // 2) * step * 1.55,
        )

    graph = nx.MultiDiGraph(crs="epsg:4326")
    for i in range(n):
        for j in range(n):
            coord = pos(i, j)
            graph.add_node(i * 100 + j + 1, x=coord.lon, y=coord.lat)

    def add_bidirectional_edge(
        u: int, v: int, c_u: Coordinate, c_v: Coordinate, highway: str
    ) -> None:
        length_m = haversine(c_u, c_v)
        graph.add_edge(u, v, length=length_m, highway=highway)
        graph.add_edge(v, u, length=length_m, highway=highway)

    for i in range(n):
        highway = "primary" if i == 7 else "residential"
        for j in range(n - 1):
            u = i * 100 + j + 1
            v = i * 100 + (j + 1) + 1
            add_bidirectional_edge(u, v, pos(i, j), pos(i, j + 1), highway)

    for j in range(n):
        highway = "footway" if j == 3 else "residential"
        for i in range(n - 1):
            u = i * 100 + j + 1
            v = (i + 1) * 100 + j + 1
            add_bidirectional_edge(u, v, pos(i, j), pos(i + 1, j), highway)

    return graph, pos


class RoutePlannerTests(unittest.TestCase):
    def setUp(self) -> None:
        self.graph, self.pos = _synthetic_walk_graph()

    def test_loop_route_and_gpx_export(self) -> None:
        planner = RoutePlanner(self.graph)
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
        planner = RoutePlanner(self.graph)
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
            planner = RoutePlanner(self.graph.copy())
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

    def test_graphml_cache_roundtrip(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            cache_file = Path(tmpdir) / "map.graphml"
            client = OverpassClient(endpoints=("https://example.invalid/api/interpreter",))

            with patch.object(
                client, "fetch_map", return_value=(self.graph, None)
            ) as mock_fetch:
                loader = OsmGraphLoader(client=client)
                first = loader.load(self.pos(7, 7), 1000, cache_path=cache_file)
                second = loader.load(self.pos(7, 7), 1000, cache_path=cache_file)

            self.assertEqual(mock_fetch.call_count, 1)
            self.assertTrue(cache_file.exists())
            self.assertEqual(first.number_of_nodes(), second.number_of_nodes())
            self.assertEqual(first.number_of_edges(), second.number_of_edges())

    def test_overpass_retry_and_endpoint_fallback(self) -> None:
        self.assertEqual(
            normalize_overpass_url("https://overpass.private.coffee/api/interpreter"),
            "https://overpass.private.coffee/api",
        )
        self.assertEqual(
            normalize_overpass_url("https://overpass-api.de/api"),
            "https://overpass-api.de/api",
        )

        resp_429 = requests.Response()
        resp_429.status_code = 429
        err_429 = requests.exceptions.HTTPError("429 Too Many Requests", response=resp_429)

        seen_urls: list[str] = []
        original_url = ox.settings.overpass_url

        def fake_download(query: str, path: Path, timeout_s: int) -> None:
            seen_urls.append(ox.settings.overpass_url)
            if len(seen_urls) <= 2:
                raise err_429
            path.write_text(tiny_osm(self.pos(7, 7)), encoding="utf-8")

        client = OverpassClient(
            endpoints=(
                "https://first.example/api/interpreter",
                "https://second.example/api/interpreter",
            ),
            max_attempts=2,
            backoff_min_s=0.0,
            backoff_max_s=0.0,
        )

        with patch("garmin_routes.osm._download_overpass", side_effect=fake_download):
            loaded, _ = client.fetch_map(self.pos(7, 7), 1000)

        self.assertEqual(loaded.number_of_edges(), 2)
        self.assertEqual(
            seen_urls,
            [
                "https://first.example/api",
                "https://first.example/api",
                "https://second.example/api",
            ],
        )
        self.assertEqual(ox.settings.overpass_url, original_url)

    def test_overpass_raises_when_all_endpoints_fail(self) -> None:
        client = OverpassClient(
            endpoints=("https://first.example/api/interpreter",),
            max_attempts=2,
            backoff_min_s=0.0,
            backoff_max_s=0.0,
        )
        with patch(
            "garmin_routes.osm._download_overpass",
            side_effect=RuntimeError("Server returned status code 503"),
        ) as mock_gfp:
            with self.assertRaises(OverpassError):
                client.fetch_map(self.pos(7, 7), 1000)
        self.assertEqual(mock_gfp.call_count, 2)

    def test_cli_validation_and_help(self) -> None:
        runner = CliRunner()

        help_result = runner.invoke(main, ["--help"])
        self.assertEqual(help_result.exit_code, 0)
        self.assertIn("--preset", help_result.output)

        missing_wp = runner.invoke(main, [])
        self.assertNotEqual(missing_wp.exit_code, 0)

        conflict = runner.invoke(main, ["--preset", "centrum", "--keep-order", "--target-km", "5"])
        self.assertNotEqual(conflict.exit_code, 0)


if __name__ == "__main__":
    unittest.main()

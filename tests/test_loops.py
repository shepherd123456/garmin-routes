"""Offline unit tests for running loop generation, tile caching, map export, and local server."""
from __future__ import annotations

import csv
import json
import os
import tempfile
import unittest
import urllib.request
import xml.etree.ElementTree as ET
from pathlib import Path
from unittest.mock import MagicMock, patch

import geopandas as gpd
import networkx as nx
import osmnx as ox
import requests
import shapely
from click.testing import CliRunner

from garmin_routes.config import GEOFABRIK_REGIONS, LoopProfile
from garmin_routes.exceptions import OverpassError
from garmin_routes.extract import LoopMapLoader, OsmExtractReader, OsmTileStore
from garmin_routes.geocoding import NominatimGeocoder
from garmin_routes.geometry import haversine
from garmin_routes.gpx import GPX_NS
from garmin_routes.loops import LoopCandidate, LoopPlanner
from garmin_routes.loops_cli import main as loops_main
from garmin_routes.map_export import write_loops_map
from garmin_routes.models import Coordinate, Route
from garmin_routes.osm import OverpassClient, enrich_graph_attributes, make_cache_key
from garmin_routes.show_cli import LocalMapServer
from garmin_routes.show_cli import main as show_main


def _synthetic_loop_grid(
    n: int = 23,
    step: float = 0.001,
    lat0: float = 49.5938,
    lon0: float = 17.2509,
) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame, Coordinate]:
    center_idx = n // 2

    def pos(i: int, j: int) -> Coordinate:
        return Coordinate(
            lat=lat0 + (i - center_idx) * step,
            lon=lon0 + (j - center_idx) * step * 1.55,
        )

    graph = nx.MultiDiGraph(crs="epsg:4326")
    for i in range(n):
        for j in range(n):
            c = pos(i, j)
            graph.add_node(i * 100 + j + 1, x=c.lon, y=c.lat)

    def add_edge(
        u: int, v: int, c_u: Coordinate, c_v: Coordinate, highway: str, surface: str
    ) -> None:
        length_m = haversine(c_u, c_v)
        graph.add_edge(u, v, length=length_m, highway=highway, surface=surface)
        graph.add_edge(v, u, length=length_m, highway=highway, surface=surface)

    for i in range(n):
        for j in range(n - 1):
            u = i * 100 + j + 1
            v = i * 100 + (j + 1) + 1
            in_park_band = i <= center_idx and j <= center_idx
            hw = "path" if in_park_band else "residential"
            surf = "dirt" if in_park_band else "asphalt"
            add_edge(u, v, pos(i, j), pos(i, j + 1), hw, surf)

    for j in range(n):
        for i in range(n - 1):
            u = i * 100 + j + 1
            v = (i + 1) * 100 + j + 1
            in_park_band = i < center_idx and j <= center_idx
            hw = "footway" if in_park_band else "residential"
            surf = "gravel" if in_park_band else "asphalt"
            add_edge(u, v, pos(i, j), pos(i + 1, j), hw, surf)

    # Green park polygon covering the south-west quadrant around and south-west of start
    sw = pos(0, 0)
    ne = pos(center_idx, center_idx)
    park_poly = shapely.box(sw.lon - 0.0005, sw.lat - 0.0005, ne.lon + 0.0005, ne.lat + 0.0005)
    green_gdf = gpd.GeoDataFrame({"geometry": [park_poly]}, geometry="geometry", crs="EPSG:4326")

    return graph, green_gdf, pos(center_idx, center_idx)


class LoopsAndExtractTests(unittest.TestCase):
    def setUp(self) -> None:
        self.graph, self.green_gdf, self.start = _synthetic_loop_grid()
        enrich_graph_attributes(self.graph, self.green_gdf)

    def test_cz_size_hint_updated(self) -> None:
        self.assertEqual(GEOFABRIK_REGIONS["cz"], ("europe/czech-republic", "~950 MB"))

    def test_loop_length_closure_and_profile_behavior(self) -> None:
        planner = LoopPlanner(self.graph)
        target_km = 2.4
        tolerance = 0.07

        results = planner.build_loops(
            start=self.start,
            targets_km=[target_km],
            profiles=[LoopProfile.NATURE, LoopProfile.MIXED, LoopProfile.FAR],
            variants=2,
            tolerance=tolerance,
        )
        self.assertGreater(len(results), 0)

        by_profile: dict[LoopProfile, list] = {p: [] for p in LoopProfile}
        for res in results:
            by_profile[res.profile].append(res)
            # Closed loop starts and ends at exact same coordinate near start
            self.assertEqual(res.route.track[0], res.route.track[-1])
            self.assertLess(haversine(res.route.track[0], self.start), 10.0)
            # Length within tolerance
            self.assertLessEqual(abs(res.length_km - target_km) / target_km, tolerance)

        self.assertTrue(by_profile[LoopProfile.NATURE])
        self.assertTrue(by_profile[LoopProfile.FAR])

        best_nature = by_profile[LoopProfile.NATURE][0]
        best_far = max(by_profile[LoopProfile.FAR], key=lambda r: r.max_distance_from_start_km)

        self.assertGreater(best_nature.green_share_pct, best_far.green_share_pct)
        self.assertGreater(
            best_far.max_distance_from_start_km, best_nature.max_distance_from_start_km
        )

    def test_loop_planner_crops_at_routing_time_and_reports_profile_timing(self) -> None:
        big_graph = self.graph.copy()
        # Add an uncropped distant cluster ~15 km north that should be excluded at routing time
        far_a, far_b = 900_001, 900_002
        big_graph.add_node(far_a, x=self.start.lon, y=self.start.lat + 0.15)
        big_graph.add_node(far_b, x=self.start.lon + 0.001, y=self.start.lat + 0.15)
        big_graph.add_edge(
            far_a, far_b, length=100.0, highway="path", green_share=1.0, unpaved=True
        )
        big_graph.add_edge(
            far_b, far_a, length=100.0, highway="path", green_share=1.0, unpaved=True
        )

        events: list[tuple[str, float, str]] = []
        planner = LoopPlanner(big_graph)
        results = planner.build_loops(
            start=self.start,
            targets_km=[2.4],
            profiles=[LoopProfile.NATURE, LoopProfile.FAR],
            variants=1,
            tolerance=0.07,
            progress_cb=lambda phase, frac, msg: events.append((phase, frac, msg)),
        )
        self.assertGreater(len(results), 0)
        self.assertLess(planner._graph.number_of_nodes(), big_graph.number_of_nodes())
        self.assertTrue(any("Routing nature:" in msg and "s" in msg for _, _, msg in events))
        self.assertTrue(any("Routing far:" in msg and "s" in msg for _, _, msg in events))

    def test_csr_dijkstra_multi_target_closure_and_tolerance(self) -> None:
        planner = LoopPlanner(self.graph)
        targets = [1.8, 2.4]
        tolerance = 0.07

        results = planner.build_loops(
            start=self.start,
            targets_km=targets,
            profiles=[LoopProfile.NATURE, LoopProfile.MIXED, LoopProfile.FAR],
            variants=2,
            tolerance=tolerance,
            min_reach_ratio=0.12,
        )
        self.assertGreater(len(results), 0)
        for res in results:
            self.assertEqual(res.route.track[0], res.route.track[-1])
            self.assertLess(haversine(res.route.track[0], self.start), 10.0)
            self.assertLessEqual(abs(res.length_km - res.target_km) / res.target_km, tolerance)

    def test_min_reach_ratio_rejects_zigzag_blobs_and_logs(self) -> None:
        cands = [
            LoopCandidate(
                profile=LoopProfile.NATURE,
                target_km=10.0,
                route=Route(track=[self.start, self.start], waypoints=[], length_m=10_000.0),
                length_km=10.0,
                green_share_pct=90.0,
                unpaved_share_pct=80.0,
                max_distance_from_start_km=0.5,  # reach ratio = 0.05 < 0.12
                overlap_pct=0.0,
                score=0.8,
                unique_edges=frozenset({(0, 1)}),
            ),
            LoopCandidate(
                profile=LoopProfile.NATURE,
                target_km=10.0,
                route=Route(track=[self.start, self.start], waypoints=[], length_m=10_000.0),
                length_km=10.0,
                green_share_pct=70.0,
                unpaved_share_pct=60.0,
                max_distance_from_start_km=2.0,  # reach ratio = 0.20 >= 0.12
                overlap_pct=0.0,
                score=0.6,
                unique_edges=frozenset({(1, 2)}),
            ),
        ]
        kept, rejected = LoopPlanner._filter_by_reach_ratio(cands, 0.12)
        self.assertEqual(rejected, 1)
        self.assertEqual(len(kept), 1)
        self.assertEqual(kept[0].max_distance_from_start_km, 2.0)

        planner = LoopPlanner(self.graph)
        with self.assertLogs("garmin_routes.loops", level="INFO") as logs:
            strict_results = planner.build_loops(
                start=self.start,
                targets_km=[2.4],
                profiles=[LoopProfile.NATURE],
                variants=2,
                tolerance=0.07,
                min_reach_ratio=0.90,
            )
        self.assertEqual(strict_results, [])
        self.assertTrue(any("rejected" in msg.lower() for msg in logs.output))

    def test_cache_key_changes_with_start_and_radius(self) -> None:
        c1 = Coordinate(49.5938, 17.2509)
        c2 = Coordinate(48.2082, 16.3738)
        self.assertNotEqual(make_cache_key(c1, 6000), make_cache_key(c2, 6000))
        self.assertNotEqual(make_cache_key(c1, 6000), make_cache_key(c1, 9000))

    def test_geocoder_no_hardcoded_cz_countrycode(self) -> None:
        mock_geolocator = MagicMock()
        mock_loc = MagicMock()
        mock_loc.latitude = 48.2082
        mock_loc.longitude = 16.3738
        mock_loc.address = "Hotel Sacher, Wien, Austria"
        mock_loc.raw = {"address": {"country_code": "at"}}
        mock_geolocator.geocode.return_value = mock_loc

        geocoder = NominatimGeocoder(rate_limit_s=0.0, geolocator=mock_geolocator)
        res = geocoder.geocode_with_details("Hotel Sacher, Vienna")
        self.assertIsNotNone(res)
        assert res is not None
        self.assertEqual(res.country_code, "at")
        _, kwargs = mock_geolocator.geocode.call_args
        self.assertNotIn("country_codes", kwargs)

    def test_overpass_timeout_is_int_and_no_retry_on_read_timeout(self) -> None:
        seen_timeouts: list[object] = []
        seen_urls: list[str] = []

        def fake_graph_from_point(center_point, dist, network_type):  # noqa: ANN001, ANN202
            seen_timeouts.append(ox.settings.requests_timeout)
            seen_urls.append(ox.settings.overpass_url)
            raise requests.exceptions.ReadTimeout("timed out")

        client = OverpassClient(
            endpoints=(
                "https://first.example/api/interpreter",
                "https://second.example/api/interpreter",
            ),
            max_attempts=2,
            backoff_min_s=0.0,
            backoff_max_s=0.0,
        )
        with patch("garmin_routes.osm.ox.graph_from_point", side_effect=fake_graph_from_point):
            with self.assertRaises(OverpassError) as ctx:
                client.fetch_walkable_graph(self.start, 1000)

        self.assertEqual(
            seen_urls,
            ["https://first.example/api", "https://second.example/api"],
        )
        self.assertTrue(all(type(t) is int and t == 90 for t in seen_timeouts))
        self.assertIn("first.example", str(ctx.exception))
        self.assertIn("second.example", str(ctx.exception))

    def test_loops_cli_writes_gpx_csv_and_map_without_opening_browser(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir) / "routes"
            with patch("garmin_routes.loops_cli.LoopMapLoader") as mock_loader_cls:
                mock_loader_cls.return_value.load.return_value = (self.graph, self.green_gdf)
                runner = CliRunner()
                result = runner.invoke(
                    loops_main,
                    [
                        "--start",
                        f"{self.start.lat},{self.start.lon}",
                        "--min-km",
                        "2.4",
                        "--max-km",
                        "2.4",
                        "--steps",
                        "1",
                        "--profiles",
                        "nature,far",
                        "--variants",
                        "1",
                        "--out-dir",
                        str(out_dir),
                    ],
                )
            self.assertEqual(result.exit_code, 0, msg=result.output)
            self.assertIn("index.html", result.output)
            self.assertIn("garmin-loops-show", result.output)

            # --no-open option was removed
            no_open_result = runner.invoke(
                loops_main,
                ["--start", f"{self.start.lat},{self.start.lon}", "--no-open"],
            )
            self.assertNotEqual(no_open_result.exit_code, 0)

            summary_csv = out_dir / "summary.csv"
            self.assertTrue(summary_csv.exists())
            with summary_csv.open(encoding="utf-8") as fh:
                rows = list(csv.DictReader(fh))
            self.assertGreaterEqual(len(rows), 2)
            for row in rows:
                gpx_file = out_dir / row["file"]
                self.assertTrue(gpx_file.exists())
                root = ET.parse(gpx_file).getroot()
                ns = {"g": GPX_NS}
                self.assertIsNotNone(root.find("g:metadata/g:desc", ns))
                self.assertEqual(len(root.findall("g:wpt", ns)), 1)

            index_html = out_dir / "index.html"
            self.assertTrue(index_html.exists())
            html_text = index_html.read_text(encoding="utf-8")
            self.assertIn("Start / Finish", html_text)
            self.assertIn("nature", html_text)
            self.assertIn("far", html_text)
            self.assertIn("Unpaved:", html_text)
            self.assertIn("Overlap:", html_text)

    def test_write_loops_map_base_layers_and_referrer_meta(self) -> None:
        planner = LoopPlanner(self.graph)
        results = planner.build_loops(
            start=self.start,
            targets_km=[2.4],
            profiles=[LoopProfile.NATURE, LoopProfile.MIXED, LoopProfile.FAR],
            variants=1,
            tolerance=0.07,
        )
        with tempfile.TemporaryDirectory() as tmpdir:
            out_html = write_loops_map(Path(tmpdir) / "index.html", self.start, results)
            self.assertTrue(out_html.exists())
            content = out_html.read_text(encoding="utf-8")
            self.assertIn("leaflet", content.lower())
            self.assertIn(
                '<meta name="referrer" content="strict-origin-when-cross-origin">', content
            )
            self.assertIn("OpenStreetMap", content)
            self.assertIn("OpenTopoMap", content)
            # CARTO tiles now need an API key; every layer here works without registration.
            self.assertNotIn("cartocdn", content.lower())
            self.assertIn("Esri World Imagery", content)

    def test_local_map_server_serves_index_and_stops(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            out_dir = Path(tmpdir)
            expected_html = "<!doctype html><html><body>loop map</body></html>"
            (out_dir / "index.html").write_text(expected_html, encoding="utf-8")

            with LocalMapServer(out_dir) as server:
                self.assertTrue(server.url.startswith("http://127.0.0.1:"))
                self.assertTrue(server.url.endswith("/index.html"))
                with urllib.request.urlopen(server.url, timeout=5) as resp:
                    self.assertEqual(resp.status, 200)
                    body = resp.read().decode("utf-8")
                self.assertEqual(body, expected_html)

            self.assertFalse(server.is_alive())

    def test_show_cli_missing_index_exits_nonzero(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            runner = CliRunner()
            res = runner.invoke(show_main, ["--dir", tmpdir])
            self.assertNotEqual(res.exit_code, 0)
            self.assertIn("index.html", res.output)

    def test_extract_reader_and_tile_store_build_once_and_refresh(self) -> None:
        # Crosses a 0.25-degree latitude boundary (49.75) to test cross-tile deduplication
        osm_xml = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="1" lat="49.7490" lon="17.2500"/>
  <node id="2" lat="49.7510" lon="17.2520"/>
  <node id="3" lat="49.7520" lon="17.2520"/>
  <node id="4" lat="49.7490" lon="17.2520"/>
  <node id="5" lat="49.7485" lon="17.2495"/>
  <node id="6" lat="49.7485" lon="17.2525"/>
  <node id="7" lat="49.7525" lon="17.2525"/>
  <node id="8" lat="49.7525" lon="17.2495"/>
  <way id="10">
    <nd ref="1"/>
    <nd ref="2"/>
    <nd ref="3"/>
    <nd ref="4"/>
    <nd ref="1"/>
    <tag k="highway" v="path"/>
    <tag k="surface" v="gravel"/>
  </way>
  <way id="20">
    <nd ref="5"/>
    <nd ref="6"/>
    <nd ref="7"/>
    <nd ref="8"/>
    <nd ref="5"/>
    <tag k="leisure" v="park"/>
  </way>
</osm>
"""
        center = Coordinate(49.7500, 17.2510)
        with tempfile.TemporaryDirectory() as tmpdir:
            root = Path(tmpdir)
            osm_path = root / "tiny.osm"
            cache_dir = root / "cache"
            data_dir = root / "data"
            osm_path.write_text(osm_xml, encoding="utf-8")

            graph, green_gdf = OsmExtractReader().load(osm_path, center, radius_m=1000)
            self.assertGreater(graph.number_of_nodes(), 0)
            self.assertGreater(graph.number_of_edges(), 0)
            self.assertGreater(len(green_gdf), 0)

            loader = LoopMapLoader(cache_dir=cache_dir, data_dir=data_dir)
            tile_store = OsmTileStore(data_dir=data_dir)

            with patch.object(OsmTileStore, "build", wraps=tile_store.build) as mock_build:
                loaded_graph, loaded_green = loader.load(
                    center=center,
                    radius_m=1000,
                    source="extract",
                    osm_file=osm_path,
                )
                self.assertEqual(mock_build.call_count, 1)

                # Second load at nearby start uses existing tiles without rebuilding
                loaded_graph_2, _ = loader.load(
                    center=Coordinate(49.7505, 17.2515),
                    radius_m=1000,
                    source="extract",
                    osm_file=osm_path,
                )
                self.assertEqual(mock_build.call_count, 1)

                # Refresh rebuilds tiles
                loader.load(
                    center=center,
                    radius_m=1000,
                    source="extract",
                    osm_file=osm_path,
                    refresh_data=True,
                )
                self.assertEqual(mock_build.call_count, 2)

                # Changing file mtime/size triggers automatic rebuild
                stat = osm_path.stat()
                os.utime(osm_path, ns=(stat.st_atime_ns, stat.st_mtime_ns + 1_000_000))
                loader.load(
                    center=center,
                    radius_m=1000,
                    source="extract",
                    osm_file=osm_path,
                )
                self.assertEqual(mock_build.call_count, 3)

            self.assertGreater(len(loaded_green), 0)
            self.assertEqual(loaded_graph.number_of_nodes(), loaded_graph_2.number_of_nodes())
            sample_edges = list(loaded_graph.edges(data=True))
            self.assertTrue(any(d.get("green_share", 0.0) > 0.9 for _, _, d in sample_edges))
            self.assertTrue(any(d.get("unpaved") is True for _, _, d in sample_edges))

            tile_dir = tile_store.tile_dir_for(osm_path)
            manifest = json.loads((tile_dir / "manifest.json").read_text(encoding="utf-8"))
            self.assertEqual(manifest["way_count"], 1)
            self.assertEqual(manifest["green_count"], 1)
            self.assertTrue(list(tile_dir.glob("ways_*.parquet")))
            self.assertTrue(list(tile_dir.glob("green_*.parquet")))


if __name__ == "__main__":
    unittest.main()

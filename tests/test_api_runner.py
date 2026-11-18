from __future__ import annotations

import os
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
from fastapi.testclient import TestClient

from garmin_routes.api.app import create_app
from garmin_routes.api.locks import country_build_lock, resolve_country_region
from garmin_routes.api.runner import ProcessJobRunner
from garmin_routes.api.schemas import JobCreateRequest, StartPoint
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import cleanup_old_jobs, read_routes_geojson, read_status
from garmin_routes.api.worker import execute_data_build, execute_job
import json
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from garmin_routes.config import LoopProfile
from garmin_routes.extract import LoopMapLoader, _WAYS_ARROW_SCHEMA
from garmin_routes.loops import LoopPlanner, LoopResult
from garmin_routes.models import Coordinate, Route, Waypoint


def _picklable_test_task(*_args: Any) -> None:
    return None


class _FakeLoader:
    def load(
        self,
        center: Coordinate,
        radius_m: int,
        source: str = "auto",
        country_code: str | None = None,
        progress_cb: Any = None,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        assert country_code == "cz"
        if progress_cb is not None:
            progress_cb("tile_build", 0.5, "Building tile cache (about 20 minutes, once)...")
            progress_cb("graph", 1.0, "Graph ready")
        graph = nx.MultiDiGraph(crs="epsg:4326")
        graph.add_node(1, x=center.lon, y=center.lat)
        return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")


class _FakePlanner:
    def __init__(self, _graph: nx.MultiDiGraph) -> None:
        pass

    def build_loops(
        self,
        start: Coordinate,
        targets_km: list[float],
        profiles: list[LoopProfile],
        variants: int,
        tolerance: float,
        min_reach_ratio: float,
        progress_cb: Any = None,
    ) -> list[LoopResult]:
        if progress_cb is not None:
            progress_cb("routing", 1.0, "Generated 1 loop(s)")
        route = Route(
            track=[start, Coordinate(lat=start.lat + 0.01, lon=start.lon + 0.01), start],
            waypoints=[Waypoint("Start/Finish", start)],
            length_m=10_100.0,
        )
        return [
            LoopResult(
                file_name="nature_10km_1.gpx",
                profile=profiles[0],
                target_km=targets_km[0],
                variant_index=1,
                route=route,
                length_km=10.1,
                green_share_pct=72.0,
                unpaved_share_pct=45.0,
                max_distance_from_start_km=3.2,
                overlap_pct=4.5,
                hotspots_used=2,
            )
        ]


def test_execute_job_with_fake_core_writes_artifacts(tmp_path: Path) -> None:
    job_dir = tmp_path / "jobs" / "job123"
    req = JobCreateRequest(
        start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
        min_km=10.0,
        max_km=12.0,
        steps=2,
        profiles=["nature"],
        variants=1,
    )

    execute_job(
        job_id="job123",
        request=req,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _data_dir: _FakeLoader(),
        planner_factory=lambda g: _FakePlanner(g),
    )

    status = read_status(job_dir)
    assert status.state == "done"
    assert status.progress == 1.0
    geojson = read_routes_geojson(job_dir)
    assert len(geojson.features) == 2
    assert geojson.features[1].properties.id == "job123-nature-1"
    assert (job_dir / "gpx" / "job123-nature-1.gpx").is_file()
    assert (job_dir / "routes.zip").is_file()


def test_execute_data_build_with_fake_core(tmp_path: Path) -> None:
    tiles_dir = tmp_path / "tiles"

    class FakeDownloader:
        def ensure_extract(self, region_path: str, approx_size: str, refresh: bool, progress_cb: Any) -> Path:
            assert region_path == "europe/czech-republic"
            assert refresh is True
            progress_cb("data_download", 1.0, "Downloaded")
            pbf = tmp_path / "cz.osm.pbf"
            pbf.write_bytes(b"pbf")
            return pbf

    class FakeTileStore:
        def tile_dir_for(self, _osm_path: Path, slug: str | None = None) -> Path:
            assert slug == "europe_czech-republic"
            return tiles_dir / slug

        def build(self, _osm_path: Path, tile_dir: Path, region_label: str | None, progress_cb: Any) -> Path:
            tile_dir.mkdir(parents=True, exist_ok=True)
            (tile_dir / "ways_1_1.parquet").write_bytes(b"ok")
            progress_cb("tile_build", 1.0, f"Tile cache ready for {region_label}")
            return tile_dir

    execute_data_build(
        country_slug="europe_czech-republic",
        region_path="europe/czech-republic",
        approx_size="~950 MB",
        data_dir=tmp_path,
        tiles_dir=tiles_dir,
        downloader_factory=lambda _d: FakeDownloader(),
        tile_store_factory=lambda _d: FakeTileStore(),
    )

    client = TestClient(create_app(settings=Settings(data_dir=tmp_path)))
    resp = client.get("/api/data/status")
    assert resp.status_code == 200
    assert resp.json()["countries"][0]["state"] == "ready"


def test_cleanup_old_jobs_removes_expired_directories(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    old_job = jobs_dir / "oldjob"
    new_job = jobs_dir / "newjob"
    old_job.mkdir(parents=True)
    new_job.mkdir(parents=True)
    (old_job / "status.json").write_text("{}", encoding="utf-8")
    (new_job / "status.json").write_text("{}", encoding="utf-8")

    now = time.time()
    eight_days_ago = now - 8 * 86_400
    os.utime(old_job / "status.json", (eight_days_ago, eight_days_ago))

    removed = cleanup_old_jobs(jobs_dir, max_age_days=7, now=now)
    assert removed == ["oldjob"]
    assert not old_job.exists()
    assert new_job.exists()


def test_process_runner_spawn_and_data_build_endpoint(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, geocode_min_interval_s=0.0)
    runner = ProcessJobRunner(
        settings=settings,
        job_task_fn=_picklable_test_task,
        data_task_fn=_picklable_test_task,
    )
    try:
        app = create_app(settings=settings, job_runner=runner, data_builder=runner)
        client = TestClient(app)

        bad_resp = client.post("/api/data/build", json={"country": "../bad"})
        assert bad_resp.status_code == 400

        build_resp = client.post("/api/data/build", json={"country": "cz"})
        assert build_resp.status_code == 202
        body = build_resp.json()
        assert body["country"] == "europe_czech-republic"
        assert body["state"] == "building"

        with country_build_lock(settings.tiles_dir, "europe_czech-republic", blocking=True) as ok:
            assert ok is True
            dup_resp = client.post("/api/data/build", json={"country": "europe_czech-republic"})
            assert dup_resp.status_code == 202
            assert dup_resp.json()["started"] is False
    finally:
        runner.shutdown(wait=True)


def test_data_build_endpoint_triggers_fake_builder_via_thread_pool(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    calls: list[tuple[str, str, str]] = []

    def fake_data_task(country: str, region: str, size: str, _d: str, _t: str) -> None:
        calls.append((country, region, size))

    runner = ProcessJobRunner(
        settings=settings,
        executor_factory=lambda: ThreadPoolExecutor(max_workers=1),
        data_task_fn=fake_data_task,
    )
    try:
        app = create_app(settings=settings, job_runner=runner, data_builder=runner)
        client = TestClient(app)
        resp = client.post("/api/data/build", json={"country": "cz"})
        assert resp.status_code == 202
        assert resp.json()["started"] is True
    finally:
        runner.shutdown(wait=True)

    assert calls == [("europe_czech-republic", "europe/czech-republic", "~950 MB")]


def test_spa_static_files_and_fallback(tmp_path: Path) -> None:
    dist_dir = tmp_path / "dist"
    assets_dir = dist_dir / "assets"
    assets_dir.mkdir(parents=True)
    (dist_dir / "index.html").write_text("<html><body>SPA</body></html>", encoding="utf-8")
    (assets_dir / "app.js").write_text("console.log('ok');", encoding="utf-8")

    settings = Settings(data_dir=tmp_path / "data", web_dist_dir=dist_dir)
    app = create_app(settings=settings)
    client = TestClient(app)

    assert client.get("/").text == "<html><body>SPA</body></html>"
    assert client.get("/results/job123").text == "<html><body>SPA</body></html>"
    assert client.get("/assets/app.js").text == "console.log('ok');"
    assert client.get("/api/health").json() == {"status": "ok"}
    assert client.get("/api/does-not-exist").status_code == 404


def test_loop_planner_reports_progress_callbacks() -> None:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    c0 = Coordinate(49.5938, 17.2509)
    c1 = Coordinate(49.5980, 17.2509)
    c2 = Coordinate(49.5980, 17.2580)
    c3 = Coordinate(49.5938, 17.2580)
    for nid, coord in enumerate((c0, c1, c2, c3), start=1):
        graph.add_node(nid, x=coord.lon, y=coord.lat)
    for u, v in ((1, 2), (2, 3), (3, 4), (4, 1)):
        graph.add_edge(u, v, length=600.0, highway="path", green_share=0.8, unpaved=True)
        graph.add_edge(v, u, length=600.0, highway="path", green_share=0.8, unpaved=True)

    events: list[tuple[str, float, str]] = []
    planner = LoopPlanner(graph)
    planner.build_loops(
        start=c0,
        targets_km=[2.4],
        profiles=[LoopProfile.FAR],
        variants=1,
        tolerance=0.5,
        progress_cb=lambda phase, frac, msg: events.append((phase, frac, msg)),
    )
    assert events
    assert events[-1][0] == "routing"
    assert events[-1][1] == 1.0


def test_resolve_country_region_variants() -> None:
    assert resolve_country_region("CZ") == ("europe_czech-republic", "europe/czech-republic", "~950 MB")
    assert resolve_country_region("europe_czech-republic") == (
        "europe_czech-republic",
        "europe/czech-republic",
        "~950 MB",
    )
    assert resolve_country_region("europe/france") == ("europe_france", "europe/france", "unknown size")


def test_execute_job_asks_for_source_auto_and_uses_cli_dirs(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    api_data_dir = tmp_path / "api_data"
    cli_data_dir = tmp_path / "cli_data"
    cli_cache_dir = tmp_path / "cli_cache"
    job_dir = api_data_dir / "jobs" / "job456"
    req = JobCreateRequest(
        start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
        min_km=10.0,
        max_km=12.0,
        steps=2,
        profiles=["nature"],
        variants=1,
    )

    recorded: dict[str, Any] = {}

    class _FakeAutoLoader:
        def __init__(self, data_dir: Path, cache_dir: Path) -> None:
            recorded["init_data_dir"] = data_dir
            recorded["init_cache_dir"] = cache_dir

        def load(
            self,
            center: Coordinate,
            radius_m: int,
            source: str = "auto",
            country_code: str | None = None,
            progress_cb: Any = None,
        ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
            recorded["source"] = source
            recorded["country_code"] = country_code
            if progress_cb is not None:
                progress_cb("graph", 0.2, "Loading 4 map tile(s)...")
            graph = nx.MultiDiGraph(crs="epsg:4326")
            graph.add_node(1, x=center.lon, y=center.lat)
            return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")

    monkeypatch.setattr("garmin_routes.api.worker.get_data_dir", lambda: cli_data_dir)
    monkeypatch.setattr("garmin_routes.api.worker.get_cache_dir", lambda: cli_cache_dir)
    monkeypatch.setattr("garmin_routes.api.worker.LoopMapLoader", _FakeAutoLoader)

    execute_job(
        job_id="job456",
        request=req,
        job_dir=job_dir,
        data_dir=api_data_dir,
        planner_factory=lambda g: _FakePlanner(g),
    )

    assert recorded["init_data_dir"] == cli_data_dir
    assert recorded["init_cache_dir"] == cli_cache_dir
    assert recorded["source"] == "auto"
    assert recorded["country_code"] == "cz"
    assert read_status(job_dir).state == "done"
    assert (job_dir / "routes.geojson").is_file()
    assert not (cli_data_dir / "jobs").exists()


def test_loop_map_loader_uses_existing_tiles_without_download_or_overpass(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    cache_dir = tmp_path / "cache"
    tile_dir = data_dir / "tiles" / "europe_czech-republic"
    tile_dir.mkdir(parents=True)

    center = Coordinate(49.5938, 17.2509)
    rows = [
        {
            "way_id": 1,
            "node_ids": [1, 2],
            "lons": [17.2500, 17.2520],
            "lats": [49.5930, 49.5945],
            "highway": "path",
            "surface": "gravel",
            "tracktype": None,
            "smoothness": None,
            "sac_scale": None,
            "footway": None,
            "sidewalk": None,
            "name": "Test Path",
        }
    ]
    pq.write_table(pa.Table.from_pylist(rows, schema=_WAYS_ARROW_SCHEMA), tile_dir / "ways_198_69.parquet")
    (tile_dir / "manifest.json").write_text(
        json.dumps({"version": 1, "tile_deg": 0.25, "way_count": 1, "green_count": 0, "tile_count": 1}),
        encoding="utf-8",
    )

    class _ForbidDownloader:
        def ensure_extract(self, *_args: Any, **_kwargs: Any) -> Path:
            raise AssertionError("Downloader should not be called when tiles already exist")

    class _ForbidOverpass:
        def fetch_walkable_graph(self, *_args: Any, **_kwargs: Any) -> nx.MultiDiGraph:
            raise AssertionError("Overpass should not be called when tiles already exist")

        def fetch_green_areas(self, *_args: Any, **_kwargs: Any) -> gpd.GeoDataFrame:
            raise AssertionError("Overpass should not be called when tiles already exist")

    loader = LoopMapLoader(
        overpass_client=_ForbidOverpass(),  # type: ignore[arg-type]
        downloader=_ForbidDownloader(),  # type: ignore[arg-type]
        cache_dir=cache_dir,
        data_dir=data_dir,
    )

    events_with_cc: list[tuple[str, float, str]] = []
    graph, _ = loader.load(
        center=center,
        radius_m=500,
        source="auto",
        country_code="cz",
        progress_cb=lambda phase, frac, msg: events_with_cc.append((phase, frac, msg)),
    )
    assert graph.number_of_edges() > 0
    assert any("map tile(s)" in msg for _, _, msg in events_with_cc)

    # Clear GraphML cache and verify country_code=None also resolves the existing tile cache.
    for cached in cache_dir.glob("*"):
        cached.unlink()
    events_without_cc: list[tuple[str, float, str]] = []
    graph2, _ = loader.load(
        center=center,
        radius_m=500,
        source="auto",
        country_code=None,
        progress_cb=lambda phase, frac, msg: events_without_cc.append((phase, frac, msg)),
    )
    assert graph2.number_of_edges() > 0
    assert any("map tile(s)" in msg for _, _, msg in events_without_cc)


def test_loop_map_loader_reports_overpass_fallback_when_no_local_data(tmp_path: Path) -> None:
    class _FakeOverpass:
        def fetch_walkable_graph(
            self,
            center: Coordinate,
            radius_m: int,
            progress_cb: Any = None,
        ) -> nx.MultiDiGraph:
            if progress_cb is not None:
                progress_cb("graph", 0.5, "Overpass fallback: walkable network downloaded")
            graph = nx.MultiDiGraph(crs="epsg:4326")
            graph.add_node(1, x=center.lon, y=center.lat)
            graph.add_node(2, x=center.lon + 0.001, y=center.lat + 0.001)
            graph.add_edge(1, 2, length=100.0, highway="path")
            return graph

        def fetch_green_areas(
            self,
            _center: Coordinate,
            _radius_m: int,
            progress_cb: Any = None,
        ) -> gpd.GeoDataFrame:
            if progress_cb is not None:
                progress_cb("graph", 0.75, "Overpass fallback: green-area polygons downloaded")
            return gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4326")

    loader = LoopMapLoader(
        overpass_client=_FakeOverpass(),  # type: ignore[arg-type]
        cache_dir=tmp_path / "cache",
        data_dir=tmp_path / "data",
    )
    events: list[tuple[str, float, str]] = []
    graph, _ = loader.load(
        center=Coordinate(49.5938, 17.2509),
        radius_m=500,
        source="auto",
        country_code=None,
        progress_cb=lambda phase, frac, msg: events.append((phase, frac, msg)),
    )
    assert graph.number_of_edges() == 1
    assert any("Overpass fallback" in msg for _, _, msg in events)

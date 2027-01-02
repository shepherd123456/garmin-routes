from __future__ import annotations

import json
import os
import re
import threading
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
from fastapi.testclient import TestClient

from garmin_routes.api.app import create_app
from garmin_routes.api.locks import country_build_lock, resolve_country_region
from garmin_routes.api.runner import ProcessJobRunner
from garmin_routes.api.schemas import JobCreateRequest, JobStatus, StartPoint
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import (
    cleanup_old_jobs,
    read_routes_geojson,
    read_status,
    write_status,
)
from garmin_routes.api.worker import execute_data_build, execute_job
from garmin_routes.config import LoopProfile
from garmin_routes.extract import (
    _ENRICHED_GRAPH_MEMORY_CACHE,
    _TILE_CACHE_VERSION,
    _WAYS_ARROW_SCHEMA,
    LoopMapLoader,
)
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
            progress_cb("tile_build", 0.5, "Stavím mapu (asi 20 minut)…")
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
            progress_cb("routing", 1.0, "Nalezené trasy: 1")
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
    gpx_file = job_dir / "gpx" / "job123-nature-1.gpx"
    assert gpx_file.is_file()
    gpx_text = gpx_file.read_text(encoding="utf-8")

    props = geojson.features[1].properties
    assert props.code is not None and len(props.code) == 4
    assert props.title is not None and props.title.startswith("Olomouc · 10,")
    assert props.title.endswith(f" · {props.code}")
    assert f"<name>{props.title}</name>" in gpx_text
    assert re.fullmatch(r"olomouc_10\.\dkm_[A-Z0-9]{4}\.gpx", props.gpx_filename or "")

    zip_path = job_dir / "routes.zip"
    assert zip_path.is_file()
    with zipfile.ZipFile(zip_path) as zf:
        assert zf.namelist() == [props.gpx_filename]
    assert props.ascent_m is None  # elevation is off in the tests unless a source is given
    assert props.elevation is None
    assert props.story is not None and "stoup" not in props.story


def test_execute_job_adds_the_climb_of_each_loop(tmp_path: Path) -> None:
    import gzip

    import numpy as np

    from garmin_routes.elevation import ElevationSource

    ramp = np.tile(np.arange(121, dtype=np.int16) * 10 + 200, (121, 1))
    tile = gzip.compress(ramp.astype(">i2").tobytes())
    job_dir = tmp_path / "jobs" / "jobclimb"
    req = JobCreateRequest(
        start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
        min_km=10.0,
        max_km=12.0,
        steps=2,
        profiles=["nature"],
        variants=1,
    )
    execute_job(
        job_id="jobclimb",
        request=req,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _data_dir: _FakeLoader(),
        planner_factory=lambda g: _FakePlanner(g),
        elevation_factory=lambda cache: ElevationSource(cache, fetch=lambda _name: tile),
    )
    assert read_status(job_dir).state == "done"
    props = read_routes_geojson(job_dir).features[1].properties
    assert props.ascent_m is not None and props.ascent_m >= 0
    assert props.descent_m is not None
    assert props.elevation is not None and len(props.elevation.heights_m) > 50
    assert max(props.elevation.heights_m) > min(props.elevation.heights_m)
    assert props.surfaces is None  # the fake planner gives no node path
    assert props.story is not None and props.story.count(".") >= 2


def test_execute_job_writes_czech_gpx_titles_for_all_profiles(tmp_path: Path) -> None:
    class _MultiProfilePlanner:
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
            route = Route(
                track=[start, Coordinate(lat=start.lat + 0.01, lon=start.lon + 0.01), start],
                waypoints=[Waypoint("Start/Finish", start)],
                length_m=12_000.0,
            )
            return [
                LoopResult(
                    file_name=f"{p.value}_12km_1.gpx",
                    profile=p,
                    target_km=12.0,
                    variant_index=1,
                    route=route,
                    length_km=12.0,
                    green_share_pct=60.0,
                    unpaved_share_pct=30.0,
                    max_distance_from_start_km=4.0,
                    overlap_pct=5.0,
                    hotspots_used=1,
                )
                for p in profiles
            ]

    job_dir = tmp_path / "jobs" / "jobcz"
    req = JobCreateRequest(
        start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
        min_km=12.0,
        max_km=12.0,
        steps=1,
        profiles=["nature", "mixed", "far"],
        variants=1,
    )
    execute_job(
        job_id="jobcz",
        request=req,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _FakeLoader(),
        planner_factory=lambda g: _MultiProfilePlanner(g),
    )

    geojson = read_routes_geojson(job_dir)
    route_props = [f.properties for f in geojson.features[1:]]
    assert len(route_props) == 3
    codes = set()
    for p in route_props:
        assert p.code is not None and len(p.code) == 4
        assert p.title is not None and p.title.startswith("Olomouc · 12,")
        assert p.title.endswith(f" · {p.code}")
        codes.add(p.code)
        gpx_path = job_dir / "gpx" / f"{p.id}.gpx"
        assert f"<name>{p.title}</name>" in gpx_path.read_text(encoding="utf-8")
    assert len(codes) == 3  # all codes unique within the job

    with zipfile.ZipFile(job_dir / "routes.zip") as zf:
        assert sorted(zf.namelist()) == sorted(p.gpx_filename for p in route_props)


def test_execute_data_build_with_fake_core(tmp_path: Path) -> None:
    tiles_dir = tmp_path / "tiles"

    class FakeDownloader:
        def ensure_extract(
            self, region_path: str, approx_size: str, refresh: bool, progress_cb: Any
        ) -> Path:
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

        def build(
            self, _osm_path: Path, tile_dir: Path, region_label: str | None, progress_cb: Any
        ) -> Path:
            tile_dir.mkdir(parents=True, exist_ok=True)
            (tile_dir / "ways_1_1.parquet").write_bytes(b"ok")
            progress_cb("tile_build", 1.0, f"Mapa {region_label} je hotová")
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
    health = client.get("/api/health").json()
    assert health == {
        "status": "ok",
        "app": "garmin_routes",
        "version": "0.1.0",
        "public": False,
        "llm": False,
        "ai_review": False,
        "carto_key": None,
    }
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
    assert resolve_country_region("CZ") == (
        "europe_czech-republic",
        "europe/czech-republic",
        "~950 MB",
    )
    assert resolve_country_region("europe_czech-republic") == (
        "europe_czech-republic",
        "europe/czech-republic",
        "~950 MB",
    )
    assert resolve_country_region("europe/france") == (
        "europe_france",
        "europe/france",
        "velikost neznámá",
    )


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
                progress_cb("graph", 0.2, "Načítám mapu okolí (počet dílů: 4)…")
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
    pq.write_table(
        pa.Table.from_pylist(rows, schema=_WAYS_ARROW_SCHEMA), tile_dir / "ways_198_69.parquet"
    )
    (tile_dir / "manifest.json").write_text(
        json.dumps(
            {
                "version": _TILE_CACHE_VERSION,
                "tile_deg": 0.25,
                "way_count": 1,
                "green_count": 0,
                "tile_count": 1,
            }
        ),
        encoding="utf-8",
    )

    class _ForbidDownloader:
        def ensure_extract(self, *_args: Any, **_kwargs: Any) -> Path:
            raise AssertionError("Downloader should not be called when tiles already exist")

    class _ForbidOverpass:
        def fetch_map(self, *_args: Any, **_kwargs: Any) -> Any:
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
    assert any("Načítám mapu okolí" in msg for _, _, msg in events_with_cc)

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
    assert any("Načítám mapu okolí" in msg for _, _, msg in events_without_cc)


def test_loop_map_loader_reports_overpass_fallback_when_no_local_data(tmp_path: Path) -> None:
    class _FakeOverpass:
        def fetch_map(
            self,
            center: Coordinate,
            radius_m: int,
            progress_cb: Any = None,
        ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
            if progress_cb is not None:
                progress_cb("graph", 0.5, "Mapa okolí je stažená")
            graph = nx.MultiDiGraph(crs="epsg:4326")
            graph.add_node(1, x=center.lon, y=center.lat)
            graph.add_node(2, x=center.lon + 0.001, y=center.lat + 0.001)
            graph.add_edge(1, 2, length=100.0, highway="path")
            return graph, gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4326")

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
    assert any("Mapa okolí je stažená" in msg for _, _, msg in events)


def test_execute_job_retries_replace_on_permission_error_with_concurrent_reader(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_dir = tmp_path / "jobs" / "job_retry"
    write_status(job_dir, JobStatus(state="queued", phase="queued", progress=0.0, message="Queued"))

    real_replace = os.replace
    replace_calls = {"failures": 0, "total": 0}
    lock = threading.Lock()

    def flaky_replace(src: str | os.PathLike[str], dst: str | os.PathLike[str]) -> None:
        with lock:
            replace_calls["total"] += 1
            if str(dst).endswith("status.json") and replace_calls["failures"] < 2:
                replace_calls["failures"] += 1
                raise PermissionError(13, "Access is denied")
        real_replace(src, dst)

    monkeypatch.setattr("app_kit.jsonfile.os.replace", flaky_replace)

    stop_reader = threading.Event()
    reader_errors: list[Exception] = []

    def reader_loop() -> None:
        status_path = job_dir / "status.json"
        try:
            with status_path.open("r", encoding="utf-8") as held:
                held.read()
                time.sleep(0.05)
            while not stop_reader.is_set():
                read_status(job_dir)
                time.sleep(0.01)
        except Exception as exc:  # noqa: BLE001
            reader_errors.append(exc)

    reader_thread = threading.Thread(target=reader_loop, daemon=True)
    reader_thread.start()
    try:
        req = JobCreateRequest(
            start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
            min_km=10.0,
            max_km=12.0,
            steps=2,
            profiles=["nature"],
            variants=1,
        )
        execute_job(
            job_id="job_retry",
            request=req,
            job_dir=job_dir,
            data_dir=tmp_path,
            loader_factory=lambda _d: _FakeLoader(),
            planner_factory=lambda g: _FakePlanner(g),
        )
    finally:
        stop_reader.set()
        reader_thread.join(timeout=5.0)

    assert reader_errors == []
    assert replace_calls["failures"] == 2
    assert replace_calls["total"] >= 3
    assert read_status(job_dir).state == "done"
    assert (job_dir / "routes.geojson").is_file()
    assert not list(job_dir.glob(".status-*.tmp"))


def test_execute_job_ignores_failing_progress_writes(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_dir = tmp_path / "jobs" / "job_prog_fail"
    progress_attempts = {"count": 0}
    real_write_status = write_status

    def failing_progress_write(
        target_dir: Path,
        job_status: JobStatus,
    ) -> None:
        if job_status.state == "running":
            progress_attempts["count"] += 1
            raise PermissionError(13, "Locked during progress")
        real_write_status(target_dir, job_status)

    monkeypatch.setattr("garmin_routes.api.worker.write_status", failing_progress_write)

    req = JobCreateRequest(
        start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
        min_km=10.0,
        max_km=12.0,
        steps=2,
        profiles=["nature"],
        variants=1,
    )
    execute_job(
        job_id="job_prog_fail",
        request=req,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _FakeLoader(),
        planner_factory=lambda g: _FakePlanner(g),
    )

    assert progress_attempts["count"] >= 1
    assert read_status(job_dir).state == "done"
    assert (job_dir / "routes.geojson").is_file()
    assert (job_dir / "gpx" / "job_prog_fail-nature-1.gpx").is_file()


def test_second_job_different_start_and_max_km_in_same_tiles_skips_enrichment(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    data_dir = tmp_path / "data"
    cache_dir = tmp_path / "cache"
    tile_dir = data_dir / "tiles" / "europe_czech-republic"
    tile_dir.mkdir(parents=True)

    # Synthetic way inside tile (198, 69): lat in [49.50, 49.75), lon in [17.25, 17.50)
    rows = [
        {
            "way_id": 1,
            "node_ids": [1, 2, 3],
            "lons": [17.3000, 17.3050, 17.3100],
            "lats": [49.6000, 49.6050, 49.6000],
            "highway": "path",
            "surface": "gravel",
            "tracktype": None,
            "smoothness": None,
            "sac_scale": None,
            "footway": None,
            "sidewalk": None,
            "name": "Tile Path",
        }
    ]
    pq.write_table(
        pa.Table.from_pylist(rows, schema=_WAYS_ARROW_SCHEMA),
        tile_dir / "ways_198_69.parquet",
    )
    (tile_dir / "manifest.json").write_text(
        json.dumps(
            {
                "version": _TILE_CACHE_VERSION,
                "tile_deg": 0.25,
                "way_count": 1,
                "green_count": 0,
                "tile_count": 1,
            }
        ),
        encoding="utf-8",
    )

    class _ForbidDownloader:
        def ensure_extract(self, *_args: Any, **_kwargs: Any) -> Path:
            raise AssertionError("Downloader should not be called when tiles already exist")

    class _ForbidOverpass:
        def fetch_map(self, *_args: Any, **_kwargs: Any) -> Any:
            raise AssertionError("Overpass should not be called when tiles already exist")

    enrich_calls = {"count": 0}
    import garmin_routes.extract as extract_mod

    real_enrich = extract_mod.enrich_graph_attributes

    def counting_enrich(
        graph: nx.MultiDiGraph,
        green_gdf: gpd.GeoDataFrame | None = None,
        progress_cb: Any = None,
    ) -> None:
        enrich_calls["count"] += 1
        real_enrich(graph, green_gdf, progress_cb=progress_cb)

    monkeypatch.setattr(extract_mod, "enrich_graph_attributes", counting_enrich)

    recorded_messages: dict[str, list[tuple[str, str]]] = {"job1": [], "job2": [], "job3": []}
    real_write_status = write_status

    def make_loader(resolved_data_dir: Path) -> LoopMapLoader:
        return LoopMapLoader(
            overpass_client=_ForbidOverpass(),  # type: ignore[arg-type]
            downloader=_ForbidDownloader(),  # type: ignore[arg-type]
            cache_dir=cache_dir,
            data_dir=resolved_data_dir,
        )

    def run_for(job_id: str, start: StartPoint, max_km: float) -> None:
        job_dir = tmp_path / "jobs" / job_id

        def spy_write_status(
            target_dir: Path,
            job_status: JobStatus,
        ) -> None:
            recorded_messages[job_id].append((job_status.phase, job_status.message))
            real_write_status(target_dir, job_status)

        monkeypatch.setattr("garmin_routes.api.worker.write_status", spy_write_status)
        req = JobCreateRequest(
            start=start,
            min_km=3.0,
            max_km=max_km,
            steps=1,
            profiles=["nature"],
            variants=1,
        )
        execute_job(
            job_id=job_id,
            request=req,
            job_dir=job_dir,
            data_dir=data_dir,
            loader_factory=make_loader,
            planner_factory=lambda g: _FakePlanner(g),
            map_data_dir=data_dir,
            cache_dir=cache_dir,
        )
        assert read_status(job_dir).state == "done"

    run_for(
        "job1",
        StartPoint(lat=49.6000, lon=17.3000, label="Place A", country_code="cz"),
        max_km=4.0,
    )
    assert enrich_calls["count"] == 1
    assert any("Mapa okolí sestavená za" in msg for _, msg in recorded_messages["job1"])
    assert any("Povrch cest a zeleň doplněné" in msg for _, msg in recorded_messages["job1"])

    # Second job: different start & different max_km, same tile (198, 69) -> memory cache hit
    run_for(
        "job2",
        StartPoint(lat=49.6150, lon=17.3200, label="Place B", country_code="cz"),
        max_km=7.0,
    )
    assert enrich_calls["count"] == 1
    assert ("graph", "Mapa okolí byla už připravená") in recorded_messages["job2"]

    # Third job after clearing in-memory LRU cache -> disk cache hit, still no enrichment
    _ENRICHED_GRAPH_MEMORY_CACHE.clear()
    run_for(
        "job3",
        StartPoint(lat=49.6250, lon=17.3300, label="Place C", country_code="cz"),
        max_km=9.0,
    )
    assert enrich_calls["count"] == 1
    assert ("graph", "Mapa okolí byla už připravená") in recorded_messages["job3"]


def test_enriched_graph_memory_cache_keeps_last_two_entries(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    cache_dir = tmp_path / "cache"
    tile_dir = data_dir / "tiles" / "europe_czech-republic"
    tile_dir.mkdir(parents=True)
    (tile_dir / "manifest.json").write_text(
        json.dumps(
            {
                "version": _TILE_CACHE_VERSION,
                "tile_deg": 0.25,
                "way_count": 3,
                "green_count": 0,
                "tile_count": 3,
            }
        ),
        encoding="utf-8",
    )

    for idx, (ty, tx) in enumerate(((198, 69), (199, 69), (200, 69))):
        lat = ty * 0.25 + 0.1
        lon = tx * 0.25 + 0.1
        rows = [
            {
                "way_id": idx + 1,
                "node_ids": [idx * 2 + 1, idx * 2 + 2],
                "lons": [lon, lon + 0.001],
                "lats": [lat, lat + 0.001],
                "highway": "path",
                "surface": "gravel",
                "tracktype": None,
                "smoothness": None,
                "sac_scale": None,
                "footway": None,
                "sidewalk": None,
                "name": f"Path {idx}",
            }
        ]
        pq.write_table(
            pa.Table.from_pylist(rows, schema=_WAYS_ARROW_SCHEMA),
            tile_dir / f"ways_{ty}_{tx}.parquet",
        )

    loader = LoopMapLoader(cache_dir=cache_dir, data_dir=data_dir)
    resolved_cache = str(cache_dir.resolve())
    for ty, tx in ((198, 69), (199, 69), (200, 69)):
        loader.load(
            center=Coordinate(ty * 0.25 + 0.1, tx * 0.25 + 0.1),
            radius_m=500,
            source="auto",
            country_code="cz",
        )

    keys_for_cache = [k for k in _ENRICHED_GRAPH_MEMORY_CACHE if k[0] == resolved_cache]
    assert len(keys_for_cache) == 2
    assert [k[1] for k in keys_for_cache] == [((199, 69),), ((200, 69),)]


def test_old_jobs_with_a_chosen_route_are_kept(tmp_path: Path) -> None:
    from garmin_routes.api.runner import cleanup_expired_jobs
    from garmin_routes.learning.registry import RouteRegistry
    from garmin_routes.learning.store import LearningStore

    settings = Settings(data_dir=tmp_path, geocode_min_interval_s=0.0, job_retention_days=7)
    eight_days_ago = time.time() - 8 * 86_400
    for job in ("chosenjob", "proposedjob"):
        (settings.jobs_dir / job).mkdir(parents=True)
        status = settings.jobs_dir / job / "status.json"
        status.write_text("{}", encoding="utf-8")
        os.utime(status, (eight_days_ago, eight_days_ago))
    registry = RouteRegistry(LearningStore(settings.learning_db_path))
    for job, code in (("chosenjob", "AAAA"), ("proposedjob", "BBBB")):
        registry.add_route(
            route_id=f"{job}-nature-1",
            code=code,
            title=code,
            landmarks=[],
            job_id=job,
            profile="nature",
            length_km=10.0,
        )
    registry.choose("chosenjob-nature-1")

    assert cleanup_expired_jobs(settings) == ["proposedjob"]
    assert (settings.jobs_dir / "chosenjob").is_dir()


def test_an_unreadable_registry_deletes_no_job(tmp_path: Path) -> None:
    from garmin_routes.api.runner import cleanup_expired_jobs

    settings = Settings(data_dir=tmp_path, geocode_min_interval_s=0.0)
    (settings.jobs_dir / "oldjob").mkdir(parents=True)
    old = time.time() - 30 * 86_400
    os.utime(settings.jobs_dir / "oldjob", (old, old))
    settings.learning_db_path.write_bytes(b"not a database")

    assert cleanup_expired_jobs(settings) == []
    assert (settings.jobs_dir / "oldjob").is_dir()


def _olomouc_request() -> JobCreateRequest:
    return JobCreateRequest(
        start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
        min_km=10.0,
        max_km=12.0,
        steps=2,
        profiles=["nature"],
        variants=1,
    )


@pytest.mark.parametrize("register", [True, False])
def test_public_jobs_stay_out_of_the_owners_route_list(tmp_path: Path, register: bool) -> None:
    from garmin_routes.learning.registry import RouteRegistry
    from garmin_routes.learning.store import LearningStore

    execute_job(
        job_id="job123",
        request=_olomouc_request(),
        job_dir=tmp_path / "jobs" / "job123",
        data_dir=tmp_path,
        loader_factory=lambda _data_dir: _FakeLoader(),
        planner_factory=lambda g: _FakePlanner(g),
        register_routes=register,
    )
    assert read_status(tmp_path / "jobs" / "job123").state == "done"
    listed = RouteRegistry(LearningStore(tmp_path / "learning.sqlite")).list_routes(None)
    assert len(listed) == (1 if register else 0)


class _BreakingOnce(ThreadPoolExecutor):
    """A pool whose first submit fails the way a pool with a crashed worker does."""

    made = 0

    def __init__(self) -> None:
        super().__init__(max_workers=1)
        type(self).made += 1
        self.broken = type(self).made == 1

    def submit(self, fn: Any, /, *args: Any, **kwargs: Any) -> Any:
        if self.broken:
            from concurrent.futures.process import BrokenProcessPool

            raise BrokenProcessPool("a worker died")
        return super().submit(fn, *args, **kwargs)


def test_a_broken_worker_pool_is_replaced_and_the_job_says_public(tmp_path: Path) -> None:
    calls: list[tuple[Any, ...]] = []
    _BreakingOnce.made = 0
    settings = Settings(data_dir=tmp_path, public_mode=True, public_password="long-enough")
    runner = ProcessJobRunner(
        settings=settings,
        executor_factory=_BreakingOnce,
        job_task_fn=lambda *args: calls.append(args),
    )
    job_dir = tmp_path / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    runner.submit("job1", _olomouc_request(), job_dir)
    for _ in range(100):
        if calls:
            break
        time.sleep(0.01)
    assert _BreakingOnce.made == 2
    assert calls and calls[0][-1] is True  # the job knows it runs in public mode


def test_a_job_that_cannot_be_scheduled_is_marked_failed(tmp_path: Path) -> None:
    class _AlwaysBroken(ThreadPoolExecutor):
        def submit(self, fn: Any, /, *args: Any, **kwargs: Any) -> Any:
            from concurrent.futures.process import BrokenProcessPool

            raise BrokenProcessPool("a worker died")

    runner = ProcessJobRunner(settings=Settings(data_dir=tmp_path), executor_factory=_AlwaysBroken)
    job_dir = tmp_path / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    with pytest.raises(RuntimeError):
        runner.submit("job1", _olomouc_request(), job_dir)
    assert read_status(job_dir).state == "error"
    assert "Výpočet se přerušil" in (read_status(job_dir).error or "")


def test_jobs_and_data_builds_keep_the_computer_awake(monkeypatch: pytest.MonkeyPatch) -> None:
    from garmin_routes.api import worker

    calls: list[bool] = []
    monkeypatch.setattr(worker, "keep_awake", calls.append)

    def seen(*_a: object, **_k: object) -> None:
        assert calls == [True]  # switched on before the work starts

    monkeypatch.setattr(worker, "execute_job", seen)
    monkeypatch.setattr(worker, "execute_data_build", seen)
    start = StartPoint(lat=49.59, lon=17.25, label="Start")
    request = JobCreateRequest(start=start).model_dump(mode="json")
    worker.run_job_task("j1", request, "job", "data")
    assert calls == [True, False]

    calls.clear()
    worker.run_data_build_task("czech", "europe/czech-republic", "1 MB", "data", "tiles")
    assert calls == [True, False]

    def boom(*_a: object, **_k: object) -> None:
        raise RuntimeError("build failed")

    calls.clear()
    monkeypatch.setattr(worker, "execute_data_build", boom)
    with pytest.raises(RuntimeError):
        worker.run_data_build_task("czech", "x", "1 MB", "data", "tiles")
    assert calls == [True, False]  # switched off even when the work fails


def test_the_worker_process_writes_utf8_to_its_console() -> None:
    """A map build prints a progress spinner; a cp1250 console failed the whole job on it."""
    from app_kit.console import utf8_console

    from garmin_routes.api import runner

    executor = runner._default_process_executor()
    try:
        assert executor._initializer is utf8_console
    finally:
        executor.shutdown(wait=False)


def test_a_job_in_a_country_without_a_map_starts_its_build_beside_the_job(tmp_path: Path) -> None:
    """The runner never waits ~20 minutes for a country build: it runs in its own pool."""
    built: list[str] = []
    ran: list[str] = []
    pools: list[ThreadPoolExecutor] = []

    def factory() -> ThreadPoolExecutor:
        pools.append(ThreadPoolExecutor(max_workers=1))
        return pools[-1]

    settings = Settings(data_dir=tmp_path)
    runner = ProcessJobRunner(
        settings=settings,
        executor_factory=factory,
        job_task_fn=lambda job_id, *rest: ran.append(job_id),
        data_task_fn=lambda slug, *rest: built.append(slug),
    )
    request_cz = JobCreateRequest(
        start=StartPoint(lat=10.0, lon=20.0, label="Start", country_code="cz"), min_km=5, max_km=6
    )
    (settings.jobs_dir / "job0").mkdir(parents=True)
    runner.submit("job0", request_cz, settings.jobs_dir / "job0")
    assert built == [], "off by default: only the real server builds countries by itself"
    runner.auto_build = True
    request = JobCreateRequest(
        start=StartPoint(lat=10.0, lon=20.0, label="Start", country_code="sk"),
        min_km=5,
        max_km=6,
    )
    job_dir = settings.jobs_dir / "job1"
    job_dir.mkdir(parents=True)
    runner.submit("job1", request, job_dir)
    runner.shutdown(wait=True)
    assert ran == ["job0", "job1"] and built == ["europe_slovakia"]
    assert len(pools) == 2, "the build has its own pool, so jobs do not queue behind it"

    # With the map ready nothing is built again.
    (settings.tiles_dir / "europe_slovakia").mkdir(parents=True, exist_ok=True)
    (settings.tiles_dir / "europe_slovakia" / "manifest.json").write_text(
        json.dumps({"version": _TILE_CACHE_VERSION}), encoding="utf-8"
    )
    runner.submit("job2", request, job_dir)
    runner.shutdown(wait=True)
    assert built == ["europe_slovakia"]


@pytest.mark.parametrize("quick_fails", [False, True])
def test_a_country_without_a_map_gets_only_the_surroundings(
    tmp_path: Path, quick_fails: bool
) -> None:
    """No waiting for the country build: the surroundings come from Overpass; when that fails,
    the job still ends well the slow way."""
    sources: list[str] = []

    class _NoTilesLoader:
        def tiles_ready(self, country_code: str | None) -> bool:
            return False

        def load(
            self,
            center: Coordinate,
            radius_m: int,
            source: str = "auto",
            country_code: str | None = None,
            progress_cb: Any = None,
        ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
            sources.append(source)
            if quick_fails and source == "overpass":
                raise RuntimeError("Overpass is down")
            graph = nx.MultiDiGraph(crs="epsg:4326")
            graph.add_node(1, x=center.lon, y=center.lat)
            return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")

    job_dir = tmp_path / "jobs" / "jobq"
    req = JobCreateRequest(
        start=StartPoint(lat=10.0, lon=20.0, label="Start", country_code="sk"),
        min_km=10.0,
        max_km=12.0,
        steps=2,
        profiles=["nature"],
        variants=1,
    )
    execute_job(
        job_id="jobq",
        request=req,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _data_dir: _NoTilesLoader(),
        planner_factory=lambda g: _FakePlanner(g),
    )
    assert read_status(job_dir).state == "done"
    assert sources == (["overpass", "auto"] if quick_fails else ["overpass"])


def test_warm_starts_the_worker_before_the_first_job(tmp_path: Path) -> None:
    from garmin_routes.api.worker import warm_worker

    submitted: list[Any] = []

    class _Recording(ThreadPoolExecutor):
        def submit(self, fn: Any, /, *args: Any, **kwargs: Any) -> Any:
            submitted.append(fn)
            return super().submit(fn, *args, **kwargs)

    runner = ProcessJobRunner(
        settings=Settings(data_dir=tmp_path), executor_factory=lambda: _Recording(max_workers=1)
    )
    runner.warm()
    runner.shutdown(wait=True)
    assert submitted == [warm_worker]


def test_the_elevation_tile_is_asked_for_while_the_map_loads(tmp_path: Path) -> None:
    asked = threading.Event()

    class _Elevation:
        def at(self, lat: float, lon: float) -> float | None:
            asked.set()
            return None

    class _WaitingLoader(_FakeLoader):
        def load(self, *args: Any, **kwargs: Any) -> Any:
            assert asked.wait(5), "the elevation was not asked for before the map was loaded"
            return super().load(*args, **kwargs)

    job_dir = tmp_path / "jobs" / "jobe"
    req = JobCreateRequest(
        start=StartPoint(lat=10.0, lon=20.0, label="Start", country_code="cz"),
        min_km=10.0,
        max_km=12.0,
        steps=2,
        profiles=["nature"],
        variants=1,
    )
    execute_job(
        job_id="jobe",
        request=req,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _data_dir: _WaitingLoader(),
        planner_factory=lambda g: _FakePlanner(g),
        elevation_factory=lambda _cache: _Elevation(),  # type: ignore[arg-type,return-value]
    )
    assert read_status(job_dir).state == "done"

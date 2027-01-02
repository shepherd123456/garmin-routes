"""Offline tests for the run analysis: import, context, matching, events, store, API, CLI."""

from __future__ import annotations

import base64
import json
import shutil
import sqlite3
from datetime import timedelta
from functools import partial
from pathlib import Path
from typing import Any

import networkx as nx
import pytest
from click.testing import CliRunner
from fastapi.testclient import TestClient
from learning_support import (
    RUN_START,
    fit_bytes,
    gpx_bytes,
    lonlat,
    loop_nodes,
    make_grid,
    to_node_ids,
    walk,
)

from garmin_routes.api.app import create_app
from garmin_routes.api.schemas import JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import read_status, write_status
from garmin_routes.api.worker import execute_run_analysis
from garmin_routes.extract import (
    ContextPoint,
    OsmTileStore,
    context_points_from_graph,
)
from garmin_routes.learning import analysis as analysis_module
from garmin_routes.learning.analysis import PlanRef, analyse_trace, load_plan_ref
from garmin_routes.learning.context import ContextIndex
from garmin_routes.learning.importer import MAX_FILE_BYTES, build_trace, load_trace, read_points
from garmin_routes.learning.matcher import match_polyline, plan_edges_from_nodes
from garmin_routes.learning.models import AnalysisError
from garmin_routes.learning.store import EventNotFoundError, LearningStore, RunNotFoundError
from garmin_routes.models import Coordinate
from garmin_routes.tools.cli import main as tools_main

GRAPH = make_grid()
LOOP = loop_nodes()
PLAN = PlanRef("job1-nature-1", [lonlat(i, j) for i, j in LOOP], to_node_ids(LOOP))
SIGNAL = ContextPoint(lat=lonlat(0, 3)[1], lon=lonlat(0, 3)[0], kind="traffic_signals")


def _analyse(
    path: list[tuple[int, int]], plan: PlanRef | None = PLAN, ctx: Any = (), **walk_kw: Any
):
    trace = load_trace(fit_bytes(walk(path, **walk_kw)), "run.fit")
    return analyse_trace(trace, GRAPH, plan, list(ctx))


def _kinds(result: Any) -> list[str]:
    return [e.kind for e in result.events]


# ---------------------------------------------------------------- importer


def test_gpx_and_fit_give_the_same_trace() -> None:
    samples = walk(LOOP, stops={300.0: 30})
    gpx = load_trace(gpx_bytes(samples), "a.gpx")
    fit = load_trace(fit_bytes(samples), "a.fit")
    assert len(gpx) == len(fit) == len(samples)
    assert gpx.distance_m == pytest.approx(fit.distance_m, rel=0.001)
    assert gpx.start_time == RUN_START


def test_format_is_detected_by_content_not_extension() -> None:
    samples = walk(LOOP)
    assert len(load_trace(gpx_bytes(samples), "renamed.fit")) == len(samples)
    assert len(load_trace(fit_bytes(samples), "renamed.gpx")) == len(samples)


def test_bad_files_are_rejected_with_czech_messages() -> None:
    with pytest.raises(AnalysisError, match="Nepoznávám formát"):
        read_points(b"just some text", "x.txt")
    with pytest.raises(AnalysisError, match="málo bodů"):
        read_points(gpx_bytes(walk(LOOP)[:5]), "x.gpx")
    with pytest.raises(AnalysisError, match="20 MB"):
        read_points(b"0" * (MAX_FILE_BYTES + 1), "x.gpx")
    with pytest.raises(AnalysisError, match="GPX"):
        read_points(b"<gpx><trk><broken></gpx>", "x.gpx")


def test_points_without_time_are_unusable() -> None:
    xml = (
        '<gpx version="1.1" creator="t" xmlns="http://www.topografix.com/GPX/1/1"><trk><trkseg>'
        + "".join(f'<trkpt lat="49.59" lon="17.25{k}"></trkpt>' for k in range(20))
        + "</trkseg></trk></gpx>"
    )
    with pytest.raises(AnalysisError, match="málo bodů"):
        read_points(xml.encode(), "x.gpx")


def test_bad_accuracy_is_dropped() -> None:
    samples = walk(LOOP)
    accuracy = [5] * len(samples)
    for k in range(100, 110):
        accuracy[k] = 80
    trace = load_trace(fit_bytes(samples, accuracy=accuracy), "a.fit")
    assert len(trace) == len(samples) - 10
    hdop_trace = load_trace(
        gpx_bytes(samples, hdop=9.0)[:0] or gpx_bytes(samples, hdop=1.0), "a.gpx"
    )
    assert len(hdop_trace) == len(samples)
    with pytest.raises(AnalysisError):
        load_trace(gpx_bytes(samples, hdop=9.0), "a.gpx")  # every point has a bad hdop


def test_teleports_are_removed_and_gaps_are_not_stops() -> None:
    samples = walk(LOOP, noise_m=0.0)
    jump = list(samples)
    t, lon, lat = jump[200]
    jump[200] = (t, lon + 0.01, lat)  # 700 m away for one second
    assert len(load_trace(gpx_bytes(jump), "a.gpx")) == len(samples) - 1

    gapped = samples[:300] + [(t + timedelta(seconds=120), lo, la) for t, lo, la in samples[300:]]
    trace = load_trace(gpx_bytes(gapped), "a.gpx")
    assert trace.gap_before.sum() == 1
    result = analyse_trace(trace, GRAPH, PLAN, [])
    assert result.metrics["stops_count"] == 0  # a recording pause is not a stop


def test_speed_is_robust_to_jitter_at_a_standstill() -> None:
    trace = load_trace(gpx_bytes(walk(LOOP, stops={300.0: 40}, noise_m=1.5)), "a.gpx")
    standing = trace.speed[(trace.t > 110) & (trace.t < 130)]
    moving = trace.speed[(trace.t > 20) & (trace.t < 80)]
    assert standing.max() < 0.8
    assert moving.min() > 2.0


# ---------------------------------------------------------------- context, tiles


def test_context_index_picks_the_most_telling_node() -> None:
    index = ContextIndex(
        [
            ContextPoint(49.6, 17.3, "crossing"),
            ContextPoint(49.60005, 17.3, "traffic_signals"),
            ContextPoint(49.61, 17.3, "stop"),
        ]
    )
    assert index.kind_near(49.6, 17.3) == "traffic_signals"
    assert index.kind_near(49.61, 17.3) == "stop"
    assert index.kind_near(49.62, 17.3) == "other"
    assert ContextIndex([]).kind_near(49.6, 17.3) == "other"


def test_context_points_come_from_overpass_node_attributes() -> None:
    graph = nx.MultiDiGraph()
    graph.add_node(1, x=17.3, y=49.6, highway="traffic_signals")
    graph.add_node(2, x=17.31, y=49.6, railway="level_crossing")
    graph.add_node(3, x=17.32, y=49.6)
    kinds = sorted(p.kind for p in context_points_from_graph(graph))
    assert kinds == ["level_crossing", "traffic_signals"]


def test_tile_build_stores_context_nodes_and_way_ids(tmp_path: Path) -> None:
    osm = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="1" lat="49.6000" lon="17.3000"/>
  <node id="2" lat="49.6000" lon="17.3010"/>
  <node id="3" lat="49.6000" lon="17.3020"><tag k="highway" v="traffic_signals"/></node>
  <node id="4" lat="49.6010" lon="17.3020"><tag k="railway" v="level_crossing"/></node>
  <node id="5" lat="49.6020" lon="17.3020"><tag k="highway" v="crossing"/></node>
  <node id="6" lat="49.6030" lon="17.3020"><tag k="highway" v="street_lamp"/></node>
  <way id="777"><nd ref="1"/><nd ref="2"/><nd ref="3"/><nd ref="4"/><nd ref="5"/>
    <tag k="highway" v="footway"/></way>
</osm>
"""
    osm_path = tmp_path / "tiny.osm"
    osm_path.write_text(osm, encoding="utf-8")
    store = OsmTileStore(data_dir=tmp_path)
    tile_dir = tmp_path / "tiles" / "tiny"
    store.build(osm_path, tile_dir)
    center = Coordinate(lat=49.601, lon=17.301)
    kinds = sorted(p.kind for p in store.load_context_points(tile_dir, center, 1000))
    assert kinds == ["crossing", "level_crossing", "traffic_signals"]  # street_lamp is ignored
    assert store.load_context_points(tile_dir, Coordinate(lat=50.5, lon=17.3), 500) == []
    graph, _ = store.load_tiles_from_dir(tile_dir, center, 1000)
    assert {data["way_id"] for _, _, data in graph.edges(data=True)} == {777}


# ---------------------------------------------------------------- matcher


def test_known_route_is_matched_edge_by_edge() -> None:
    samples = walk(LOOP)
    trace = load_trace(gpx_bytes(samples), "a.gpx")
    point_edges, path = match_polyline(GRAPH, trace.lat, trace.lon)
    planned = plan_edges_from_nodes(GRAPH, to_node_ids(LOOP))
    assert [e for e in path if e in set(planned)][: len(planned)] == planned
    assert len(path) <= len(planned) + 1
    assert sum(e is None for e in point_edges) == 0


def test_matching_goes_on_after_a_stretch_the_map_does_not_have() -> None:
    from learning_support import nid

    # A 500 x 500 m block without any streets: the runner crosses it on a path the map lacks.
    graph = make_grid()
    graph.remove_nodes_from([nid(i, j) for i in range(3, 8) for j in range(3, 8)])
    route = [(0, 5), (1, 5), (2, 5), (8, 5), (8, 6), (8, 7), (8, 8), (9, 8), (10, 8)]
    trace = load_trace(gpx_bytes(walk(route)), "a.gpx")
    point_edges, path = match_polyline(graph, trace.lat, trace.lon)

    after = {(nid(8, 6), nid(8, 7)), (nid(9, 8), nid(10, 8))}
    assert after <= set(path)  # the run after the gap is matched too
    assert (nid(0, 5), nid(1, 5)) in path
    # Points in the middle of the block belong to no street, not to the last one before it.
    middle = len(point_edges) // 2
    assert point_edges[middle] is None
    assert point_edges[-1] is not None


def test_noise_at_a_corner_does_not_create_a_spur() -> None:
    result = _analyse(LOOP, noise_m=4.0, seed=5)
    assert "detour" not in _kinds(result)
    assert result.metrics["extra_km"] < 0.11


def test_trace_far_from_the_map_cannot_be_matched() -> None:
    samples = [(t, lon + 0.5, lat) for t, lon, lat in walk(LOOP)]
    with pytest.raises(AnalysisError):
        analyse_trace(load_trace(gpx_bytes(samples), "a.gpx"), GRAPH, None, [])


def test_plan_from_polyline_equals_plan_from_nodes() -> None:
    result_nodes = _analyse(LOOP)
    result_poly = _analyse(LOOP, plan=PlanRef("r", PLAN.polyline, None))
    assert result_poly.metrics["plan_followed_pct"] == pytest.approx(
        result_nodes.metrics["plan_followed_pct"], abs=5
    )
    assert result_poly.metrics["plan_followed_pct"] > 90


# ---------------------------------------------------------------- events and metrics


def test_faithful_run_has_one_stop_and_no_deviations() -> None:
    result = _analyse(LOOP, ctx=[SIGNAL], stops={300.0: 40})
    assert _kinds(result) == ["stop"]
    stop = result.events[0]
    assert 33 <= stop.magnitude <= 41
    assert stop.context == "traffic_signals"
    assert (stop.u, stop.v) != (None, None)
    assert stop.way_id is not None and stop.way_id > 1_000_000
    m = result.metrics
    assert m["plan_followed_pct"] == pytest.approx(100.0)
    assert m["extra_km"] == pytest.approx(0.0, abs=0.01)
    assert m["deviation_events"] == 0
    assert m["stops_count"] == 1
    assert m["stopped_time_s"] == pytest.approx(stop.magnitude)
    assert m["time_lost_s"] >= stop.magnitude
    assert 2.3 <= m["distance_km"] <= 3.0  # the loop is 2.4 km; GPS noise adds a little
    assert 300 <= m["avg_pace_moving_s_per_km"] <= 380  # about 3 m/s


def test_stop_without_a_context_node_is_other() -> None:
    result = _analyse(LOOP, stops={300.0: 40})
    assert result.events[0].context == "other"


def test_short_pause_is_not_a_stop_and_nearby_stops_merge() -> None:
    assert _kinds(_analyse(LOOP, stops={300.0: 4})) == []
    merged = _analyse(LOOP, stops={300.0: 20, 318.0: 20})  # 18 m apart: one stop at one junction
    assert _kinds(merged) == ["stop"]
    assert merged.events[0].magnitude >= 28
    far = _analyse(LOOP, stops={300.0: 20, 340.0: 20})  # 40 m apart: two separate stops
    assert _kinds(far) == ["stop", "stop"]
    apart = _analyse(LOOP, stops={300.0: 20, 900.0: 20})
    assert _kinds(apart) == ["stop", "stop"]


SKIP = (
    [(0, j) for j in range(4)]
    + [(i, 3) for i in range(1, 7)]
    + [(6, j) for j in range(2, -1, -1)]
    + [(i, 0) for i in range(5, -1, -1)]
)


def test_skipped_segment_and_suspected_blockage() -> None:
    skipped = [e for e in _analyse(SKIP).events if e.kind == "skipped_segment"]
    assert len(skipped) == 1
    assert skipped[0].magnitude == pytest.approx(1200.0)
    assert skipped[0].extra["suspect_blocked"] is False
    result = _analyse(SKIP, stops={300.0: 70})
    skipped = [e for e in result.events if e.kind == "skipped_segment"]
    assert skipped[0].extra["suspect_blocked"] is True
    assert result.metrics["plan_followed_pct"] == pytest.approx(50.0, abs=3)
    assert result.metrics["extra_km"] == pytest.approx(0.6, abs=0.01)
    assert result.metrics["max_deviation_m"] > 250


def test_a_parallel_way_on_the_plan_is_not_a_skipped_segment() -> None:
    """The runner ran the plan, but the matcher put them on a parallel way (a sidewalk)."""
    from dataclasses import replace

    from learning_support import nid

    from garmin_routes.learning.events import detect_events
    from garmin_routes.learning.matcher import match_trace

    trace = load_trace(fit_bytes(walk(LOOP)), "run.fit")
    plan = plan_edges_from_nodes(GRAPH, to_node_ids(LOOP))
    match = match_trace(GRAPH, trace)
    side = {(nid(0, 2), nid(0, 3)), (nid(0, 3), nid(0, 4)), (nid(0, 4), nid(0, 5))}
    elsewhere = replace(match, edge_path=[e for e in match.edge_path if e not in side])
    events, _ = detect_events(trace, elsewhere, plan, GRAPH, ContextIndex([]))
    assert "skipped_segment" not in [e.kind for e in events]


def test_stopping_early_is_not_a_skipped_segment() -> None:
    early = _analyse(LOOP[:15])  # the run ends at the north-east corner
    assert "skipped_segment" not in _kinds(early)


def test_detour_is_a_spur_off_the_plan() -> None:
    path = [(0, 0), (0, 1), (0, 2), (1, 2), (0, 2)] + [(0, j) for j in range(3, 7)] + LOOP[7:]
    detours = [e for e in _analyse(path).events if e.kind == "detour"]
    assert len(detours) == 1
    assert detours[0].magnitude == pytest.approx(200.0)
    result = _analyse(path)
    assert result.metrics["extra_km"] == pytest.approx(0.2, abs=0.01)
    assert result.metrics["deviation_events"] == 1


def test_running_the_plan_backwards_is_reversed() -> None:
    result = _analyse(LOOP[::-1])
    reversed_events = [e for e in result.events if e.kind == "reversed"]
    assert len(reversed_events) == 1
    assert reversed_events[0].magnitude == pytest.approx(2400.0, abs=100)
    assert result.metrics["plan_followed_pct"] == pytest.approx(100.0)


def test_slow_stretch_is_reported_with_time_lost() -> None:
    result = _analyse(LOOP, slow=(900.0, 1100.0, 1.2))
    slow = [e for e in result.events if e.kind == "slow_segment"]
    assert len(slow) == 1
    assert slow[0].magnitude < 60
    assert slow[0].extra["length_m"] >= 80
    assert slow[0].extra["time_lost_s"] > 20
    assert "stop" not in _kinds(result)
    assert result.metrics["time_lost_s"] == pytest.approx(slow[0].extra["time_lost_s"], abs=1)


def test_without_a_plan_only_stops_and_slow_segments_are_found() -> None:
    result = _analyse(SKIP, plan=None, stops={300.0: 40})
    assert set(_kinds(result)) == {"stop"}
    assert result.metrics["plan_followed_pct"] is None
    assert result.metrics["extra_km"] is None
    assert result.plan_geojson is None


def test_result_carries_geojson_and_edge_stats() -> None:
    result = _analyse(LOOP)
    assert result.actual_geojson["geometry"]["type"] == "LineString"
    assert len(result.matched_geojson["geometry"]["coordinates"]) >= 24
    assert result.plan_geojson is not None
    assert result.started_at.startswith("2026-11-01T08:00:00")
    assert sum(s.length_m for s in result.edge_stats) >= 2300
    assert all(s.time_s >= 0 and s.n_points >= 1 for s in result.edge_stats)


# ---------------------------------------------------------------- store


def _saved_run(store: LearningStore) -> str:
    result = _analyse(LOOP, ctx=[SIGNAL], stops={300.0: 40})
    run_id = store.create_run("run.fit", "job1-nature-1")
    store.save_analysis(
        run_id,
        started_at=result.started_at,
        metrics=result.metrics,
        events=result.events,
        edge_stats=result.edge_stats,
        plan_geojson=result.plan_geojson,
        actual_geojson=result.actual_geojson,
        matched_geojson=result.matched_geojson,
    )
    return run_id


def test_store_roundtrip_relabel_and_cascade(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning.sqlite")
    assert store.schema_version == 4
    run_id = _saved_run(store)
    run = store.get_run(run_id)
    assert run["state"] == "done"
    assert run["metrics"]["stops_count"] == 1
    assert run["plan"] is not None and run["matched"] is not None
    event = run["events"][0]
    assert event["kind"] == "stop" and event["confirmed"] is False

    store.update_event(run_id, event["id"], label="traffic_light", permanence="permanent")
    updated = store.get_run(run_id)["events"][0]
    assert (updated["label"], updated["permanence"], updated["confirmed"]) == (
        "traffic_light",
        "permanent",
        True,
    )
    with pytest.raises(ValueError, match="štítek"):
        store.update_event(run_id, event["id"], label="nonsense")
    with pytest.raises(ValueError, match="trvalost"):
        store.update_event(run_id, event["id"], permanence="sometimes")
    with pytest.raises(EventNotFoundError):
        store.update_event(run_id, 99999, label="liked")
    assert [r["id"] for r in store.list_runs()] == [run_id]
    assert store.list_runs()[0]["events_count"] == 1

    store.delete_run(run_id)
    with sqlite3.connect(store.path) as conn:
        assert conn.execute("SELECT COUNT(*) FROM events").fetchone()[0] == 0
        assert conn.execute("SELECT COUNT(*) FROM edge_stats").fetchone()[0] == 0
    with pytest.raises(RunNotFoundError):
        store.get_run(run_id)
    with pytest.raises(RunNotFoundError):
        store.delete_run(run_id)


def test_store_migrations_are_idempotent_and_upgrade_old_files(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    LearningStore(path)
    assert LearningStore(path).schema_version == 4  # reopening changes nothing
    old = tmp_path / "fresh.sqlite"
    with sqlite3.connect(old) as conn:
        conn.execute("PRAGMA user_version = 0")
    assert LearningStore(old).schema_version == 4


def test_a_database_written_before_app_kit_reads_the_same(tmp_path: Path) -> None:
    path = tmp_path / "db.sqlite"
    LearningStore(path)
    stamp = "2026-12-18T07:30:05+00:00"  # as the app's own _now() wrote it
    with sqlite3.connect(path) as conn:
        conn.execute(
            "INSERT INTO runs (id, created_at, filename, state) VALUES ('old', ?, 'a.gpx', 'done')",
            (stamp,),
        )
    conn.close()
    store = LearningStore(path)
    new = store.create_run("b.gpx", None)
    assert [r["id"] for r in store.list_runs()] == [new, "old"], "old and new times sort together"
    assert store.get_run("old")["created_at"] == stamp
    written = store.get_run(new)["created_at"]
    assert len(written) == len(stamp) and written.endswith("+00:00")
    with store._connect() as conn:  # noqa: SLF001
        assert conn.execute("PRAGMA journal_mode").fetchone()[0] == "delete"  # not switched to WAL
        assert conn.execute("PRAGMA foreign_keys").fetchone()[0] == 1
        assert conn.execute("PRAGMA busy_timeout").fetchone()[0] == 30_000
    assert sorted(p.name for p in tmp_path.iterdir()) == ["db.sqlite"]


# ---------------------------------------------------------------- worker, API, CLI


def _make_job(data_dir: Path, route_id: str = "job1-nature-1") -> None:
    job_dir = data_dir / "jobs" / "job1"
    (job_dir / "gpx").mkdir(parents=True)
    (job_dir / "gpx" / f"{route_id}.gpx").write_text("<gpx/>", encoding="utf-8")
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "LineString", "coordinates": [list(p) for p in PLAN.polyline]},
                "properties": {
                    "id": route_id,
                    "profile": "nature",
                    "length_km": 2.4,
                    "green_pct": 50.0,
                    "unpaved_pct": 20.0,
                    "max_dist_km": 0.5,
                    "overlap_pct": 0.0,
                    "hotspots_used": 0,
                },
            }
        ],
    }
    (job_dir / "routes.geojson").write_text(json.dumps(geojson), encoding="utf-8")
    (job_dir / "paths.json").write_text(json.dumps({route_id: PLAN.node_ids}), encoding="utf-8")
    (job_dir / "request.json").write_text(
        json.dumps({"start": {"lat": 49.59, "lon": 17.25, "label": "x", "country_code": "cz"}}),
        encoding="utf-8",
    )


def test_plan_reference_is_loaded_from_the_job_directory(tmp_path: Path) -> None:
    _make_job(tmp_path)
    plan = load_plan_ref(tmp_path / "jobs", "job1-nature-1")
    assert plan.node_ids == PLAN.node_ids
    assert plan.country_code == "cz"
    assert len(plan.polyline) == len(PLAN.polyline)
    with pytest.raises(AnalysisError, match="nepodařilo najít"):
        load_plan_ref(tmp_path / "jobs", "ghost-nature-1")


class InlineAnalysisRunner:
    """Runs the analysis synchronously with the synthetic graph instead of real map data."""

    def __init__(self, data_dir: Path) -> None:
        self.data_dir = data_dir
        self.calls: list[tuple[str, str | None]] = []

    def submit_analysis(
        self, run_id: str, run_dir: Path, filename: str, route_id: str | None
    ) -> None:
        self.calls.append((run_id, route_id))
        execute_run_analysis(
            run_id, run_dir, self.data_dir, filename, route_id, graph=GRAPH, context_points=[SIGNAL]
        )


class NoopJobRunner:
    def submit(self, *_args: Any) -> None:  # pragma: no cover - never called here
        raise AssertionError


def _auth(public: bool) -> dict[str, str]:
    if not public:
        return {}
    token = base64.b64encode(b"runner:secret-pass-1").decode()
    return {"Authorization": f"Basic {token}"}


def _client(tmp_path: Path, *, public: bool = False) -> tuple[TestClient, InlineAnalysisRunner]:
    settings = Settings(
        data_dir=tmp_path,
        public_mode=public,
        public_password="secret-pass-1" if public else None,
        geocode_min_interval_s=0.0,
    )
    runner = InlineAnalysisRunner(tmp_path)
    app = create_app(settings=settings, job_runner=NoopJobRunner(), analysis_runner=runner)
    return TestClient(app, headers=_auth(public)), runner


def _upload(client: TestClient, content: bytes, name: str = "run.fit"):
    return client.post("/api/runs", files={"file": (name, content)})


def _confirm(client: TestClient, run_id: str, route_id: str | None = None):
    return client.post(f"/api/runs/{run_id}/confirm", json={"route_id": route_id})


def test_upload_analyse_review_and_delete(tmp_path: Path) -> None:
    _make_job(tmp_path)
    client, runner = _client(tmp_path)
    content = fit_bytes(walk(LOOP, stops={300.0: 40}))
    resp = _upload(client, content)
    assert resp.status_code == 202
    run_id = resp.json()["run_id"]
    assert (tmp_path / "runs" / run_id / "activity.bin").read_bytes() == content

    # Not analysed yet: waiting for the plan to be confirmed.
    pending = client.get(f"/api/runs/{run_id}").json()
    assert pending["state"] == "pending_confirmation"
    assert runner.calls == []

    # The matching trace follows PLAN's geometry, so the registered route (auto-migrated
    # by sync_from_jobs) should be returned as a high-scoring, suggested candidate.
    candidates = resp.json()["candidates"]
    assert any(c["route_id"] == "job1-nature-1" and c["suggested"] for c in candidates)

    confirmed = _confirm(client, run_id, "job1-nature-1")
    assert confirmed.status_code == 202
    assert runner.calls == [(run_id, "job1-nature-1")]

    # Confirming twice is rejected.
    assert _confirm(client, run_id, "job1-nature-1").status_code == 409

    status = client.get(f"/api/runs/{run_id}/status").json()
    assert status["state"] == "done"
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["state"] == "done" and detail["route_id"] == "job1-nature-1"
    assert detail["metrics"]["stops_count"] == 1
    assert detail["events"][0]["kind"] == "stop"
    assert detail["plan"] is not None and detail["actual"] is not None
    assert [r["id"] for r in client.get("/api/runs").json()] == [run_id]

    # The analysis moved the plan on in the registry; saving the review teaches it.
    statuses = {r["route_id"]: r["status"] for r in client.get("/api/routes").json()}
    assert statuses["job1-nature-1"] == "ran"
    assert client.post(f"/api/runs/{run_id}/learn").status_code == 200
    statuses = {r["route_id"]: r["status"] for r in client.get("/api/routes").json()}
    assert statuses["job1-nature-1"] == "learned"

    event_id = detail["events"][0]["id"]
    patched = client.patch(
        f"/api/runs/{run_id}/events/{event_id}",
        json={"label": "traffic_light", "permanence": "permanent"},
    )
    assert patched.status_code == 200
    assert patched.json()["events"][0]["label"] == "traffic_light"
    assert patched.json()["events"][0]["confirmed"] is True
    assert client.patch(f"/api/runs/{run_id}/events/{event_id}", json={}).status_code == 422
    assert (
        client.patch(f"/api/runs/{run_id}/events/{event_id}", json={"label": "bogus"}).status_code
        == 422
    )
    assert (
        client.patch(f"/api/runs/{run_id}/events/9999", json={"label": "liked"}).status_code == 404
    )

    assert client.delete(f"/api/runs/{run_id}").status_code == 204
    assert client.get(f"/api/runs/{run_id}").status_code == 404
    assert client.delete(f"/api/runs/{run_id}").status_code == 404
    assert not (tmp_path / "runs" / run_id).exists()


def test_upload_without_a_route_still_finds_stops(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    run_id = _upload(client, gpx_bytes(walk(LOOP, stops={300.0: 40})), "run.gpx").json()["run_id"]
    assert _confirm(client, run_id, None).status_code == 202
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["state"] == "done"
    assert [e["kind"] for e in detail["events"]] == ["stop"]
    assert detail["metrics"]["plan_followed_pct"] is None


def test_upload_validation(tmp_path: Path) -> None:
    client, runner = _client(tmp_path)
    assert _upload(client, b"").status_code == 400
    too_big = _upload(client, b"0" * (MAX_FILE_BYTES + 1))
    assert too_big.status_code == 413
    assert "20 MB" in too_big.json()["detail"]

    run_id = _upload(client, gpx_bytes(walk(LOOP))).json()["run_id"]
    missing_route = _confirm(client, run_id, "ghost-nature-1")
    assert missing_route.status_code == 404
    assert runner.calls == []

    assert _confirm(client, "does-not-exist", None).status_code == 404


def test_bad_activity_ends_in_a_czech_error(tmp_path: Path) -> None:
    client, _ = _client(tmp_path)
    resp = _upload(client, b"this is not an activity", "notes.txt")
    assert resp.status_code == 400
    assert "formát" in resp.json()["detail"]


def test_progress_messages_are_czech_and_status_is_written(tmp_path: Path) -> None:
    _make_job(tmp_path)
    run_dir = tmp_path / "runs" / "r1"
    run_dir.mkdir(parents=True)
    (run_dir / "activity.bin").write_bytes(fit_bytes(walk(LOOP)))
    LearningStore(tmp_path / "learning.sqlite").create_run("run.fit", "job1-nature-1", run_id="r1")
    messages: list[str] = []
    real_write = write_status

    def spy(job_dir: Path, status: JobStatus) -> None:
        messages.append(status.message)
        real_write(job_dir, status)

    with pytest.MonkeyPatch.context() as mp:
        mp.setattr("garmin_routes.api.worker.write_status", spy)
        execute_run_analysis(
            "r1", run_dir, tmp_path, "run.fit", "job1-nature-1", graph=GRAPH, context_points=[]
        )
    for expected in (
        "Čtu záznam aktivity…",
        "Přiřazuji záznam k mapě…",
        "Hledám zastávky a odchylky…",
        "Hotovo",
    ):
        assert expected in messages
    assert read_status(run_dir).state == "done"


def test_public_mode_blocks_every_runs_endpoint(tmp_path: Path) -> None:
    client, runner = _client(tmp_path, public=True)
    assert client.get("/api/runs").status_code == 403
    assert "veřejném režimu" in client.get("/api/runs").json()["detail"]
    assert _upload(client, gpx_bytes(walk(LOOP))).status_code == 403
    assert client.get("/api/runs/abc").status_code == 403
    assert client.get("/api/runs/abc/status").status_code == 403
    assert client.patch("/api/runs/abc/events/1", json={"label": "liked"}).status_code == 403
    assert client.delete("/api/runs/abc").status_code == 403
    assert runner.calls == []
    assert client.get("/api/health").status_code == 200  # the rest of the API still works


def test_public_flag_reads_the_environment(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    monkeypatch.setenv("GARMIN_PUBLIC", "1")
    monkeypatch.setenv("GARMIN_PUBLIC_PASSWORD", "secret-pass-1")
    assert Settings(data_dir=tmp_path).public_mode is True
    monkeypatch.delenv("GARMIN_PUBLIC")
    assert Settings(data_dir=tmp_path).public_mode is False


def test_cli_learn_prints_metrics_and_events_and_saves(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _make_job(tmp_path)
    monkeypatch.setattr(
        "garmin_routes.tools.learn.run_analysis",
        partial(analysis_module.run_analysis, graph=GRAPH, context_points=[SIGNAL]),
    )
    activity = tmp_path / "run.gpx"
    activity.write_bytes(gpx_bytes(walk(LOOP, stops={300.0: 40})))
    result = CliRunner().invoke(
        tools_main,
        ["learn", str(activity), "--route", "job1-nature-1", "--data-dir", str(tmp_path)],
    )
    assert result.exit_code == 0, result.output
    assert "Metriky běhu" in result.output
    assert "zastávka" in result.output and "semafor" in result.output
    runs = LearningStore(tmp_path / "learning.sqlite").list_runs()
    assert len(runs) == 1 and runs[0]["state"] == "done"

    unsaved = CliRunner().invoke(
        tools_main, ["learn", str(activity), "--data-dir", str(tmp_path), "--no-save"]
    )
    assert unsaved.exit_code == 0
    assert len(LearningStore(tmp_path / "learning.sqlite").list_runs()) == 1

    bad = tmp_path / "bad.gpx"
    bad.write_bytes(b"nonsense")
    failed = CliRunner().invoke(tools_main, ["learn", str(bad), "--data-dir", str(tmp_path)])
    assert failed.exit_code == 1
    assert "Nepoznávám formát" in failed.output or "GPX" in failed.output


def test_build_trace_rejects_too_few_clean_points() -> None:
    raw = [(float(k), 49.6, 17.3 + k * 0.1) for k in range(12)]  # 7 km per second: all teleports
    with pytest.raises(AnalysisError, match="málo použitelných"):
        build_trace(raw)


# ---------------------------------------------------------------- stored plan nodes


def test_planner_results_carry_a_valid_node_path() -> None:
    from test_width import ALL_PROFILES, _park_graph

    from garmin_routes.loops import LoopPlanner

    graph, start = _park_graph()
    results = LoopPlanner(graph).build_loops(start, [3.0], ALL_PROFILES, variants=1)
    assert results
    for res in results:
        ids = list(res.node_ids)
        assert len(ids) > 10
        assert ids[0] == ids[-1]  # a loop
        assert all(graph.has_edge(a, b) for a, b in zip(ids, ids[1:], strict=False))


def test_worker_writes_paths_json_for_routes_with_nodes(tmp_path: Path) -> None:
    from dataclasses import replace

    from test_width import _job_request, _one_result, _OneNodeLoader, _recording_planner

    def with_nodes(start: Coordinate, profile: Any) -> list[Any]:
        return [replace(r, node_ids=(11, 12, 13, 11)) for r in _one_result(start, profile)]

    from garmin_routes.api.worker import execute_job

    job_dir = tmp_path / "jobs" / "j9"
    execute_job(
        job_id="j9",
        request=_job_request(),
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner([], with_nodes),
    )
    assert json.loads((job_dir / "paths.json").read_text(encoding="utf-8")) == {
        "j9-nature-1": [11, 12, 13, 11]
    }
    plain = tmp_path / "jobs" / "j10"
    execute_job(
        job_id="j10",
        request=_job_request(),
        job_dir=plain,
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner([], _one_result),
    )
    assert not (plain / "paths.json").exists()  # planners without node ids write nothing


def test_sparse_recording_still_has_speed() -> None:
    # Garmin "smart recording" keeps a point every few seconds; running must not look like standing.
    samples = walk(LOOP, noise_m=0.5)
    sparse = [sample for i, sample in enumerate(samples) if i % 5 == 0]
    trace = load_trace(gpx_bytes(sparse), "a.gpx")
    assert min(float(v) for v in trace.speed[2:-2]) > 2.0
    result = analyse_trace(trace, GRAPH, PLAN, [])
    assert result.metrics["stops_count"] == 0


def test_reanalysis_keeps_answers_at_the_same_place(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning.sqlite")
    run_id = _saved_run(store)
    event = store.get_run(run_id)["events"][0]
    store.update_event(run_id, event["id"], label="traffic_light", permanence="permanent")
    store.update_event(run_id, event["id"], note="dlouhý semafor")

    result = _analyse(LOOP, ctx=[SIGNAL], stops={300.0: 40})
    store.save_analysis(
        run_id,
        started_at=result.started_at,
        metrics=result.metrics,
        events=result.events,
        edge_stats=result.edge_stats,
        plan_geojson=result.plan_geojson,
        actual_geojson=result.actual_geojson,
        matched_geojson=result.matched_geojson,
    )
    again = store.get_run(run_id)["events"][0]
    assert again["id"] != event["id"]
    assert (again["label"], again["permanence"], again["confirmed"]) == (
        "traffic_light",
        "permanent",
        True,
    )
    assert again["extra"]["note"] == "dlouhý semafor"

    # The stop is gone after a better analysis: "it was fine" lapses with it, while an answer
    # about the place stays with the old event.
    store.update_event(run_id, again["id"], label="ignore")
    moved = _analyse(LOOP, ctx=[SIGNAL])
    store.save_analysis(
        run_id,
        started_at=moved.started_at,
        metrics=moved.metrics,
        events=moved.events,
        edge_stats=moved.edge_stats,
        plan_geojson=moved.plan_geojson,
        actual_geojson=moved.actual_geojson,
        matched_geojson=moved.matched_geojson,
    )
    assert all(e["label"] is None for e in store.get_run(run_id)["events"])

    store.save_analysis(
        run_id,
        started_at=result.started_at,
        metrics=result.metrics,
        events=result.events,
        edge_stats=result.edge_stats,
        plan_geojson=result.plan_geojson,
        actual_geojson=result.actual_geojson,
        matched_geojson=result.matched_geojson,
    )
    stop = store.get_run(run_id)["events"][0]
    store.update_event(run_id, stop["id"], label="level_crossing", permanence="permanent")
    store.save_analysis(
        run_id,
        started_at=moved.started_at,
        metrics=moved.metrics,
        events=moved.events,
        edge_stats=moved.edge_stats,
        plan_geojson=moved.plan_geojson,
        actual_geojson=moved.actual_geojson,
        matched_geojson=moved.matched_geojson,
    )
    kept = [e for e in store.get_run(run_id)["events"] if e["label"]]
    assert [(e["kind"], e["label"], e["permanence"]) for e in kept] == [
        ("stop", "level_crossing", "permanent")
    ]
    assert kept[0]["extra"]["kept_from_earlier"] is True


def test_reanalyse_endpoint(tmp_path: Path) -> None:
    _make_job(tmp_path)
    client, runner = _client(tmp_path)
    run_id = _upload(client, fit_bytes(walk(LOOP, stops={300.0: 40}))).json()["run_id"]
    # Not confirmed yet: nothing to analyse again.
    assert client.post(f"/api/runs/{run_id}/reanalyse").status_code == 409
    _confirm(client, run_id, "job1-nature-1")
    event_id = client.get(f"/api/runs/{run_id}").json()["events"][0]["id"]
    client.patch(f"/api/runs/{run_id}/events/{event_id}", json={"label": "traffic_light"})

    resp = client.post(f"/api/runs/{run_id}/reanalyse")
    assert resp.status_code == 202
    assert runner.calls[-1] == (run_id, "job1-nature-1")
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["state"] == "done"
    assert detail["events"][0]["label"] == "traffic_light"
    assert client.post("/api/runs/ghost123/reanalyse").status_code == 404


def test_reanalysis_without_the_job_uses_the_saved_plan(tmp_path: Path) -> None:
    _make_job(tmp_path)
    client, _runner = _client(tmp_path)
    run_id = _upload(client, fit_bytes(walk(LOOP, stops={300.0: 40}))).json()["run_id"]
    _confirm(client, run_id, "job1-nature-1")
    shutil.rmtree(tmp_path / "jobs")  # jobs are cleaned up after a few days

    assert client.post(f"/api/runs/{run_id}/reanalyse").status_code == 202
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["state"] == "done" and detail["plan"] is not None
    assert detail["metrics"]["plan_followed_pct"] is not None


def test_failed_reanalysis_keeps_the_earlier_analysis(tmp_path: Path) -> None:
    _make_job(tmp_path)
    client, _runner = _client(tmp_path)
    run_id = _upload(client, fit_bytes(walk(LOOP, stops={300.0: 40}))).json()["run_id"]
    _confirm(client, run_id, "job1-nature-1")
    (tmp_path / "runs" / run_id / "activity.bin").write_bytes(b"not an activity")

    assert client.post(f"/api/runs/{run_id}/reanalyse").status_code == 202
    detail = client.get(f"/api/runs/{run_id}").json()
    assert detail["state"] == "done" and detail["metrics"]["stops_count"] == 1
    status = client.get(f"/api/runs/{run_id}/status").json()
    assert status["state"] == "done" and "předchozí rozbor" in status["message"]
    assert "předchozí rozbor" in detail["error"]


def test_rate_endpoint(tmp_path: Path) -> None:
    _make_job(tmp_path)
    client, _runner = _client(tmp_path)
    run_id = _upload(client, fit_bytes(walk(LOOP))).json()["run_id"]
    _confirm(client, run_id, "job1-nature-1")

    rated = client.put(f"/api/runs/{run_id}/rating", json={"rating": 4})
    assert rated.status_code == 200 and rated.json()["rating"] == 4
    assert client.get("/api/runs").json()[0]["rating"] == 4
    assert client.put(f"/api/runs/{run_id}/rating", json={"rating": 0}).status_code == 422
    assert client.put(f"/api/runs/{run_id}/rating", json={"rating": None}).json()["rating"] is None
    assert client.put("/api/runs/ghost123/rating", json={"rating": 3}).status_code == 404


def test_a_matcher_that_keeps_failing_is_given_up_on(monkeypatch: pytest.MonkeyPatch) -> None:
    import garmin_routes.learning.matcher as matcher_module

    calls = []

    class Broken:
        lattice_best = None
        path_pred_onlynodes: list[int] = []

        def match(self, observations: list[tuple[float, float]]) -> None:
            calls.append(len(observations))
            raise ValueError("Expecting a monotonic probability")

    monkeypatch.setattr(matcher_module, "_new_matcher", lambda _map: Broken())
    pieces = matcher_module._match_in_pieces(None, [(0.0, 0.0)] * 2000)
    assert pieces.spans == []
    assert len(calls) == matcher_module.MATCH_MAX_ERRORS


def test_a_gap_between_matched_pieces_is_not_a_detour() -> None:
    from dataclasses import replace

    from learning_support import nid

    from garmin_routes.learning.events import detect_events
    from garmin_routes.learning.matcher import match_trace

    trace = load_trace(fit_bytes(walk(LOOP)), "run.fit")
    match = match_trace(GRAPH, trace)
    plan = plan_edges_from_nodes(GRAPH, to_node_ids(LOOP))
    a, b, c, d = nid(2, 2), nid(2, 3), nid(3, 3), nid(3, 2)
    spur = [(a, b), (b, c), (d, a)]  # the matcher lost the run between c and d
    gapped = replace(match, edge_path=spur)
    events, _ = detect_events(trace, gapped, plan, GRAPH, ContextIndex([]))
    assert "detour" not in [e.kind for e in events]
    joined = replace(match, edge_path=[(a, b), (b, c), (c, d), (d, a)])
    events, _ = detect_events(trace, joined, plan, GRAPH, ContextIndex([]))
    assert "detour" in [e.kind for e in events]


def test_only_the_time_around_a_missing_stretch_counts_as_running_it() -> None:
    """Passing the stretch at another time of the run does not cover a skip."""
    from dataclasses import replace

    from learning_support import nid

    from garmin_routes.learning.events import detect_events
    from garmin_routes.learning.matcher import match_trace

    trace = load_trace(fit_bytes(walk(LOOP)), "run.fit")
    plan = plan_edges_from_nodes(GRAPH, to_node_ids(LOOP))
    match = match_trace(GRAPH, trace)
    side = {(nid(0, 2), nid(0, 3)), (nid(0, 3), nid(0, 4)), (nid(0, 4), nid(0, 5))}
    path = [e for e in match.edge_path if e not in side]
    # The matcher saw the edges around the stretch only on the far side of the square.
    points: list[tuple[int, int] | None] = [None] * len(trace.t)
    points[450], points[451] = (nid(0, 1), nid(0, 2)), (nid(0, 5), nid(0, 6))
    far = replace(match, edge_path=path, point_edges=points)
    events, _ = detect_events(trace, far, plan, GRAPH, ContextIndex([]))
    assert "skipped_segment" in [e.kind for e in events]
    # Without any matched neighbours the whole run is the window, and it did pass there.
    unknown = replace(match, edge_path=path, point_edges=[None] * len(trace.t))
    events, _ = detect_events(trace, unknown, plan, GRAPH, ContextIndex([]))
    assert "skipped_segment" not in [e.kind for e in events]


def test_a_gzip_bomb_is_refused_without_unpacking_it_all(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import gzip

    from garmin_routes.learning import importer

    monkeypatch.setattr(importer, "MAX_ZIP_UNCOMPRESSED_BYTES", 1000)
    bomb = gzip.compress(b"\0" * 100_000)
    with pytest.raises(AnalysisError, match="příliš velký"):
        read_points(bomb, "run.fit.gz")

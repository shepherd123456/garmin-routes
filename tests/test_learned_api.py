"""Offline tests for /api/learned: list, switch off, switch on again and delete."""

from __future__ import annotations

import base64
from pathlib import Path
from typing import Any

from fastapi.testclient import TestClient
from learning_support import lonlat

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings
from garmin_routes.learning.model import build_learned_model
from garmin_routes.learning.models import EdgeStat, Event
from garmin_routes.learning.store import LearningStore

STOP_LON, STOP_LAT = lonlat(0, 1)


class _NoopRunner:
    def submit(self, *_args: Any) -> None:  # pragma: no cover - never called here
        raise AssertionError

    def submit_analysis(self, *_args: Any) -> None:  # pragma: no cover - never called here
        raise AssertionError


def _auth(public: bool) -> dict[str, str]:
    if not public:
        return {}
    token = base64.b64encode(b"runner:secret-pass-1").decode()
    return {"Authorization": f"Basic {token}"}


def _client(tmp_path: Path, *, public: bool = False) -> TestClient:
    settings = Settings(
        data_dir=tmp_path,
        public_mode=public,
        public_password="secret-pass-1" if public else None,
        geocode_min_interval_s=0.0,
    )
    app = create_app(settings=settings, job_runner=_NoopRunner(), analysis_runner=_NoopRunner())
    return TestClient(app, headers=_auth(public))


def _learned_store(tmp_path: Path) -> LearningStore:
    """A finished run with one confirmed traffic-light stop and one unpleasant stretch."""
    store = LearningStore(tmp_path / "learning.sqlite")
    run_id = store.create_run("run.fit", None, run_id="run1")
    store.save_analysis(
        run_id,
        started_at="2026-11-01T08:00:00+00:00",
        metrics={},
        events=[
            Event(
                kind="stop",
                lat=STOP_LAT,
                lon=STOP_LON,
                t_s=60.0,
                magnitude=30.0,
                u=1,
                v=2,
                way_id=1012,
                context="traffic_signals",
            ),
            Event(
                kind="detour",
                lat=STOP_LAT,
                lon=STOP_LON,
                t_s=90.0,
                magnitude=150.0,
                u=2,
                v=3,
                way_id=1023,
            ),
        ],
        edge_stats=[
            EdgeStat(u=1, v=2, way_id=1012, length_m=100.0, time_s=36.0, median_speed=2.8,
                     n_points=36)
        ],
        plan_geojson=None,
        actual_geojson={},
        matched_geojson={},
    )
    events = store.get_run(run_id)["events"]
    store.update_event(run_id, events[0]["id"], label="traffic_light", permanence="permanent")
    store.update_event(run_id, events[1]["id"], label="unpleasant")
    return store


def test_learned_lists_what_the_runs_taught(tmp_path: Path) -> None:
    _learned_store(tmp_path)
    client = _client(tmp_path)
    items = client.get("/api/learned").json()
    by_kind = {item["kind"]: item for item in items}
    assert set(by_kind) == {"stop", "unpleasant"}

    stop = by_kind["stop"]
    assert stop["id"] == "stop:2"
    assert stop["seconds"] == 30.0
    assert stop["runs"] == 1
    assert stop["strength"] == 1.0  # confirmed by the user and fresh
    assert stop["context"] == "traffic_signals"
    assert stop["disabled"] is False
    assert stop["last_seen"]
    assert (stop["lat"], stop["lon"]) == (STOP_LAT, STOP_LON)

    unpleasant = by_kind["unpleasant"]
    assert unpleasant["id"] == "edge:2-3:unpleasant"
    assert unpleasant["multiplier"] == 3.0
    assert unpleasant["events_count"] == 1


def test_a_switched_off_item_is_kept_but_the_planner_ignores_it(tmp_path: Path) -> None:
    store = _learned_store(tmp_path)
    client = _client(tmp_path)
    assert build_learned_model(store).nodes[2].stop_s > 0.0

    off = client.patch("/api/learned/stop:2", json={"enabled": False})
    assert off.status_code == 200 and off.json()["disabled"] is True
    assert 2 not in build_learned_model(store).nodes  # the planner stops avoiding it
    assert [item["id"] for item in client.get("/api/learned").json() if item["disabled"]] == [
        "stop:2"
    ]

    on = client.patch("/api/learned/stop:2", json={"enabled": True})
    assert on.status_code == 200 and on.json()["disabled"] is False
    assert build_learned_model(store).nodes[2].stop_s > 0.0


def test_deleting_an_item_removes_it_for_good(tmp_path: Path) -> None:
    store = _learned_store(tmp_path)
    client = _client(tmp_path)
    assert client.delete("/api/learned/stop:2").status_code == 204
    assert [item["kind"] for item in client.get("/api/learned").json()] == ["unpleasant"]
    assert build_learned_model(store).nodes == {}
    assert client.delete("/api/learned/stop:2").status_code == 404
    assert client.patch("/api/learned/stop:2", json={"enabled": False}).status_code == 404


def test_learned_is_empty_without_any_runs(tmp_path: Path) -> None:
    assert _client(tmp_path).get("/api/learned").json() == []


def test_public_mode_hides_learned_data(tmp_path: Path) -> None:
    _learned_store(tmp_path)
    client = _client(tmp_path, public=True)
    assert client.get("/api/learned").status_code == 403
    assert client.patch("/api/learned/stop:2", json={"enabled": False}).status_code == 403
    assert client.delete("/api/learned/stop:2").status_code == 403

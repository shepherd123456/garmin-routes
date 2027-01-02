"""The AI debrief of a run: what is sent, how it is kept, the endpoint (all offline)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from gate_support import FakeResponse, answer, fake_gate
from learning_support import lonlat

from garmin_routes.ai.run_review import (
    REVIEW_FILE,
    RunNotReadyError,
    RunReviewer,
    RunReviewError,
    parse_run_review,
    run_facts,
)
from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings
from garmin_routes.learning.models import Event
from garmin_routes.learning.store import LearningStore

GOOD = {
    "summary": "Běh šel podle plánu, nejvíc času stály dva semafory.",
    "went_well": ["držel ses plánu"],
    "next_time": ["odpověz na otázky u semaforů"],
    "plan_fit": "Plán jsi dodržel z 95 %.",
}


def _store(tmp_path: Path) -> LearningStore:
    store = LearningStore(tmp_path / "learning.sqlite")
    store.create_run("a.fit", None, run_id="run1")
    lon, lat = lonlat(0, 1)
    store.save_analysis(
        "run1",
        started_at="2026-11-01T08:00:00",
        metrics={"distance_km": 10.234, "duration_s": 3600, "moving_time_s": 3300,
                 "stopped_time_s": 300, "stops_count": 2, "avg_pace_moving_s_per_km": 322.4,
                 "time_lost_s": 320, "plan_followed_pct": 95.2, "extra_km": 0.3,
                 "deviation_events": 1, "max_deviation_m": 120.0},
        events=[
            Event(kind="stop", lat=lat, lon=lon, t_s=600, magnitude=95, context="traffic_signals"),
            Event(kind="slow_segment", lat=lat, lon=lon, t_s=1800, magnitude=70,
                  extra={"length_m": 400, "time_lost_s": 20}),
        ],
        edge_stats=[],
        plan_geojson=None,
        actual_geojson={},
        matched_geojson={},
    )
    return store


def test_the_facts_carry_numbers_and_kinds_but_nothing_that_locates_the_run(
    tmp_path: Path,
) -> None:
    run = _store(tmp_path).get_run("run1")
    facts = run_facts(run, {"profile": "nature", "length_km": 10.04})
    text = json.dumps(facts, ensure_ascii=False)
    assert facts["distance_km"] == 10.23 and facts["duration_min"] == 60.0
    assert facts["plan_followed_pct"] == 95 and facts["plan"] == {"profile": "nature",
                                                                  "length_km": 10.0}
    assert facts["events"][0] == {"kind": "stop", "minute": 10.0, "wait_s": 95,
                                  "map_context": "traffic_signals"}
    assert facts["events"][1]["time_lost_s"] == 20 and facts["events"][1]["speed_pct"] == 70
    for secret in ("lat", "lon", "way_id", "a.fit", "run1", "49.", "17."):
        assert secret not in text


def test_the_debrief_is_kept_and_asked_again_only_when_the_run_changes(tmp_path: Path) -> None:
    store = _store(tmp_path)
    gate, session = fake_gate(answer(GOOD, "gemini/a"), answer(GOOD, "groq/b"))
    reviewer = RunReviewer(gate)
    run_dir = tmp_path / "runs" / "run1"
    first = reviewer.review(run_dir, store.get_run("run1"))
    assert first["cached"] is False and (run_dir / REVIEW_FILE).is_file()
    assert reviewer.review(run_dir, store.get_run("run1"))["cached"] is True
    assert len(session.bodies) == 1 and session.bodies[0]["client"] == "garmin-routes"

    event_id = store.get_run("run1")["events"][0]["id"]
    store.update_event("run1", event_id, label="traffic_light", confirmed=True)
    second = reviewer.review(run_dir, store.get_run("run1"))
    assert second["model"] == "groq/b"
    assert '"answer": "traffic_light"' in session.bodies[1]["user"]


def test_an_unanalysed_run_and_an_empty_answer_are_refused(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning.sqlite")
    store.create_run("a.fit", None, run_id="run2")
    gate, _ = fake_gate()
    with pytest.raises(RunNotReadyError):
        RunReviewer(gate).review(tmp_path, store.get_run("run2"))
    with pytest.raises(RunReviewError):
        parse_run_review({"summary": " "})


class NoopRunner:
    def submit(self, *args: object) -> None: ...
    def submit_analysis(self, *args: object) -> None: ...


def _client(tmp_path: Path, *posts: Any, **settings: Any) -> TestClient:
    gate, _ = fake_gate(*posts)
    app = create_app(
        settings=Settings(data_dir=tmp_path, **settings),
        job_runner=NoopRunner(),  # type: ignore[arg-type]
        analysis_runner=NoopRunner(),  # type: ignore[arg-type]
        ai_gate=gate,
    )
    return TestClient(app)


def test_the_endpoints_debrief_and_serve_the_stored_answer(tmp_path: Path) -> None:
    _store(tmp_path)
    client = _client(tmp_path, answer(GOOD))
    assert client.get("/api/runs/run1/review").json() is None
    resp = client.post("/api/runs/run1/review", json={})
    assert resp.status_code == 200
    assert resp.json()["summary"].startswith("Běh šel") and resp.json()["run_id"] == "run1"
    assert client.get("/api/runs/run1/review").json()["cached"] is True
    assert client.post("/api/runs/nope/review", json={}).status_code == 404


def test_busy_gate_and_public_mode(tmp_path: Path) -> None:
    _store(tmp_path)
    busy = FakeResponse({"detail": {"kind": "unavailable", "retry_after_s": 12}}, 503)
    resp = _client(tmp_path, busy).post("/api/runs/run1/review", json={})
    assert resp.status_code == 503 and resp.headers["Retry-After"] == "12"
    public = _client(tmp_path, public_mode=True, public_password="long-enough-1")
    resp = public.post("/api/runs/run1/review", json={}, auth=("runner", "long-enough-1"))
    assert resp.status_code == 403

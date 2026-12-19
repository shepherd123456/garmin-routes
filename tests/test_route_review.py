"""The AI review of planned loops: what is sent, how answers are checked and kept (offline)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from gate_support import FakeResponse, answer, batch, fake_gate

from garmin_routes.ai.gate import GateUnavailable
from garmin_routes.ai.review import (
    REVIEW_FILE,
    ReviewError,
    RouteReviewer,
    build_question,
    parse_review,
)
from garmin_routes.api.app import create_app
from garmin_routes.api.schemas import JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import write_status

REQUEST = {
    "start": {"lat": 49.59, "lon": 17.25, "label": "Horní náměstí, Olomouc"},
    "min_km": 8,
    "max_km": 12,
    "profiles": ["nature", "far"],
    "avoid_soft_surfaces": True,
    "min_path_width_m": 1.5,
}


def _props(route_id: str, profile: str = "nature", **extra: Any) -> dict[str, Any]:
    return {
        "id": route_id,
        "profile": profile,
        "length_km": 10.04,
        "green_pct": 61.4,
        "unpaved_pct": 30.2,
        "max_dist_km": 3.1,
        "overlap_pct": 4.0,
        "hotspots_used": 1,
        "landmarks": ["Bystřice"],
        "title": "Kolem Bystřice 10 km",
        "code": "OL-NAT-10A",
        "gpx_filename": "horni-namesti_nature_10km_1.gpx",
        "narrowest_m": None,
        **extra,
    }


ROUTES = [_props("job1-nature-1"), _props("job1-far-1", "far", max_dist_km=5.2)]

GOOD = {
    "routes": [
        {"letter": "A", "score": 7, "verdict": "Zelený okruh.", "pros": ["zeleň"], "cons": []},
        {"letter": "B", "score": 9, "verdict": "Velké kolo.", "pros": ["daleko"], "cons": ["x"]},
    ],
    "best": "B",
    "summary": "Běž B.",
}


def test_the_question_carries_measures_and_wishes_but_nothing_that_locates_the_runner() -> None:
    user, by_letter = build_question(ROUTES, REQUEST)
    assert by_letter == {"A": "job1-nature-1", "B": "job1-far-1"}
    question = json.loads(user)
    assert question["runner"]["avoid_soft_surfaces"] is True
    assert question["runner"]["min_km"] == 8 and question["runner"]["profiles_asked"] == [
        "nature",
        "far",
    ]
    assert question["loops"][0]["length_km"] == 10.0 and "narrowest_m" not in question["loops"][0]
    for secret in ("Olomouc", "Bystřice", "49.59", "17.25", "OL-NAT", ".gpx", "job1"):
        assert secret not in user


def test_answers_are_checked_against_the_loops_asked_about() -> None:
    _, by_letter = build_question(ROUTES, REQUEST)
    data = {
        "routes": [
            {"letter": "a", "score": 14, "verdict": "  hezký   okruh ", "pros": ["p"] * 5},
            {"letter": "A", "score": 1, "verdict": "duplicate"},
            {"letter": "Z", "score": 5, "verdict": "unknown loop"},
            {"letter": "B", "score": "nope"},
        ],
        "best": "Q",
        "summary": "x" * 1000,
    }
    review = parse_review(data, by_letter)
    assert review["best_route_id"] == "job1-nature-1"  # unknown best falls back to the top score
    assert review["routes"] == [
        {
            "route_id": "job1-nature-1",
            "score": 10,
            "verdict": "hezký okruh",
            "pros": ["p", "p", "p"],
            "cons": [],
        },
    ]
    assert len(review["summary"]) <= 400
    with pytest.raises(ReviewError):
        parse_review({"routes": []}, by_letter)


OTHER = {
    "routes": [
        {"letter": "A", "score": 8, "verdict": "Zeleň.", "pros": [], "cons": []},
        {"letter": "B", "score": 6, "verdict": "Daleko.", "pros": [], "cons": []},
    ],
    "best": "A",
    "summary": "Běž A.",
}


def test_two_providers_answer_at_once_and_their_scores_are_averaged(tmp_path: Path) -> None:
    gate, session = fake_gate(batch(answer(GOOD, "gemini/a"), answer(OTHER, "groq/b")))
    review = RouteReviewer(gate).review(tmp_path, ROUTES, REQUEST)
    body = session.bodies[0]
    assert session.calls[0][1].endswith("/api/ai/complete-json/batch")
    assert body["opinions"] == 2 and body["background"] is False
    assert body["client"] == "garmin-routes" and body["allow_paid"] is False
    assert len(body["items"]) == 1 and body["items"][0]["schema"]["required"]
    by_id = {r["route_id"]: r for r in review["routes"]}
    assert by_id["job1-far-1"]["score"] == 7.5 and by_id["job1-far-1"]["scores"] == [9, 6]
    assert by_id["job1-nature-1"]["score"] == 7.5
    # A tie: the first opinion's pick wins; its words are shown.
    assert review["best_route_id"] == "job1-far-1" and review["summary"] == "Běž B."
    assert review["agree"] is False
    assert [o["model"] for o in review["opinions"]] == ["gemini/a", "groq/b"]


def test_the_review_is_kept_and_not_asked_twice(tmp_path: Path) -> None:
    gate, session = fake_gate(
        batch(answer(GOOD, "gemini/a")), batch(answer(GOOD, "groq/b"), answer(GOOD, "cerebras/c"))
    )
    reviewer = RouteReviewer(gate)
    first = reviewer.review(tmp_path, ROUTES, REQUEST)
    assert first["cached"] is False and first["best_route_id"] == "job1-far-1"
    assert [r["route_id"] for r in first["routes"]] == ["job1-far-1", "job1-nature-1"]
    assert first["agree"] is True and (tmp_path / REVIEW_FILE).is_file()

    again = reviewer.review(tmp_path, ROUTES, REQUEST)
    assert again["cached"] is True and len(session.bodies) == 1

    assert first["quality"] == "any" and "quality" not in session.bodies[0]
    assert session.bodies[0]["deadline_s"] == 60

    # Asking again on purpose: only the strongest models, with more time.
    fresh = reviewer.review(tmp_path, ROUTES, REQUEST, fresh=True)
    assert fresh["model"] == "groq/b" and fresh["quality"] == "best"
    assert session.bodies[1]["quality"] == "best" and session.bodies[1]["deadline_s"] == 120


def test_one_opinion_is_enough_and_none_raises_the_gates_reason(tmp_path: Path) -> None:
    busy = {"kind": "unavailable", "reason": "rate_limit", "retry_after_s": 40}
    gate, _ = fake_gate(batch(answer(GOOD), failed=[busy]))
    assert RouteReviewer(gate).review(tmp_path, ROUTES, REQUEST)["opinions"][0]["model"]

    gate, _ = fake_gate(batch(failed=[{"kind": "failed"}, busy]))
    with pytest.raises(GateUnavailable) as caught:
        RouteReviewer(gate).review(tmp_path / "x", ROUTES, REQUEST)
    assert caught.value.retry_after_s == 40


def test_a_dead_gate_is_said_plainly(tmp_path: Path) -> None:
    import requests

    gate, session = fake_gate(requests.ConnectionError("down"))
    with pytest.raises(GateUnavailable) as caught:
        RouteReviewer(gate).review(tmp_path, ROUTES, REQUEST)
    assert "ai-gate serve" in caught.value.message and len(session.bodies) == 1


def test_cons_that_the_checks_do_not_confirm_are_dropped() -> None:
    from garmin_routes.ai.review import keep_supported

    pros, cons = keep_supported(
        ["správná délka", "hodně zeleně"],
        ["opakování ulic", "málo zeleně", "blátivé cesty", "hodně zatáček", "mírně nad limitem"],
        set(),
    )
    assert pros == ["správná délka", "hodně zeleně"] and cons == ["málo zeleně"]
    pros, cons = keep_supported(
        ["ideální délka"], ["krátký úsek dvakrát", "pod minimální délkou"], {"length", "overlap"}
    )
    assert pros == [] and cons == ["krátký úsek dvakrát", "pod minimální délkou"]


def test_parse_review_applies_the_filter_per_loop() -> None:
    _, by_letter = build_question(ROUTES, REQUEST)
    data = {
        "routes": [
            {
                "letter": "A",
                "score": 7,
                "verdict": "v",
                "pros": [],
                "cons": ["opakování ulic", "málo zeleně"],
            }
        ],
        "best": "A",
        "summary": "",
    }
    review = parse_review(data, by_letter, {"job1-nature-1": set()})
    assert review["routes"][0]["cons"] == ["málo zeleně"]


def test_checks_compare_with_the_wishes_exactly() -> None:
    from garmin_routes.ai.review import route_checks

    assert route_checks(_props("a", length_km=7.6), REQUEST)[0] == (
        "length 0.4 km SHORTER than the asked minimum"
    )
    within = route_checks(_props("a", length_km=11.9, unpaved_pct=5), REQUEST)
    assert within == ["length within the asked 8-12 km"]
    flaws = route_checks(
        _props("a", length_km=12.5, overlap_pct=30, sharp_turns_per_km=2.5, narrowest_m=0.8),
        REQUEST,
    )
    assert flaws == [
        "length 0.5 km LONGER than the asked maximum",
        "out-and-back: 30 % runs the same street twice",
        "many sharp turns",
        "a path narrower than the runner asked for",
        "30 % unpaved although the runner wants to avoid soft surfaces",
    ]


# ----------------------------------------------------------------- endpoints


class NoopRunner:
    def submit(self, *args: object) -> None: ...
    def submit_analysis(self, *args: object) -> None: ...


def _job(tmp_path: Path, state: str = "done") -> None:
    job_dir = tmp_path / "jobs" / "job1"
    job_dir.mkdir(parents=True)
    write_status(job_dir, JobStatus(state=state, phase=state, progress=1.0, message=""))  # type: ignore[arg-type]
    (job_dir / "request.json").write_text(json.dumps(REQUEST), encoding="utf-8")
    features = [
        {
            "type": "Feature",
            "geometry": {"type": "LineString", "coordinates": [[17.25, 49.59], [17.26, 49.6]]},
            "properties": props,
        }
        for props in ROUTES
    ]
    features.append(
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [17.25, 49.59]},
            "properties": {"kind": "start", "label": "Start"},
        }
    )
    (job_dir / "routes.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features}), encoding="utf-8"
    )


def _client(tmp_path: Path, *posts: Any, **settings: Any) -> TestClient:
    gate, _ = fake_gate(*posts, gets=settings.pop("gets", None))
    app = create_app(
        settings=Settings(data_dir=tmp_path, **settings),
        job_runner=NoopRunner(),  # type: ignore[arg-type]
        ai_gate=gate,
    )
    return TestClient(app)


def test_review_endpoint_asks_once_and_then_serves_the_stored_review(tmp_path: Path) -> None:
    _job(tmp_path)
    client = _client(tmp_path, batch(answer(GOOD)))
    assert client.get("/api/jobs/job1/review").json() is None
    resp = client.post("/api/jobs/job1/review", json={})
    assert resp.status_code == 200
    body = resp.json()
    assert body["job_id"] == "job1" and body["best_route_id"] == "job1-far-1"
    assert body["routes"][0]["score"] == 9 and body["cached"] is False
    stored = client.get("/api/jobs/job1/review").json()
    assert stored["cached"] is True and stored["summary"] == "Běž B."


def test_busy_gate_gives_503_with_retry_after(tmp_path: Path) -> None:
    _job(tmp_path)
    busy = {"kind": "unavailable", "retry_after_s": 30}
    client = _client(tmp_path, batch(failed=[busy, busy]))
    resp = client.post("/api/jobs/job1/review", json={})
    assert resp.status_code == 503
    assert resp.headers["Retry-After"] == "30" and resp.json()["retry_after_s"] == 30


def test_a_useless_answer_gives_502(tmp_path: Path) -> None:
    _job(tmp_path)
    client = _client(tmp_path, batch(answer({"routes": [], "best": "A", "summary": ""})))
    resp = client.post("/api/jobs/job1/review", json={})
    assert resp.status_code == 502 and "Hodnocení se nepodařilo" in resp.json()["detail"]


def test_unfinished_job_is_refused(tmp_path: Path) -> None:
    _job(tmp_path, state="running")
    assert _client(tmp_path).post("/api/jobs/job1/review", json={}).status_code == 409


def test_without_a_gate_the_review_is_off(tmp_path: Path) -> None:
    _job(tmp_path)
    app = create_app(settings=Settings(data_dir=tmp_path), job_runner=NoopRunner())  # type: ignore[arg-type]
    client = TestClient(app)
    assert client.get("/api/health").json()["ai_review"] is False
    assert client.post("/api/jobs/job1/review", json={}).status_code == 503
    assert client.get("/api/ai/status").json()["configured"] is False


def test_status_reports_models_and_spending(tmp_path: Path) -> None:
    from datetime import UTC, datetime

    today = datetime.now(UTC).date().isoformat()
    gets = {
        "/api/ai/health": FakeResponse({"chain": [{"available": True}, {"available": False}]}),
        "/api/ai/economy": FakeResponse(
            {
                "days": [{"day": today, "clients": [{"client": "garmin-routes", "calls": 4}]}],
                "paid": {"month_left": 79.5},
            }
        ),
    }
    status = _client(tmp_path, gets=gets).get("/api/ai/status").json()
    assert status["configured"] is True and status["reachable"] is True
    assert status["models_available"] == 1 and status["today"]["calls"] == 4
    assert status["paid_month_left_usd"] == 79.5 and status["allow_paid"] is False


def test_unreachable_gate_status(tmp_path: Path) -> None:
    status = _client(tmp_path).get("/api/ai/status").json()
    assert status["configured"] is True and status["reachable"] is False


def test_the_runners_stars_go_to_the_review_as_numbers_only(tmp_path: Path) -> None:
    from garmin_routes.ai.history import rated_runs
    from garmin_routes.learning.store import LearningStore

    store = LearningStore(tmp_path / "learning.sqlite")
    store.create_run("Ranní běh u Bystřice.fit", None, run_id="run1", state="done")
    store.create_run("other.fit", None, run_id="run2", state="done")
    store.set_rating("run1", 5)
    history = rated_runs(store)
    assert [h["stars"] for h in history] == [5]  # the unrated run stays out
    assert set(history[0]) == {
        "stars",
        "profile",
        "planned_km",
        "ran_km",
        "min_per_km",
        "stops",
        "plan_followed_pct",
    }
    assert "Bystřice" not in json.dumps(history, ensure_ascii=False)

    gate, session = fake_gate(batch(answer(GOOD, "gemini/a")), batch(answer(GOOD, "gemini/a")))
    reviewer = RouteReviewer(gate)
    reviewer.review(tmp_path, ROUTES, REQUEST)
    asked = json.loads(session.bodies[0]["items"][0]["user"])
    assert asked["history"] == []
    reviewer.review(tmp_path, ROUTES, REQUEST, history=history)  # new stars: asked again
    asked = json.loads(session.bodies[1]["items"][0]["user"])
    assert asked["history"][0]["stars"] == 5

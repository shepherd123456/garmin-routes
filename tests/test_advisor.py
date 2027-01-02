"""The language model only suggests: parsing, the HTTP client and the endpoint (all offline)."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient
from gate_support import FakeResponse, answer, fake_gate
from learning_support import lonlat

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings
from garmin_routes.learning.advisor import (
    AdvisorError,
    GateAdvisor,
    PlaceFacts,
    Suggestion,
    parse_suggestion,
)
from garmin_routes.learning.models import Event
from garmin_routes.learning.store import LearningStore

# ----------------------------------------------------------------- parsing


def test_a_clean_answer_is_parsed() -> None:
    text = '{"label": "blocked", "permanence": "occasional", "summary": "Stavba, jen dočasně."}'
    assert parse_suggestion(text) == Suggestion("blocked", "occasional", "Stavba, jen dočasně.")


def test_json_in_a_code_fence_or_with_chatter_is_found() -> None:
    body = '{"label": "liked", "permanence": "permanent", "summary": "Hezké."}'
    text = f"Tady je to:\n```json\n{body}\n```"
    assert parse_suggestion(text).label == "liked"


def test_ignore_has_no_permanence_and_a_missing_permanence_defaults_to_permanent() -> None:
    assert parse_suggestion('{"label": "ignore", "permanence": "permanent", "summary": ""}') == (
        Suggestion("ignore", None, "")
    )
    assert parse_suggestion('{"label": "unpleasant", "summary": "x"}').permanence == "permanent"


def test_the_summary_is_cut_to_one_short_line() -> None:
    long = "slovo " * 100
    summary = parse_suggestion(f'{{"label": "liked", "summary": "{long}"}}').summary
    assert len(summary) <= 140 and "\n" not in summary


@pytest.mark.parametrize(
    "text",
    ["", "no json here", "[1, 2]", '{"label": "delete_everything"}', '{"label": "blocked"', "{}"],
)
def test_anything_else_is_refused(text: str) -> None:
    with pytest.raises(AdvisorError):
        parse_suggestion(text)


# ----------------------------------------------------------------- through the AI gate


GOOD = {"label": "level_crossing", "permanence": "occasional", "summary": "Stál vlak."}


def test_the_advisor_asks_the_gate_with_the_note_and_facts_but_no_place() -> None:
    gate, session = fake_gate(answer(GOOD))
    result = GateAdvisor(gate).suggest("Stál tu vlak", PlaceFacts("stop", 240.0, "level_crossing"))
    assert result == Suggestion("level_crossing", "occasional", "Stál vlak.")
    method, url, kwargs = session.calls[0]
    assert url == "http://127.0.0.1:8000/api/ai/complete-json"
    body = kwargs["json"]
    assert body["client"] == "garmin-routes" and body["background"] is False
    assert body["allow_paid"] is False
    assert body["schema"]["properties"]["label"]["enum"]
    assert "Stál tu vlak" in body["user"] and "240" in body["user"]
    assert "lat" not in body["user"] and "lon" not in body["user"]


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse({"detail": {"kind": "unavailable", "retry_after_s": 30}}, 503),
        FakeResponse({"detail": {"kind": "failed"}}, 502),
        answer({"label": "nonsense"}),
        requests.ConnectionError("down"),
        requests.Timeout("slow"),
    ],
)
def test_gate_and_format_problems_become_one_error(response: Any) -> None:
    gate, _ = fake_gate(response)
    with pytest.raises(AdvisorError):
        GateAdvisor(gate).suggest("x", PlaceFacts("stop"))


# ----------------------------------------------------------------- endpoint


class FakeAdvisor:
    def __init__(self, result: Suggestion | Exception) -> None:
        self.result, self.calls = result, []

    def suggest(self, note: str, facts: PlaceFacts) -> Suggestion:
        self.calls.append((note, facts))
        if isinstance(self.result, Exception):
            raise self.result
        return self.result


class NoopRunner:
    def submit(self, *args: object) -> None: ...
    def submit_analysis(self, *args: object) -> None: ...


def _store_with_event(tmp_path: Path) -> int:
    store = LearningStore(tmp_path / "learning.sqlite")
    run_id = store.create_run("a.fit", None, run_id="run1")
    lon, lat = lonlat(0, 1)
    store.save_analysis(
        run_id,
        started_at="2026-11-01T08:00:00",
        metrics={},
        events=[Event(kind="stop", lat=lat, lon=lon, t_s=60, magnitude=240, context="crossing")],
        edge_stats=[],
        plan_geojson=None,
        actual_geojson={},
        matched_geojson={},
    )
    return store.get_run("run1")["events"][0]["id"]


def _client(tmp_path: Path, advisor: Any, **settings: Any) -> TestClient:
    app = create_app(
        settings=Settings(data_dir=tmp_path, **settings),
        job_runner=NoopRunner(),  # type: ignore[arg-type]
        analysis_runner=NoopRunner(),  # type: ignore[arg-type]
        note_advisor=advisor,
    )
    return TestClient(app)


def test_the_endpoint_returns_a_suggestion_and_saves_nothing(tmp_path: Path) -> None:
    event_id = _store_with_event(tmp_path)
    advisor = FakeAdvisor(Suggestion("level_crossing", "occasional", "Stál vlak."))
    client = _client(tmp_path, advisor)
    resp = client.post(f"/api/runs/run1/events/{event_id}/suggest", json={"note": "Stál vlak"})
    assert resp.status_code == 200
    assert resp.json() == {
        "label": "level_crossing",
        "permanence": "occasional",
        "summary": "Stál vlak.",
    }
    note, facts = advisor.calls[0]
    assert note == "Stál vlak" and facts == PlaceFacts("stop", 240.0, "crossing")
    event = LearningStore(tmp_path / "learning.sqlite").get_run("run1")["events"][0]
    assert event["label"] is None and event["confirmed"] is False


def test_without_a_model_the_endpoint_says_so_and_health_reports_it(tmp_path: Path) -> None:
    event_id = _store_with_event(tmp_path)
    client = _client(tmp_path, None)
    assert client.get("/api/health").json()["llm"] is False
    resp = client.post(f"/api/runs/run1/events/{event_id}/suggest", json={"note": "x"})
    assert resp.status_code == 503


def test_health_reports_a_configured_model(tmp_path: Path) -> None:
    client = _client(tmp_path, FakeAdvisor(Suggestion("ignore", None, "")))
    assert client.get("/api/health").json()["llm"] is True


def test_a_failing_model_gives_502_with_a_czech_message(tmp_path: Path) -> None:
    event_id = _store_with_event(tmp_path)
    client = _client(tmp_path, FakeAdvisor(AdvisorError("boom")))
    resp = client.post(f"/api/runs/run1/events/{event_id}/suggest", json={"note": "x"})
    assert resp.status_code == 502
    assert resp.json()["detail"] == "Návrh se nepodařilo získat."


def test_unknown_run_or_event_and_bad_notes_are_refused(tmp_path: Path) -> None:
    event_id = _store_with_event(tmp_path)
    client = _client(tmp_path, FakeAdvisor(Suggestion("ignore", None, "")))
    def post(path: str, note: str) -> int:
        return client.post(f"/api/runs/{path}/suggest", json={"note": note}).status_code

    assert post("run1/events/999", "x") == 404
    assert post(f"nope/events/{event_id}", "x") == 404
    assert post(f"run1/events/{event_id}", "") == 422
    assert post(f"run1/events/{event_id}", "x" * 201) == 422


# ----------------------------------------------------------------- configuration


def test_the_gate_is_on_by_default_on_this_computer_but_never_in_public_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.delenv("GARMIN_ROUTES_AI_GATE_URL")
    settings = Settings(data_dir=tmp_path)
    assert settings.ai_gate_url == "http://127.0.0.1:8000"
    assert settings.ai_allow_paid is False
    on = create_app(settings=settings, job_runner=NoopRunner())  # type: ignore[arg-type]
    health = TestClient(on).get("/api/health").json()
    assert health["llm"] is True and health["ai_review"] is True
    off = create_app(
        settings=Settings(data_dir=tmp_path, public_mode=True, public_password="long-enough-1"),
        job_runner=NoopRunner(),  # type: ignore[arg-type]
    )
    assert off.state.note_advisor is None and off.state.route_reviewer is None


def test_a_remote_gate_without_a_token_is_refused(tmp_path: Path) -> None:
    app = create_app(
        settings=Settings(data_dir=tmp_path, ai_gate_url="http://example.com:8000"),
        job_runner=NoopRunner(),  # type: ignore[arg-type]
    )
    assert app.state.ai_gate is None


def test_a_gate_error_message_reaches_the_runner(tmp_path: Path) -> None:
    event_id = _store_with_event(tmp_path)
    gate, _ = fake_gate(requests.ConnectionError("down"))
    client = _client(tmp_path, GateAdvisor(gate))
    resp = client.post(f"/api/runs/run1/events/{event_id}/suggest", json={"note": "x"})
    assert resp.status_code == 502
    assert "AI brána neběží" in resp.json()["detail"]


def test_notes_can_stay_on_this_computer(tmp_path: Path) -> None:
    gate, session = fake_gate(answer(GOOD, model="local/qwen"))
    GateAdvisor(gate, local_only=True).suggest("Stál vlak", PlaceFacts("stop", 240.0))
    body = session.bodies[0]
    assert body["only_providers"] == ["local"] and body["deadline_s"] == 300
    app = create_app(
        settings=Settings(data_dir=tmp_path, ai_notes_local=True),
        job_runner=NoopRunner(),  # type: ignore[arg-type]
        ai_gate=fake_gate()[0],
    )
    assert app.state.note_advisor.local_only is True


def test_a_gate_without_a_local_model_says_so() -> None:
    unknown = FakeResponse({"detail": {"kind": "bad_request", "reason": "unknown_provider"}}, 422)
    gate, _ = fake_gate(unknown)
    with pytest.raises(AdvisorError) as caught:
        GateAdvisor(gate, local_only=True).suggest("x", PlaceFacts("stop"))
    assert "nezná" in str(caught.value)

"""The language model only suggests: parsing, the HTTP client and the endpoint (all offline)."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import pytest
import requests
from fastapi.testclient import TestClient
from learning_support import lonlat

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings
from garmin_routes.learning.advisor import (
    AdvisorError,
    ChatAdvisor,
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


# ----------------------------------------------------------------- HTTP client


class FakeResponse:
    def __init__(self, content: str | None, status: int = 200) -> None:
        self._content, self.status = content, status

    def raise_for_status(self) -> None:
        if self.status >= 400:
            raise requests.HTTPError(f"{self.status} for https://x/?key=SECRET")

    def json(self) -> Any:
        return {"choices": [{"message": {"content": self._content}}]}


class FakeSession:
    def __init__(self, response: FakeResponse | Exception) -> None:
        self.response, self.calls = response, []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append((url, kwargs))
        if isinstance(self.response, Exception):
            raise self.response
        return self.response


GOOD = '{"label": "level_crossing", "permanence": "occasional", "summary": "Stál vlak."}'


def test_the_client_sends_the_note_and_the_facts_but_no_place_or_file_name() -> None:
    session = FakeSession(FakeResponse(GOOD))
    advisor = ChatAdvisor("KEY", "https://example.test/v1/", "m1", session=session)
    result = advisor.suggest("Stál tu vlak", PlaceFacts("stop", 240.0, "level_crossing"))
    assert result.label == "level_crossing" and result.permanence == "occasional"
    url, kwargs = session.calls[0]
    assert url == "https://example.test/v1/chat/completions"
    assert kwargs["headers"]["Authorization"] == "Bearer KEY"
    assert kwargs["json"]["model"] == "m1"
    sent = kwargs["json"]["messages"][1]["content"]
    assert "Stál tu vlak" in sent and "240" in sent and "level_crossing" in sent
    assert "lat" not in sent and "lon" not in sent


@pytest.mark.parametrize(
    "response",
    [
        FakeResponse(GOOD, status=429),
        FakeResponse("not json"),
        requests.ConnectionError("down"),
        requests.Timeout("slow"),
    ],
)
def test_network_and_format_problems_become_one_error(response: Any) -> None:
    advisor = ChatAdvisor("KEY", session=FakeSession(response))
    with pytest.raises(AdvisorError):
        advisor.suggest("x", PlaceFacts("stop"))


def test_the_key_and_url_never_reach_the_log(caplog: pytest.LogCaptureFixture) -> None:
    advisor = ChatAdvisor("SECRET", session=FakeSession(FakeResponse(GOOD, status=500)))
    with caplog.at_level(logging.DEBUG), pytest.raises(AdvisorError):
        advisor.suggest("x", PlaceFacts("stop"))
    assert "SECRET" not in caplog.text and "https://x" not in caplog.text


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


def test_the_key_comes_from_gemini_api_key_and_the_defaults_are_gemini(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    settings = Settings(data_dir=tmp_path)
    assert settings.llm_api_key == "abc"
    assert settings.llm_model == "gemini-3.8-flash"
    assert settings.llm_base_url.startswith("https://generativelanguage.googleapis.com/")
    monkeypatch.setenv("GARMIN_LLM_MODEL", "other")
    assert Settings(data_dir=tmp_path).llm_model == "other"


def test_a_key_in_the_environment_turns_the_model_on_but_never_in_public_mode(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GEMINI_API_KEY", "abc")
    on = create_app(settings=Settings(data_dir=tmp_path), job_runner=NoopRunner())  # type: ignore[arg-type]
    assert TestClient(on).get("/api/health").json()["llm"] is True
    off = create_app(
        settings=Settings(data_dir=tmp_path, public=True, public_password="long-enough-1"),
        job_runner=NoopRunner(),  # type: ignore[arg-type]
    )
    assert off.state.note_advisor is None

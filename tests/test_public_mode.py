"""Public mode: Basic auth, limits, disabled personal endpoints, no leaks, headers (offline)."""

from __future__ import annotations

import base64
import json
import logging
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import ValidationError

from garmin_routes.api import public
from garmin_routes.api.app import create_app
from garmin_routes.api.routers.geocode import GeocodeService, geocode_user_agent
from garmin_routes.api.schemas import JobCreateRequest, JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import write_status
from garmin_routes.config import USER_AGENT
from garmin_routes.geocoding import GeocodingResult
from garmin_routes.models import Coordinate

PASSWORD = "correct-horse-1"
SLUG = "europe_czech-republic"


def _basic(user: str, password: str) -> dict[str, str]:
    return {"Authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


AUTH = _basic("runner", PASSWORD)


class RecordingRunner:
    def __init__(self) -> None:
        self.calls: list[tuple[str, JobCreateRequest]] = []

    def submit(self, job_id: str, request: JobCreateRequest, job_dir: Path) -> None:
        self.calls.append((job_id, request))

    def submit_analysis(self, *args: object) -> None:  # pragma: no cover - must stay unused
        raise AssertionError("analysis must not run in public mode")

    def submit_data_build(self, *args: object) -> bool:  # pragma: no cover
        raise AssertionError("data build must not run in public mode")

    def is_building(self, country: str) -> bool:
        return False


class FakeGeocoder:
    def __init__(self) -> None:
        self.queries: list[str] = []

    def search(self, query: str, limit: int = 5) -> list[GeocodingResult]:
        self.queries.append(query)
        return [GeocodingResult(Coordinate(49.59, 17.25), "Olomouc", "cz")]


class BrokenGeocoder:
    def search(self, query: str, limit: int = 5) -> list[GeocodingResult]:
        raise RuntimeError("boom at /home/secret/garmin/app.py line 12")


def _settings(tmp_path: Path, **extra: object) -> Settings:
    values: dict[str, object] = {
        "data_dir": tmp_path,
        "public_mode": True,
        "public_password": PASSWORD,
        "geocode_min_interval_s": 0.0,
    }
    values.update(extra)
    return Settings(**values)  # type: ignore[arg-type]


def _tiles(tmp_path: Path) -> None:
    (tmp_path / "tiles" / SLUG).mkdir(parents=True)
    (tmp_path / "tiles" / SLUG / "manifest.json").write_text("{}", encoding="utf-8")


def _job(**extra: object) -> dict[str, object]:
    body: dict[str, object] = {
        "start": {"lat": 49.59, "lon": 17.25, "label": "Olomouc", "country_code": "cz"},
        "min_km": 8,
        "max_km": 12,
        "steps": 2,
        "variants": 1,
    }
    body.update(extra)
    return body


def _make(tmp_path: Path, geocoder: object | None = None, **extra: object):
    runner = RecordingRunner()
    app = create_app(
        settings=_settings(tmp_path, **extra),
        job_runner=runner,
        analysis_runner=runner,
        data_builder=runner,
        geocoder=geocoder,  # type: ignore[arg-type]
    )
    return TestClient(app, raise_server_exceptions=False), runner


def _queue(tmp_path: Path, state: str, name: str) -> None:
    job_dir = tmp_path / "jobs" / name
    job_dir.mkdir(parents=True)
    write_status(job_dir, JobStatus(state=state, phase=state, progress=0.0, message=state))


# ----------------------------------------------------------------- settings


def test_public_mode_needs_a_long_enough_password(tmp_path: Path) -> None:
    with pytest.raises(ValidationError, match="GARMIN_PUBLIC_PASSWORD"):
        Settings(data_dir=tmp_path, public_mode=True)
    with pytest.raises(ValidationError, match="aspoň 8"):
        Settings(data_dir=tmp_path, public_mode=True, public_password="short")
    ok = Settings(data_dir=tmp_path, public_mode=True, public_password="long-enough")
    assert ok.public_user == "runner"


def test_private_mode_needs_no_password(tmp_path: Path) -> None:
    client, _ = _make(tmp_path, public_mode=False, public_password=None)
    assert client.get("/api/routes").status_code == 200


def test_settings_read_user_password_and_contact_from_environment(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("GARMIN_PUBLIC", "1")
    monkeypatch.setenv("GARMIN_PUBLIC_USER", "pepa")
    monkeypatch.setenv("GARMIN_PUBLIC_PASSWORD", "from-the-env-1")
    monkeypatch.setenv("GARMIN_CONTACT", "me@example.com")
    settings = Settings(data_dir=tmp_path)
    assert (settings.public_user, settings.public_password) == ("pepa", "from-the-env-1")
    assert settings.contact == "me@example.com"


@pytest.mark.parametrize("name", ["GARMIN_PUBLIC", "GARMIN_ROUTES_PUBLIC"])
def test_the_public_switch_keeps_its_variable_and_the_library_method(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path, name: str
) -> None:
    assert Settings(data_dir=tmp_path).public_mode is False
    monkeypatch.setenv(name, "1")
    with pytest.raises(ValidationError, match="GARMIN_PUBLIC_PASSWORD"):
        Settings(data_dir=tmp_path)
    monkeypatch.setenv("GARMIN_PUBLIC_PASSWORD", PASSWORD)
    settings = Settings(data_dir=tmp_path)
    assert settings.public_mode is True
    # AppSettings.public() is the settings without secrets; a field of that name used to hide it.
    shown = settings.public()
    assert shown["public_mode"] is True
    assert PASSWORD not in str(shown)
    assert "public" not in Settings.model_fields


# ----------------------------------------------------------------- authentication


def test_requests_without_credentials_get_401_and_a_challenge(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    resp = client.get("/api/routes")
    assert resp.status_code == 401
    assert resp.headers["www-authenticate"].startswith('Basic realm="garmin-routes"')
    assert "detail" in resp.json()


def test_valid_credentials_pass(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    assert client.get("/api/data/status", headers=AUTH).status_code == 200


@pytest.mark.parametrize(
    "headers",
    [
        _basic("runner", "wrong-password"),
        _basic("other", PASSWORD),
        {"Authorization": "Basic !!!not-base64"},
        {"Authorization": "Bearer abc"},
        {"Authorization": "Basic " + base64.b64encode(b"no-colon").decode()},
    ],
)
def test_wrong_or_malformed_credentials_are_refused(
    tmp_path: Path, headers: dict[str, str]
) -> None:
    client, _ = _make(tmp_path)
    assert client.get("/api/routes", headers=headers).status_code == 401


def test_health_stays_open_and_reports_public(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "app": "garmin_routes",
        "version": None,
        "public": True,
        "llm": False,
        "ai_review": False,
        "carto_key": None,
    }


def test_public_mode_never_hands_out_the_carto_key(tmp_path: Path) -> None:
    client, _ = _make(tmp_path, carto_key="owner-key")
    assert client.get("/api/health").json()["carto_key"] is None


def test_every_kind_of_endpoint_is_protected(tmp_path: Path) -> None:
    (tmp_path / "web").mkdir()
    (tmp_path / "web" / "index.html").write_text("<html>app</html>", encoding="utf-8")
    client, _ = _make(tmp_path, web_dist_dir=tmp_path / "web")
    for method, path in [
        ("GET", "/"),
        ("GET", "/index.html"),
        ("GET", "/api/jobs/abc/events"),
        ("GET", "/api/jobs/abc/routes.zip"),
        ("GET", "/api/routes/abc.gpx"),
        ("POST", "/api/geocode"),
        ("POST", "/api/jobs"),
    ]:
        assert client.request(method, path).status_code == 401, (method, path)
    assert client.get("/", headers=AUTH).status_code == 200


def test_api_docs_are_hidden(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    for path in ("/docs", "/redoc", "/openapi.json"):
        resp = client.get(path, headers=AUTH)  # a built web app may answer with its index page
        assert "swagger" not in resp.text.lower() and '"paths"' not in resp.text
        assert "redoc" not in resp.text.lower()


def test_failed_logins_are_logged_without_the_password(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = _make(tmp_path)
    with caplog.at_level(logging.INFO, logger="garmin_routes.api.security"):
        client.get("/api/routes", headers=_basic("mallory", "hunter2-secret"))
    text = caplog.text
    assert "mallory" in text and "Failed login" in text
    assert "hunter2-secret" not in text and PASSWORD not in text


def test_repeated_failures_get_throttled(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    bad = _basic("runner", "nope-nope-nope")
    codes = [client.get("/api/routes", headers=bad).status_code for _ in range(12)]
    assert codes[0] == 401 and codes[-1] == 429
    assert client.get("/api/health").status_code == 200


# ----------------------------------------------------------------- limits


def test_a_job_within_limits_is_accepted(tmp_path: Path) -> None:
    _tiles(tmp_path)
    client, runner = _make(tmp_path)
    resp = client.post("/api/jobs", json=_job(), headers=AUTH)
    assert resp.status_code == 202
    assert len(runner.calls) == 1
    # Marked as a stranger's job, so it never joins the owner's route list.
    assert (tmp_path / "jobs" / resp.json()["job_id"] / "public").is_file()


def test_public_jobs_never_use_personal_learning(tmp_path: Path) -> None:
    _tiles(tmp_path)
    client, runner = _make(tmp_path)
    client.post("/api/jobs", json=_job(use_learning=True, hints=True), headers=AUTH)
    request = runner.calls[0][1]
    assert request.use_learning is False and request.hints is False


@pytest.mark.parametrize(
    ("field", "value"),
    [("max_km", 21), ("steps", 4), ("variants", 3), ("radius_m", 12001)],
)
def test_oversized_jobs_are_rejected(tmp_path: Path, field: str, value: int) -> None:
    _tiles(tmp_path)
    client, runner = _make(tmp_path)
    resp = client.post("/api/jobs", json=_job(**{field: value}), headers=AUTH)
    assert resp.status_code == 422
    assert "veřejném režimu" in resp.json()["detail"]
    assert runner.calls == []


def test_the_limits_themselves_are_allowed(tmp_path: Path) -> None:
    _tiles(tmp_path)
    client, runner = _make(tmp_path)
    body = _job(min_km=10, max_km=20, steps=3, variants=2, radius_m=12000)
    assert client.post("/api/jobs", json=body, headers=AUTH).status_code == 202
    assert len(runner.calls) == 1


def test_a_full_queue_returns_429_with_the_czech_message(tmp_path: Path) -> None:
    _tiles(tmp_path)
    _queue(tmp_path, "running", "r1")
    for i in range(3):
        _queue(tmp_path, "queued", f"q{i}")
    client, runner = _make(tmp_path)
    resp = client.post("/api/jobs", json=_job(), headers=AUTH)
    assert resp.status_code == 429
    assert resp.json()["detail"] == "Teď se počítá jiná trasa, zkus to za chvíli."
    assert runner.calls == []


def test_a_short_queue_still_accepts_jobs(tmp_path: Path) -> None:
    _tiles(tmp_path)
    _queue(tmp_path, "running", "r1")
    _queue(tmp_path, "queued", "q1")
    client, runner = _make(tmp_path)
    assert client.post("/api/jobs", json=_job(), headers=AUTH).status_code == 202
    assert len(runner.calls) == 1


def test_finished_jobs_do_not_count_against_the_queue(tmp_path: Path) -> None:
    for i in range(5):
        _queue(tmp_path, "done", f"d{i}")
    assert public.count_active_jobs(tmp_path / "jobs") == (0, 0)


def test_a_country_without_tiles_is_rejected(tmp_path: Path) -> None:
    client, runner = _make(tmp_path)  # no tile cache built
    resp = client.post("/api/jobs", json=_job(), headers=AUTH)
    assert resp.status_code == 400
    assert resp.json()["detail"] == "Pro tuto oblast zatím nemáme mapová data."
    assert runner.calls == []


def test_a_start_without_a_country_is_rejected(tmp_path: Path) -> None:
    _tiles(tmp_path)
    client, _ = _make(tmp_path)
    body = _job()
    body["start"] = {"lat": 49.59, "lon": 17.25, "label": "Někde"}
    resp = client.post("/api/jobs", json=body, headers=AUTH)
    assert resp.status_code == 400


def test_private_mode_keeps_its_old_behaviour(tmp_path: Path) -> None:
    runner = RecordingRunner()
    app = create_app(settings=Settings(data_dir=tmp_path), job_runner=runner)
    client = TestClient(app)
    resp = client.post("/api/jobs", json=_job(max_km=40, steps=5), headers={})
    assert resp.status_code == 202


# ----------------------------------------------------------------- disabled endpoints


def test_personal_and_costly_endpoints_are_disabled(tmp_path: Path) -> None:
    client, runner = _make(tmp_path)
    for method, path, body in [
        ("POST", "/api/data/build", {"country": "cz"}),
        ("PATCH", "/api/routes/abc", {"user_title": "x"}),
        ("POST", "/api/routes/abc/choose", None),
        ("GET", "/api/runs", None),
        ("POST", "/api/runs", None),
        ("GET", "/api/learned", None),
    ]:
        resp = client.request(method, path, json=body, headers=AUTH)
        assert resp.status_code == 403, (method, path)
        assert resp.json()["detail"] == "Tato funkce je ve veřejném režimu vypnutá."
    assert runner.calls == []


def test_read_only_endpoints_still_work(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    assert client.get("/api/data/status", headers=AUTH).status_code == 200


def test_the_owners_routes_and_starts_stay_private(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    resp = client.get("/api/routes", headers=AUTH)
    assert resp.status_code == 403
    assert "start" not in resp.text


# ----------------------------------------------------------------- no leaks


def test_a_server_error_shows_no_path_or_trace(
    tmp_path: Path, caplog: pytest.LogCaptureFixture
) -> None:
    client, _ = _make(tmp_path, geocoder=BrokenGeocoder())
    with caplog.at_level(logging.ERROR):
        resp = client.post("/api/geocode", json={"query": "Olomouc"}, headers=AUTH)
    assert resp.status_code == 500
    assert resp.json() == {"detail": "Něco se pokazilo. Zkus to prosím znovu."}
    assert "/home/secret" not in resp.text and "Traceback" not in resp.text
    assert "/home/secret" in caplog.text  # the details are still in the log


def test_a_failed_job_status_hides_paths(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    job_dir = tmp_path / "jobs" / "j1"
    job_dir.mkdir(parents=True)
    write_status(
        job_dir,
        JobStatus(
            state="error",
            phase="error",
            progress=1.0,
            message="Route generation failed",
            error="FileNotFoundError: /home/secret/tiles/manifest.json",
        ),
    )
    body = client.get("/api/jobs/j1", headers=AUTH).json()
    assert "/home/secret" not in json.dumps(body)
    assert body["error"] == "Něco se pokazilo. Zkus to prosím znovu."
    events = client.get("/api/jobs/j1/events", headers=AUTH).text
    assert "/home/secret" not in events


def test_harmless_error_text_is_kept(tmp_path: Path) -> None:
    settings = _settings(tmp_path)
    status = JobStatus(
        state="error", phase="error", progress=1.0, message="Žádná trasa", error=None
    )
    assert public.safe_status(settings, status) is status


# ----------------------------------------------------------------- headers, IP


def test_security_headers_are_on_every_response(tmp_path: Path) -> None:
    client, _ = _make(tmp_path)
    for resp in (
        client.get("/api/health"),
        client.get("/api/data/status", headers=AUTH),
        client.get("/api/routes"),  # the 401 too
    ):
        assert resp.headers["x-content-type-options"] == "nosniff"
        assert resp.headers["referrer-policy"] == "strict-origin-when-cross-origin"
        assert resp.headers["x-frame-options"] == "DENY"
        assert resp.headers["cache-control"] == "no-store"  # answers of the API are not kept


def test_client_ip_trusts_the_forwarded_header_only_in_public_mode() -> None:
    headers = {"x-forwarded-for": "6.6.6.6, 203.0.113.7"}
    assert public.client_ip(headers, "10.0.0.1", public=True) == "203.0.113.7"
    assert public.client_ip(headers, "10.0.0.1", public=False) == "10.0.0.1"
    assert public.client_ip({}, None, public=True) == "unknown"


# ----------------------------------------------------------------- geocoding


def test_geocode_is_limited_per_ip(tmp_path: Path) -> None:
    client, _ = _make(tmp_path, geocoder=FakeGeocoder())
    codes = [
        client.post(
            "/api/geocode",
            json={"query": f"place {i}"},
            headers={**AUTH, "X-Forwarded-For": "198.51.100.1"},
        ).status_code
        for i in range(21)
    ]
    assert codes[:20] == [200] * 20 and codes[20] == 429
    other = client.post(
        "/api/geocode",
        json={"query": "elsewhere"},
        headers={**AUTH, "X-Forwarded-For": "198.51.100.2"},
    )
    assert other.status_code == 200


def test_geocode_results_are_cached_for_a_day(monkeypatch: pytest.MonkeyPatch) -> None:
    fake = FakeGeocoder()
    service = GeocodeService(geocoder=fake, min_interval_s=0.0)
    clock = [1000.0]
    monkeypatch.setattr("garmin_routes.api.routers.geocode.time.monotonic", lambda: clock[0])
    service.search("Olomouc")
    clock[0] += 23 * 3600
    service.search("olomouc ")
    assert fake.queries == ["Olomouc"]
    clock[0] += 2 * 3600
    service.search("Olomouc")
    assert fake.queries == ["Olomouc", "Olomouc"]


def test_user_agent_carries_the_contact_address() -> None:
    assert geocode_user_agent(None) == USER_AGENT
    assert geocode_user_agent(" me@example.com ") == "garmin-routes/0.1.0 (me@example.com)"


@pytest.mark.parametrize("covered", [True, False])
def test_a_start_without_a_country_uses_the_tiles_that_cover_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, covered: bool
) -> None:
    from garmin_routes.extract import OsmTileStore

    found = tmp_path / "tiles" / SLUG if covered else None
    monkeypatch.setattr(OsmTileStore, "find_tile_dir_for_area", lambda *_a: found)
    client, _ = _make(tmp_path)
    start = {"lat": 49.59, "lon": 17.25, "label": "49.59, 17.25", "country_code": None}
    resp = client.post("/api/jobs", json=_job(start=start), headers=AUTH)
    assert resp.status_code == (202 if covered else 400), resp.text

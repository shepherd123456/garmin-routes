from __future__ import annotations

import io
import json
import zipfile
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from garmin_routes.api.app import create_app
from garmin_routes.api.schemas import JobCreateRequest, JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import read_status, write_status


class FakeJobRunner:
    def __init__(self, complete_immediately: bool = True) -> None:
        self.calls: list[tuple[str, JobCreateRequest, Path]] = []
        self.complete_immediately = complete_immediately

    def submit(self, job_id: str, request: JobCreateRequest, job_dir: Path) -> None:
        self.calls.append((job_id, request, job_dir))
        if not self.complete_immediately:
            return

        gpx_dir = job_dir / "gpx"
        gpx_dir.mkdir(parents=True, exist_ok=True)
        route_id = f"{job_id}-nature-1"
        gpx_path = gpx_dir / f"{route_id}.gpx"
        gpx_path.write_text('<?xml version="1.0"?><gpx version="1.1"></gpx>', encoding="utf-8")

        geojson = {
            "type": "FeatureCollection",
            "features": [
                {
                    "type": "Feature",
                    "geometry": {"type": "Point", "coordinates": [17.2509, 49.5938]},
                    "properties": {"kind": "start", "label": request.start.label},
                },
                {
                    "type": "Feature",
                    "geometry": {
                        "type": "LineString",
                        "coordinates": [[17.2509, 49.5938], [17.2609, 49.6038], [17.2509, 49.5938]],
                    },
                    "properties": {
                        "id": route_id,
                        "profile": "nature",
                        "length_km": 10.2,
                        "green_pct": 65.0,
                        "unpaved_pct": 40.0,
                        "max_dist_km": 3.4,
                        "overlap_pct": 5.0,
                        "hotspots_used": 2,
                    },
                },
            ],
        }
        (job_dir / "routes.geojson").write_text(json.dumps(geojson), encoding="utf-8")
        write_status(
            job_dir,
            JobStatus(state="done", phase="done", progress=1.0, message="Finished"),
        )


def _make_client(tmp_path: Path, runner: FakeJobRunner) -> TestClient:
    settings = Settings(data_dir=tmp_path, sse_poll_interval_s=0.01, geocode_min_interval_s=0.0)
    app = create_app(settings=settings, job_runner=runner)
    return TestClient(app)


def test_health_check(tmp_path: Path) -> None:
    client = _make_client(tmp_path, FakeJobRunner())
    resp = client.get("/api/health")
    assert resp.status_code == 200
    assert resp.json() == {
        "status": "ok",
        "app": "garmin_routes",
        "version": "0.1.0",
        "public": False,
        "llm": False,
        "ai_review": False,
        "carto_key": None,
    }


def test_health_gives_the_web_app_the_carto_key(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path, carto_key="owner-key")  # type: ignore[arg-type]
    client = TestClient(create_app(settings=settings, job_runner=FakeJobRunner()))
    assert client.get("/api/health").json()["carto_key"] == "owner-key"
    assert "owner-key" not in repr(settings)


@pytest.mark.parametrize(
    "overrides",
    [
        {"min_km": 2.5},
        {"max_km": 55.0},
        {"min_km": 20.0, "max_km": 10.0},
        {"steps": 0},
        {"steps": 6},
        {"variants": 0},
        {"variants": 4},
    ],
)
def test_create_job_validation_errors(tmp_path: Path, overrides: dict[str, object]) -> None:
    client = _make_client(tmp_path, FakeJobRunner())
    payload = {
        "start": {"lat": 49.5938, "lon": 17.2509, "label": "Olomouc"},
        "min_km": 10.0,
        "max_km": 15.0,
        "steps": 3,
        "profiles": ["nature", "mixed"],
        "variants": 2,
        "tolerance": 0.07,
        "min_reach_ratio": 0.12,
        **overrides,
    }
    resp = client.post("/api/jobs", json=payload)
    assert resp.status_code == 422


def test_job_lifecycle_routes_gpx_and_zip(tmp_path: Path) -> None:
    runner = FakeJobRunner(complete_immediately=True)
    client = _make_client(tmp_path, runner)

    create_resp = client.post(
        "/api/jobs",
        json={
            "start": {"lat": 49.5938, "lon": 17.2509, "label": "Olomouc"},
            "min_km": 10.0,
            "max_km": 15.0,
            "steps": 2,
            "profiles": ["nature"],
            "variants": 1,
            "tolerance": 0.07,
            "min_reach_ratio": 0.12,
        },
    )
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]
    assert len(runner.calls) == 1

    status_resp = client.get(f"/api/jobs/{job_id}")
    assert status_resp.status_code == 200
    assert status_resp.json()["state"] == "done"
    assert status_resp.json()["progress"] == 1.0

    routes_resp = client.get(f"/api/jobs/{job_id}/routes")
    assert routes_resp.status_code == 200
    fc = routes_resp.json()
    assert fc["type"] == "FeatureCollection"
    route_id = fc["features"][1]["properties"]["id"]

    gpx_resp = client.get(f"/api/routes/{route_id}.gpx")
    assert gpx_resp.status_code == 200
    assert "<gpx" in gpx_resp.text
    assert 'filename="olomouc_priroda_10km_1.gpx"' in gpx_resp.headers["content-disposition"]

    zip_resp = client.get(f"/api/jobs/{job_id}/routes.zip")
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        assert zf.namelist() == ["olomouc_priroda_10km_1.gpx"]


def test_job_sse_emits_first_event(tmp_path: Path) -> None:
    runner = FakeJobRunner(complete_immediately=True)
    client = _make_client(tmp_path, runner)
    create_resp = client.post(
        "/api/jobs",
        json={"start": {"lat": 49.5938, "lon": 17.2509, "label": "Olomouc"}},
    )
    job_id = create_resp.json()["job_id"]

    events: list[tuple[str | None, dict[str, object]]] = []
    with client.stream("GET", f"/api/jobs/{job_id}/events") as stream:
        assert stream.status_code == 200
        current_event: str | None = None
        for line in stream.iter_lines():
            if line.startswith("event:"):
                current_event = line.split(":", 1)[1].strip()
            elif line.startswith("data:"):
                payload = json.loads(line.split(":", 1)[1].strip())
                events.append((current_event, payload))
                break

    assert len(events) == 1
    assert events[0][0] == "status"
    assert events[0][1]["state"] == "done"


def test_job_sse_sends_every_change_once_and_ends(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client = _make_client(tmp_path, FakeJobRunner())
    write_status(
        tmp_path / "jobs" / "job1",
        JobStatus(state="queued", phase="queued", progress=0.0, message="čeká"),
    )
    steps = [
        ("queued", 0.0), ("queued", 0.0),  # the first read is the check before the answer
        ("running", 0.5), ("fails", 0.0), ("running", 0.5), ("done", 1.0),
    ]
    reads = iter(steps)

    def fake_read(_job_dir: Path, last_known: JobStatus | None = None) -> JobStatus:
        state, progress = next(reads)
        if state == "fails":  # one bad read must not end the stream
            raise OSError("busy")
        return JobStatus(state=state, phase=state, progress=progress, message="čeká")  # type: ignore[arg-type]

    monkeypatch.setattr("garmin_routes.api.routers.jobs.read_status", fake_read)
    resp = client.get("/api/jobs/job1/events")
    assert resp.headers["content-type"].startswith("text/event-stream")
    assert resp.headers["cache-control"] == "no-store"
    sent = [json.loads(line[6:]) for line in resp.text.splitlines() if line.startswith("data: ")]
    assert [(s["state"], s["progress"]) for s in sent] == [
        ("queued", 0.0), ("running", 0.5), ("done", 1.0)
    ]
    assert sent[0]["message"] == "čeká"


def test_friendly_gpx_and_zip_filenames_for_all_profiles_and_diacritics(tmp_path: Path) -> None:
    runner = FakeJobRunner(complete_immediately=False)
    client = _make_client(tmp_path, runner)

    create_resp = client.post(
        "/api/jobs",
        json={
            "start": {"lat": 48.9745, "lon": 14.4743, "label": "České Budějovice"},
            "profiles": ["nature", "mixed", "far"],
        },
    )
    assert create_resp.status_code == 202
    job_id = create_resp.json()["job_id"]
    job_dir = tmp_path / "jobs" / job_id
    gpx_dir = job_dir / "gpx"
    gpx_dir.mkdir(parents=True, exist_ok=True)

    specs = [
        (f"{job_id}-nature-1", "nature", 12.0, "ceske-budejovice_priroda_12km_1.gpx"),
        (f"{job_id}-nature-2", "nature", 12.1, "ceske-budejovice_priroda_12km_2.gpx"),
        (f"{job_id}-mixed-3", "mixed", 12.0, "ceske-budejovice_mix_12km_1.gpx"),
        (f"{job_id}-far-4", "far", 15.0, "ceske-budejovice_nejdal_15km_1.gpx"),
    ]
    features: list[dict[str, object]] = [
        {
            "type": "Feature",
            "geometry": {"type": "Point", "coordinates": [14.4743, 48.9745]},
            "properties": {"kind": "start", "label": "České Budějovice"},
        }
    ]
    for rid, profile, length_km, _ in specs:
        (gpx_dir / f"{rid}.gpx").write_text(
            '<?xml version="1.0"?><gpx version="1.1"></gpx>', encoding="utf-8"
        )
        features.append(
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[14.4743, 48.9745], [14.4843, 48.9845], [14.4743, 48.9745]],
                },
                "properties": {
                    "id": rid,
                    "profile": profile,
                    "length_km": length_km,
                    "green_pct": 50.0,
                    "unpaved_pct": 30.0,
                    "max_dist_km": 4.0,
                    "overlap_pct": 5.0,
                    "hotspots_used": 1,
                },
            }
        )

    (job_dir / "routes.geojson").write_text(
        json.dumps({"type": "FeatureCollection", "features": features}),
        encoding="utf-8",
    )
    write_status(job_dir, JobStatus(state="done", phase="done", progress=1.0, message="Done"))

    for rid, _profile, _length, expected_name in specs:
        resp = client.get(f"/api/routes/{rid}.gpx")
        assert resp.status_code == 200
        disp = resp.headers["content-disposition"]
        assert disp.isascii()
        assert f'filename="{expected_name}"' in disp

    zip_resp = client.get(f"/api/jobs/{job_id}/routes.zip")
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        assert sorted(zf.namelist()) == sorted(expected for _, _, _, expected in specs)


def test_path_traversal_rejected(tmp_path: Path) -> None:
    client = _make_client(tmp_path, FakeJobRunner())
    assert client.get("/api/jobs/bad..id").status_code == 400
    assert client.get("/api/routes/bad..id.gpx").status_code == 400


def test_read_status_retries_and_falls_back_to_last_known(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    job_dir = tmp_path / "jobs" / "readretry"
    prev = JobStatus(state="running", phase="routing", progress=0.5, message="Halfway")
    write_status(job_dir, prev)
    status_path = job_dir / "status.json"

    # Transient PermissionError twice then succeed
    real_open = Path.open
    calls = {"n": 0}

    def flaky_open(self: Path, *args: object, **kwargs: object):
        if self == status_path and calls["n"] < 2:
            calls["n"] += 1
            raise PermissionError(13, "Locked")
        return real_open(self, *args, **kwargs)  # type: ignore[arg-type]

    monkeypatch.setattr(Path, "open", flaky_open)
    assert read_status(job_dir, last_known=prev).progress == 0.5
    assert calls["n"] == 2

    # Persistent JSONDecodeError returns last_known after 5 retries
    status_path.write_text("{truncated", encoding="utf-8")
    monkeypatch.setattr(Path, "open", real_open)
    assert read_status(job_dir, last_known=prev) == prev

    # Persistent FileNotFoundError returns last_known if provided
    status_path.unlink()
    assert read_status(job_dir, last_known=prev) == prev


def test_a_foreign_host_name_gets_no_data(tmp_path: Path) -> None:
    # A page that points its own domain at 127.0.0.1 (DNS rebinding) sends its own Host.
    client = TestClient(
        create_app(settings=Settings(data_dir=tmp_path), job_runner=FakeJobRunner()),
        base_url="http://127.0.0.1:8004",
    )
    assert client.get("/api/health").status_code == 200
    assert client.get("/api/health", headers={"host": "localhost:8004"}).status_code == 200
    assert client.get("/api/runs", headers={"host": "evil.example:8004"}).status_code == 403


def test_a_post_from_a_foreign_origin_is_refused(tmp_path: Path) -> None:
    client = TestClient(
        create_app(settings=Settings(data_dir=tmp_path), job_runner=FakeJobRunner()),
        base_url="http://127.0.0.1:8004",
    )
    refused = client.post("/api/jobs", json={}, headers={"origin": "https://evil.example"})
    assert refused.status_code == 403
    # A local origin gets past the guard (the empty body then fails validation, not the guard).
    local = client.post("/api/jobs", json={}, headers={"origin": "http://localhost:5173"})
    assert local.status_code == 422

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
from garmin_routes.api.storage import write_status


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
    assert resp.json() == {"status": "ok"}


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

    zip_resp = client.get(f"/api/jobs/{job_id}/routes.zip")
    assert zip_resp.status_code == 200
    with zipfile.ZipFile(io.BytesIO(zip_resp.content)) as zf:
        assert zf.namelist() == [f"{route_id}.gpx"]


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


def test_path_traversal_rejected(tmp_path: Path) -> None:
    client = _make_client(tmp_path, FakeJobRunner())
    assert client.get("/api/jobs/bad..id").status_code == 400
    assert client.get("/api/routes/bad..id.gpx").status_code == 400

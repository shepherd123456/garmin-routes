"""Offline tests for the upload formats (ZIP, FIT, FIT.GZ, GPX, TCX) and plan matching."""

from __future__ import annotations

import gzip
import io
import json
import zipfile
from datetime import datetime
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from learning_support import RUN_START, fit_bytes, gpx_bytes, lonlat, loop_nodes, walk

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings
from garmin_routes.learning.importer import load_trace, read_points
from garmin_routes.learning.matching_plan import (
    AUTO_PICK_THRESHOLD,
    TOP_N,
    rank_candidates,
    score_candidate,
)
from garmin_routes.learning.models import AnalysisError
from garmin_routes.learning.registry import RouteRegistry
from garmin_routes.learning.store import LearningStore

LOOP_A = loop_nodes()  # square loop starting at the grid origin
LOOP_B = [(i + 5, j + 5) for i, j in loop_nodes()]  # same shape, ~700 m north-east
AWAY = [(i + 60, j + 60) for i, j in loop_nodes(3)]  # several kilometres away


def tcx_bytes(samples: list[tuple[datetime, float, float]]) -> bytes:
    """A minimal Garmin Training Center file with one lap and one track."""
    points = "".join(
        f"<Trackpoint><Time>{t.strftime('%Y-%m-%dT%H:%M:%SZ')}</Time><Position>"
        f"<LatitudeDegrees>{lat:.7f}</LatitudeDegrees>"
        f"<LongitudeDegrees>{lon:.7f}</LongitudeDegrees>"
        "</Position></Trackpoint>"
        for t, lon, lat in samples
    )
    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>'
        "<TrainingCenterDatabase "
        'xmlns="http://www.garmin.com/xmlschemas/TrainingCenterDatabase/v2">'
        '<Activities><Activity Sport="Running"><Lap><Track>'
        f"{points}"
        "</Track></Lap></Activity></Activities></TrainingCenterDatabase>"
    )
    return xml.encode("utf-8")


def _zip(entries: dict[str, bytes]) -> bytes:
    buffer = io.BytesIO()
    with zipfile.ZipFile(buffer, "w", zipfile.ZIP_DEFLATED) as zf:
        for name, payload in entries.items():
            zf.writestr(name, payload)
    return buffer.getvalue()


# ---------------------------------------------------------------- upload formats


def test_zip_with_a_fit_a_gz_and_a_gpx_takes_the_first_activity() -> None:
    fit = walk(LOOP_A)
    gpx = walk(LOOP_A, speed=6.0)
    archive = _zip(
        {
            "readme.txt": b"Exported from Garmin Connect",
            "track.gpx": gpx_bytes(gpx),
            "activity.fit": fit_bytes(fit),
            "backup.fit.gz": gzip.compress(fit_bytes(walk(LOOP_A, speed=2.0))),
        }
    )
    assert len(fit) != len(gpx)
    # "activity.fit" sorts first, and the plain text file is never a candidate.
    assert len(read_points(archive, "export.zip")) == len(fit)


def test_zip_with_only_a_gzipped_fit_is_unpacked() -> None:
    samples = walk(LOOP_A, speed=2.0)
    archive = _zip({"notes.txt": b"x", "activity.fit.gz": gzip.compress(fit_bytes(samples))})
    assert len(read_points(archive, "export.zip")) == len(samples)


def test_zip_with_only_a_gpx_is_read_and_the_extension_is_not_needed() -> None:
    samples = walk(LOOP_A, speed=6.0)
    archive = _zip({"2026-11-01.gpx": gpx_bytes(samples)})
    assert len(read_points(archive, "whatever.bin")) == len(samples)  # detected by content
    trace = load_trace(archive, "export.zip")
    assert trace.lat.size == len(samples)


def test_a_plain_gzipped_fit_is_accepted() -> None:
    samples = walk(LOOP_A)
    assert len(read_points(gzip.compress(fit_bytes(samples)), "run.fit.gz")) == len(samples)


def test_tcx_is_read_like_gpx_and_fit() -> None:
    samples = walk(LOOP_A, speed=6.0)
    points = read_points(tcx_bytes(samples), "activity.tcx")
    assert len(points) == len(samples)
    trace = load_trace(tcx_bytes(samples), "activity.tcx")
    assert trace.lat.size == len(samples)
    # Still recognised without the extension, and inside a ZIP.
    assert len(read_points(tcx_bytes(samples), "download")) == len(samples)
    assert len(read_points(_zip({"activity.tcx": tcx_bytes(samples)}), "export.zip")) == len(
        samples
    )


def test_a_bad_zip_gives_a_czech_error() -> None:
    with pytest.raises(AnalysisError, match="ZIP soubor se nepodařilo přečíst"):
        read_points(b"PK\x03\x04 rubbish, not really an archive", "export.zip")
    with pytest.raises(AnalysisError, match="nenašel záznam aktivity"):
        read_points(_zip({"readme.txt": b"no activity here"}), "export.zip")


def test_zip_entries_with_path_traversal_are_ignored() -> None:
    samples = walk(LOOP_A)
    evil = _zip({"../../etc/evil.gpx": gpx_bytes(samples), "/abs/evil.gpx": gpx_bytes(samples)})
    with pytest.raises(AnalysisError, match="nenašel záznam aktivity"):
        read_points(evil, "export.zip")
    # A safe entry next to the unsafe ones is still used.
    mixed = _zip({"../evil.gpx": b"x", "garmin/activity.gpx": gpx_bytes(samples)})
    assert len(read_points(mixed, "export.zip")) == len(samples)


def test_a_zip_that_would_unpack_too_big_is_refused() -> None:
    bomb = _zip({"activity.gpx": b"\0" * (51 * 1024 * 1024)})
    assert len(bomb) < 1024 * 1024  # tiny on disk, huge unpacked
    with pytest.raises(AnalysisError, match="50 MB"):
        read_points(bomb, "export.zip")


def test_a_tcx_without_usable_trackpoints_is_rejected() -> None:
    with pytest.raises(AnalysisError, match="málo bodů"):
        read_points(tcx_bytes(walk(LOOP_A)[:3]), "activity.tcx")
    with pytest.raises(AnalysisError, match="TCX se nepodařilo přečíst"):
        read_points(b"<TrainingCenterDatabase><Activities>", "activity.tcx")


# ---------------------------------------------------------------- plan matching


def _route_feature(route_id: str, path: list[tuple[int, int]]) -> dict[str, Any]:
    return {
        "type": "Feature",
        "geometry": {"type": "LineString", "coordinates": [list(lonlat(i, j)) for i, j in path]},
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


def _registry(
    tmp_path: Path, routes: dict[str, list[tuple[int, int]]]
) -> tuple[RouteRegistry, Path]:
    jobs_dir = tmp_path / "jobs"
    (jobs_dir / "job1").mkdir(parents=True, exist_ok=True)
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": list(lonlat(0, 0))},
                "properties": {"kind": "start", "label": "Start"},
            },
            *(_route_feature(route_id, path) for route_id, path in routes.items()),
        ],
    }
    (jobs_dir / "job1" / "routes.geojson").write_text(json.dumps(geojson), encoding="utf-8")
    registry = RouteRegistry(LearningStore(tmp_path / "learning.sqlite"))
    assert registry.sync_from_jobs(jobs_dir) == len(routes)
    return registry, jobs_dir


def test_a_trace_of_route_a_is_ranked_above_route_b(tmp_path: Path) -> None:
    registry, jobs_dir = _registry(
        tmp_path, {"job1-nature-1": LOOP_A, "job1-nature-2": LOOP_B}
    )
    trace = load_trace(fit_bytes(walk(LOOP_A)), "run.fit")
    ranked = rank_candidates(trace, registry.list_routes(), jobs_dir)
    assert [c.route_id for c in ranked] == ["job1-nature-1", "job1-nature-2"]
    assert ranked[0].score > AUTO_PICK_THRESHOLD and ranked[0].suggested
    assert ranked[1].score < AUTO_PICK_THRESHOLD and not ranked[1].suggested
    assert ranked[0].code and ranked[0].title  # the registry's name travels with the candidate

    # And the other way round: a run of B puts B on top.
    other = load_trace(fit_bytes(walk(LOOP_B)), "run.fit")
    assert rank_candidates(other, registry.list_routes(), jobs_dir)[0].route_id == "job1-nature-2"


def test_a_trace_far_from_every_route_scores_low(tmp_path: Path) -> None:
    registry, jobs_dir = _registry(
        tmp_path, {"job1-nature-1": LOOP_A, "job1-nature-2": LOOP_B}
    )
    trace = load_trace(fit_bytes(walk(AWAY)), "run.fit")
    ranked = rank_candidates(trace, registry.list_routes(), jobs_dir)
    assert len(ranked) == 2
    assert all(c.score < 0.1 and not c.suggested for c in ranked)


def test_only_the_ten_best_candidates_are_returned(tmp_path: Path) -> None:
    routes = {
        f"job1-nature-{k + 1}": [(i + k, j + k) for i, j in loop_nodes(4)] for k in range(12)
    }
    registry, jobs_dir = _registry(tmp_path, routes)
    trace = load_trace(fit_bytes(walk(routes["job1-nature-1"])), "run.fit")
    ranked = rank_candidates(trace, registry.list_routes(), jobs_dir)
    assert len(ranked) == TOP_N
    assert ranked[0].route_id == "job1-nature-1"
    assert [c.score for c in ranked] == sorted((c.score for c in ranked), reverse=True)


def test_a_half_finished_run_matches_the_plan_but_scores_below_a_full_one() -> None:
    plan = [lonlat(i, j) for i, j in LOOP_A]
    half = LOOP_A[: len(LOOP_A) // 2 + 1]
    partial = score_candidate(
        [(lon, lat) for _, lon, lat in walk(half)], RUN_START, plan, None, None
    )
    full = score_candidate(
        [(lon, lat) for _, lon, lat in walk(LOOP_A)], RUN_START, plan, None, None
    )
    # Cutting the loop short still points at the same plan, just less convincingly.
    assert 0.5 < partial < full
    assert full > AUTO_PICK_THRESHOLD


def test_a_run_after_the_route_was_chosen_scores_a_little_higher() -> None:
    plan = [lonlat(i, j) for i, j in LOOP_A]
    half = LOOP_A[: len(LOOP_A) // 2 + 1]
    trace = [(lon, lat) for _, lon, lat in walk(half)]
    before = score_candidate(trace, RUN_START, plan, None, "2026-11-20T10:00:00+00:00")
    after = score_candidate(trace, RUN_START, plan, None, "2026-10-20T10:00:00+00:00")
    assert after > before  # the run happened after the plan was chosen
    assert score_candidate(trace, RUN_START, plan, None, "nonsense") == before


def test_a_route_without_geometry_on_disk_is_skipped(tmp_path: Path) -> None:
    registry, jobs_dir = _registry(tmp_path, {"job1-nature-1": LOOP_A})
    (jobs_dir / "job1" / "routes.geojson").unlink()
    trace = load_trace(fit_bytes(walk(LOOP_A)), "run.fit")
    assert rank_candidates(trace, registry.list_routes(), jobs_dir) == []


# ---------------------------------------------------------------- confirm and learn


class RecordingRunner:
    """Records submitted analyses without running them."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, str | None]] = []

    def submit_analysis(
        self, run_id: str, run_dir: Path, filename: str, route_id: str | None
    ) -> None:
        self.calls.append((run_id, route_id))


class NoopJobRunner:
    def submit(self, *_args: Any) -> None:  # pragma: no cover - never called here
        raise AssertionError


def _client(tmp_path: Path) -> tuple[TestClient, RecordingRunner]:
    settings = Settings(data_dir=tmp_path, geocode_min_interval_s=0.0)
    runner = RecordingRunner()
    app = create_app(settings=settings, job_runner=NoopJobRunner(), analysis_runner=runner)
    return TestClient(app), runner


def test_upload_proposes_candidates_and_confirm_starts_the_analysis(tmp_path: Path) -> None:
    _registry(tmp_path, {"job1-nature-1": LOOP_A, "job1-nature-2": LOOP_B})
    (tmp_path / "jobs" / "job1" / "gpx").mkdir()
    (tmp_path / "jobs" / "job1" / "gpx" / "job1-nature-1.gpx").write_text("<gpx/>")
    client, runner = _client(tmp_path)

    created = client.post(
        "/api/runs", files={"file": ("export.zip", _zip({"a.fit": fit_bytes(walk(LOOP_A))}))}
    )
    assert created.status_code == 202
    body = created.json()
    run_id = body["run_id"]
    assert [c["route_id"] for c in body["candidates"]] == ["job1-nature-1", "job1-nature-2"]
    assert body["candidates"][0]["suggested"] is True
    assert body["candidates"][1]["suggested"] is False
    # The recorded track comes back too, so the wizard can draw it beside the proposal.
    assert body["actual"]["geometry"]["type"] == "LineString"
    assert len(body["actual"]["geometry"]["coordinates"]) >= 2
    assert runner.calls == []  # nothing analysed until the plan is confirmed

    confirmed = client.post(f"/api/runs/{run_id}/confirm", json={"route_id": "job1-nature-1"})
    assert confirmed.status_code == 202
    assert runner.calls == [(run_id, "job1-nature-1")]
    assert client.get(f"/api/runs/{run_id}").json()["route_id"] == "job1-nature-1"


def test_learn_marks_the_route_as_learned(tmp_path: Path) -> None:
    registry, _ = _registry(tmp_path, {"job1-nature-1": LOOP_A})
    client, _ = _client(tmp_path)
    store = LearningStore(tmp_path / "learning.sqlite")

    pending = store.create_run("run.fit", "job1-nature-1", state="queued")
    assert client.post(f"/api/runs/{pending}/learn").status_code == 409
    assert registry.get_route("job1-nature-1").status == "proposed"

    done = store.create_run("run.fit", "job1-nature-1", state="done")
    learned = client.post(f"/api/runs/{done}/learn")
    assert learned.status_code == 200 and learned.json()["id"] == done
    assert registry.get_route("job1-nature-1").status == "learned"

    assert client.post("/api/runs/does-not-exist/learn").status_code == 404
    # A run without a plan (or whose route predates the registry) is accepted as it is.
    no_plan = store.create_run("run.fit", None, state="done")
    assert client.post(f"/api/runs/{no_plan}/learn").status_code == 200
    ghost = store.create_run("run.fit", "ghost-nature-9", state="done")
    assert client.post(f"/api/runs/{ghost}/learn").status_code == 200

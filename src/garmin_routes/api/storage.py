"""Filesystem persistence helpers for jobs and route artifacts."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import time
import zipfile
from pathlib import Path

from fastapi import HTTPException, status

from garmin_routes.api.schemas import JobStatus, RoutesGeoJson, TileCacheState

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")


def validate_safe_id(value: str, kind: str = "id") -> str:
    """Validate that an identifier is server-generated style with no path traversal."""
    if not _SAFE_ID_RE.fullmatch(value):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {kind}",
        )
    return value


def resolve_job_dir(jobs_dir: Path, job_id: str) -> Path:
    """Resolve and validate a job directory inside `jobs_dir`."""
    safe_id = validate_safe_id(job_id, kind="job_id")
    base = jobs_dir.resolve()
    job_dir = (base / safe_id).resolve()
    if not job_dir.is_relative_to(base) or job_dir == base:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Invalid job_id")
    return job_dir


def write_status(job_dir: Path, job_status: JobStatus) -> None:
    """Atomically write `status.json` in `job_dir`."""
    job_dir.mkdir(parents=True, exist_ok=True)
    target = job_dir / "status.json"
    fd, tmp_name = tempfile.mkstemp(prefix=".status-", suffix=".tmp", dir=job_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(job_status.model_dump_json(indent=2))
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def read_status(job_dir: Path) -> JobStatus:
    """Read `status.json` from `job_dir` or raise 404."""
    status_path = job_dir / "status.json"
    if not status_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    return JobStatus.model_validate_json(status_path.read_text(encoding="utf-8"))


def read_routes_geojson(job_dir: Path) -> RoutesGeoJson:
    """Read persisted `routes.geojson` from `job_dir`."""
    job_status = read_status(job_dir)
    if job_status.state != "done":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job is in state '{job_status.state}'",
        )
    geojson_path = job_dir / "routes.geojson"
    if not geojson_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Routes not found")
    return RoutesGeoJson.model_validate_json(geojson_path.read_text(encoding="utf-8"))


def find_route_gpx(jobs_dir: Path, route_id: str) -> Path:
    """Locate a persisted GPX file for `route_id` safely inside `jobs_dir`."""
    safe_route_id = validate_safe_id(route_id, kind="route_id")
    if not jobs_dir.is_dir():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route not found")

    base = jobs_dir.resolve()
    filename = f"{safe_route_id}.gpx"
    for entry in base.iterdir():
        if not entry.is_dir():
            continue
        candidate = (entry / "gpx" / filename).resolve()
        if candidate.is_relative_to(base) and candidate.is_file():
            return candidate
    raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Route not found")


def load_or_build_routes_zip(job_dir: Path) -> bytes:
    """Return persisted `routes.zip` bytes or bundle `gpx/*.gpx` into a zip archive."""
    job_status = read_status(job_dir)
    if job_status.state != "done":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"Job is in state '{job_status.state}'",
        )
    zip_path = job_dir / "routes.zip"
    if zip_path.is_file():
        return zip_path.read_bytes()

    gpx_dir = job_dir / "gpx"
    gpx_files = sorted(gpx_dir.glob("*.gpx")) if gpx_dir.is_dir() else []
    if not gpx_files:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Routes archive not found")

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for gpx_file in gpx_files:
            zf.write(gpx_file, arcname=gpx_file.name)
    return buf.getvalue()


def write_routes_geojson(job_dir: Path, geojson: RoutesGeoJson) -> None:
    """Atomically write `routes.geojson` in `job_dir`."""
    job_dir.mkdir(parents=True, exist_ok=True)
    target = job_dir / "routes.geojson"
    fd, tmp_name = tempfile.mkstemp(prefix=".routes-", suffix=".tmp", dir=job_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(geojson.model_dump_json(indent=2))
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def write_tile_status(
    tiles_dir: Path,
    country_slug: str,
    state: TileCacheState,
    message: str | None = None,
) -> None:
    """Atomically write `<country_slug>.status.json` inside `tiles_dir`."""
    safe_slug = validate_safe_id(country_slug, kind="country")
    tiles_dir.mkdir(parents=True, exist_ok=True)
    target = tiles_dir / f"{safe_slug}.status.json"
    payload = {"state": state, "message": message}
    fd, tmp_name = tempfile.mkstemp(prefix=".tile-status-", suffix=".tmp", dir=tiles_dir)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(json.dumps(payload, indent=2))
        os.replace(tmp_name, target)
    except Exception:
        if os.path.exists(tmp_name):
            os.unlink(tmp_name)
        raise


def cleanup_old_jobs(
    jobs_dir: Path,
    max_age_days: int = 7,
    now: float | None = None,
) -> list[str]:
    """Delete persisted job directories older than `max_age_days` and return removed IDs."""
    if not jobs_dir.is_dir():
        return []

    current_time = time.time() if now is None else now
    cutoff = current_time - max_age_days * 86_400
    removed: list[str] = []

    for entry in jobs_dir.iterdir():
        if not entry.is_dir():
            continue
        status_file = entry / "status.json"
        try:
            mtime = status_file.stat().st_mtime if status_file.is_file() else entry.stat().st_mtime
        except OSError:
            continue
        if mtime < cutoff:
            shutil.rmtree(entry, ignore_errors=True)
            removed.append(entry.name)
    return removed

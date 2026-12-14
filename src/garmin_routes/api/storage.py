"""Filesystem persistence helpers for jobs and route artifacts."""
from __future__ import annotations

import io
import json
import os
import re
import shutil
import tempfile
import time
import unicodedata
import zipfile
from collections.abc import Collection
from pathlib import Path

from fastapi import HTTPException, status
from pydantic import ValidationError

from garmin_routes.api.schemas import (
    JobStatus,
    RouteFeature,
    RoutesGeoJson,
    StartFeature,
    TileCacheState,
)

_SAFE_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")

_PROFILE_SLUGS: dict[str, str] = {
    "nature": "priroda",
    "mixed": "mix",
    "far": "nejdal",
}

_PROFILE_TITLES: dict[str, str] = {
    "nature": "Příroda",
    "mixed": "Mix",
    "far": "Nejdál",
}


def slugify_ascii(text: str, fallback: str = "start", max_length: int = 48) -> str:
    """Convert text into a lowercase plain-ASCII slug."""
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    if max_length > 0 and len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug or fallback


def format_route_title(start_label: str, profile: str, length_km: float, index: int) -> str:
    """Build a readable Czech GPX title like 'Olomouc - Příroda 12 km #1'."""
    clean_start = " ".join(start_label.split()) or "Start"
    profile_title = _PROFILE_TITLES.get(profile, profile.capitalize())
    km_rounded = int(round(round(length_km, 2)))
    return f"{clean_start} - {profile_title} {km_rounded} km #{index}"


def format_route_filename(start_label: str, profile: str, length_km: float, index: int) -> str:
    """Build a plain-ASCII GPX filename like 'olomouc_priroda_12km_1.gpx'."""
    start_slug = slugify_ascii(start_label, fallback="start")
    profile_slug = _PROFILE_SLUGS.get(profile, slugify_ascii(profile, fallback="trasa"))
    km_rounded = int(round(round(length_km, 2)))
    return f"{start_slug}_{profile_slug}_{km_rounded}km_{index}.gpx"


def build_route_filename_map(job_dir: Path) -> dict[str, str]:
    """Map route IDs in `job_dir/routes.geojson` to human-friendly GPX filenames."""
    geojson_path = job_dir / "routes.geojson"
    if not geojson_path.is_file():
        return {}
    geojson = RoutesGeoJson.model_validate_json(geojson_path.read_text(encoding="utf-8"))

    start_label = "Start"
    for feature in geojson.features:
        if isinstance(feature, StartFeature):
            start_label = feature.properties.label
            break

    counts: dict[tuple[str, int], int] = {}
    mapping: dict[str, str] = {}
    for feature in geojson.features:
        if not isinstance(feature, RouteFeature):
            continue
        props = feature.properties
        if props.gpx_filename:
            mapping[props.id] = props.gpx_filename
            continue
        km_rounded = int(round(round(props.length_km, 2)))
        key = (props.profile, km_rounded)
        counts[key] = counts.get(key, 0) + 1
        mapping[props.id] = format_route_filename(
            start_label=start_label,
            profile=props.profile,
            length_km=props.length_km,
            index=counts[key],
        )
    return mapping


def resolve_route_download_filename(job_dir: Path, route_id: str) -> str:
    """Return the friendly GPX download filename for `route_id`."""
    try:
        mapping = build_route_filename_map(job_dir)
    except Exception:  # noqa: BLE001
        return f"{route_id}.gpx"
    return mapping.get(route_id, f"{route_id}.gpx")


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


_LAST_KNOWN_STATUS: dict[Path, JobStatus] = {}


def _atomic_write_text(
    target: Path,
    content: str,
    prefix: str,
    max_retries: int = 15,
    max_wait_s: float | None = None,
) -> None:
    """Atomically write `content` to `target` with Windows-safe os.replace retries."""
    target.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp_name = tempfile.mkstemp(prefix=prefix, suffix=".tmp", dir=target.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(content)
        deadline = time.monotonic() + max_wait_s if max_wait_s is not None else None
        attempt = 0
        while True:
            try:
                os.replace(tmp_name, target)
                return
            except (PermissionError, OSError):
                if deadline is not None:
                    remaining = deadline - time.monotonic()
                    if remaining <= 0:
                        raise
                    delay = min(0.1, 0.02 * (attempt + 1), remaining)
                else:
                    if attempt >= max_retries:
                        raise
                    delay = min(0.1, 0.02 * (attempt + 1))
                attempt += 1
                time.sleep(delay)
    finally:
        if os.path.exists(tmp_name):
            try:
                os.unlink(tmp_name)
            except OSError:
                pass


def write_status(
    job_dir: Path,
    job_status: JobStatus,
    max_wait_s: float | None = None,
) -> None:
    """Atomically write `status.json` in `job_dir`."""
    _atomic_write_text(
        target=job_dir / "status.json",
        content=job_status.model_dump_json(indent=2),
        prefix=".status-",
        max_wait_s=max_wait_s,
    )


def read_status(job_dir: Path, last_known: JobStatus | None = None) -> JobStatus:
    """Read `status.json` from `job_dir`, retrying transient Windows replace errors."""
    status_path = job_dir / "status.json"
    cache_key = status_path.resolve()
    if not job_dir.is_dir():
        _LAST_KNOWN_STATUS.pop(cache_key, None)
    fallback = (
        last_known
        if last_known is not None
        else (_LAST_KNOWN_STATUS.get(cache_key) if job_dir.is_dir() else None)
    )

    max_retries = 5
    last_exc: Exception | None = None
    for attempt in range(max_retries + 1):
        try:
            with status_path.open("r", encoding="utf-8") as handle:
                raw = handle.read()
            parsed = JobStatus.model_validate(json.loads(raw))
            _LAST_KNOWN_STATUS[cache_key] = parsed
            return parsed
        except (PermissionError, json.JSONDecodeError, ValidationError, FileNotFoundError) as exc:
            last_exc = exc
            if attempt < max_retries:
                time.sleep(0.02)

    if fallback is not None:
        return fallback
    if isinstance(last_exc, FileNotFoundError) or not status_path.is_file():
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Job not found")
    assert last_exc is not None
    raise last_exc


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
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Routes archive not found"
        )

    try:
        filename_map = build_route_filename_map(job_dir)
    except Exception:  # noqa: BLE001
        filename_map = {}

    buf = io.BytesIO()
    with zipfile.ZipFile(buf, mode="w", compression=zipfile.ZIP_DEFLATED) as zf:
        for gpx_file in gpx_files:
            arcname = filename_map.get(gpx_file.stem, gpx_file.name)
            zf.write(gpx_file, arcname=arcname)
    return buf.getvalue()


def write_routes_geojson(job_dir: Path, geojson: RoutesGeoJson) -> None:
    """Atomically write `routes.geojson` in `job_dir`."""
    _atomic_write_text(
        target=job_dir / "routes.geojson",
        content=geojson.model_dump_json(indent=2),
        prefix=".routes-",
    )


def write_tile_status(
    tiles_dir: Path,
    country_slug: str,
    state: TileCacheState,
    message: str | None = None,
) -> None:
    """Atomically write `<country_slug>.status.json` inside `tiles_dir`."""
    safe_slug = validate_safe_id(country_slug, kind="country")
    payload = {"state": state, "message": message}
    _atomic_write_text(
        target=tiles_dir / f"{safe_slug}.status.json",
        content=json.dumps(payload, indent=2),
        prefix=".tile-status-",
    )


def cleanup_old_jobs(
    jobs_dir: Path,
    max_age_days: int = 7,
    now: float | None = None,
    keep: Collection[str] = (),
) -> list[str]:
    """Delete persisted job directories older than `max_age_days` and return removed IDs.

    Jobs in `keep` stay whatever their age (a chosen route's plan is needed for its runs).
    """
    if not jobs_dir.is_dir():
        return []

    current_time = time.time() if now is None else now
    cutoff = current_time - max_age_days * 86_400
    removed: list[str] = []

    for entry in jobs_dir.iterdir():
        if not entry.is_dir() or entry.name in keep:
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

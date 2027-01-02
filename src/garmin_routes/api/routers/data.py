"""Tile cache status endpoint."""
from __future__ import annotations

import json
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from garmin_routes.api.locks import build_lock_free, resolve_country_region
from garmin_routes.api.routers.runs import require_private
from garmin_routes.api.runner_protocol import DataBuildRunner
from garmin_routes.api.schemas import (
    DataBuildRequest,
    DataBuildResponse,
    DataStatusResponse,
    TileCacheState,
    TileCacheStatus,
)
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import BUILD_INTERRUPTED, UPDATE_INTERRUPTED

router = APIRouter(prefix="/api", tags=["data"])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_data_builder(request: Request) -> DataBuildRunner:
    builder = getattr(request.app.state, "data_builder", None)
    if builder is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Data builder is not configured",
        )
    return builder


def _dir_stats(path: Path) -> tuple[int, float | None]:
    if path.is_file():
        stat = path.stat()
        return stat.st_size, stat.st_mtime
    total = 0
    latest_mtime: float | None = None
    for child in path.rglob("*"):
        if child.is_file():
            stat = child.stat()
            total += stat.st_size
            if latest_mtime is None or stat.st_mtime > latest_mtime:
                latest_mtime = stat.st_mtime
    return total, latest_mtime


def _read_status_metadata(status_file: Path) -> tuple[TileCacheState | None, str | None]:
    if not status_file.is_file():
        return None, None
    try:
        raw = json.loads(status_file.read_text(encoding="utf-8"))
        raw_state = raw.get("state")
        parsed_state: TileCacheState | None = (
            raw_state if raw_state in ("missing", "ready", "building", "error") else None
        )
        raw_msg = raw.get("message")
        parsed_msg = raw_msg if isinstance(raw_msg, str) else None
        return parsed_state, parsed_msg
    except (OSError, ValueError):
        return "error", "Unreadable tile cache status metadata"


def _country_state(
    tiles_dir: Path, country: str, is_building: Callable[[str], bool]
) -> tuple[TileCacheState | None, str | None]:
    """The written state, except that "building" counts only while somebody really builds.

    A killed build cannot write how it ended. This process knows its own builds, queued ones too;
    a build of any other process (a job, tools.prebuild) holds the country's lock.
    """
    status_file = tiles_dir / f"{country}.status.json"
    state, message = _read_status_metadata(status_file)
    if state != "building" or is_building(country) or not build_lock_free(tiles_dir, country):
        return state, message
    # Read again: the build may have finished between the first look and the lock.
    state, message = _read_status_metadata(status_file)
    if state != "building":
        return state, message
    # A build removes the manifest first and writes it last: with one the map is whole.
    manifest = tiles_dir / country / "manifest.json"
    try:
        finished = manifest.stat().st_mtime_ns >= status_file.stat().st_mtime_ns
    except OSError:
        return "error", BUILD_INTERRUPTED
    return "ready", None if finished else UPDATE_INTERRUPTED


def _read_country_entry(
    entry: Path, is_building: Callable[[str], bool]
) -> TileCacheStatus | None:
    if entry.name.startswith(".") or entry.name.endswith(".lock"):
        return None

    if entry.is_file() and entry.name.endswith(".status.json"):
        country = entry.name[: -len(".status.json")]
        if (entry.parent / country).exists():
            return None
        parsed_state, message = _country_state(entry.parent, country, is_building)
        return TileCacheStatus(
            country=country,
            exists=False,
            size_bytes=0,
            built_at=None,
            state=parsed_state or "missing",
            message=message,
        )

    country = entry.name.split(".")[0] if entry.is_file() else entry.name
    parsed_state, message = _country_state(entry.parent, country, is_building)
    state: TileCacheState = parsed_state or "ready"

    size_bytes, latest_mtime = _dir_stats(entry)
    exists = size_bytes > 0
    if not exists and state == "ready":
        state = "missing"
    built_at = datetime.fromtimestamp(latest_mtime, tz=UTC) if latest_mtime is not None else None
    return TileCacheStatus(
        country=country,
        exists=exists,
        size_bytes=size_bytes,
        built_at=built_at,
        state=state,
        message=message,
    )


@router.get(
    "/data/status",
    response_model=DataStatusResponse,
    operation_id="get_data_status",
)
def get_data_status(
    settings: Annotated[Settings, Depends(get_settings)],
    data_builder: Annotated[DataBuildRunner, Depends(get_data_builder)],
) -> DataStatusResponse:
    """Inspect persisted country tile caches under the configured tiles directory."""
    tiles_dir = settings.tiles_dir
    if not tiles_dir.is_dir():
        return DataStatusResponse(countries=[])

    statuses: list[TileCacheStatus] = []
    seen_countries: set[str] = set()
    for entry in sorted(tiles_dir.iterdir(), key=lambda p: p.name):
        item = _read_country_entry(entry, data_builder.is_building)
        if item is not None and item.country not in seen_countries:
            seen_countries.add(item.country)
            statuses.append(item)
    return DataStatusResponse(countries=statuses)


@router.post(
    "/data/build",
    response_model=DataBuildResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="build_data_cache",
    dependencies=[Depends(require_private)],
)
def build_data_cache(
    payload: DataBuildRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    data_builder: Annotated[DataBuildRunner, Depends(get_data_builder)],
) -> DataBuildResponse:
    """Trigger a one-time Geofabrik extract download and tile-cache build for a country."""
    try:
        slug, region_path, approx_size = resolve_country_region(payload.country)
    except ValueError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    if data_builder.is_building(slug):
        return DataBuildResponse(
            country=slug,
            state="building",
            started=False,
            message=f"Tile cache build for {slug} is already in progress.",
        )

    # A probe, not a guard: the lock file is held by whichever process builds or reads this
    # country's tiles (a job, a run analysis, a build started before a restart), which
    # is_building() above cannot see. The build itself takes the lock again and waits for it.
    if not build_lock_free(settings.tiles_dir, slug):
        return DataBuildResponse(
            country=slug,
            state="building",
            started=False,
            message=f"Tile cache build for {slug} is already in progress.",
        )

    started = data_builder.submit_data_build(slug, region_path, approx_size)
    return DataBuildResponse(
        country=slug,
        state="building",
        started=started,
        message=(
            f"Building tile cache for {region_path} (about 20 minutes, once)."
            if started
            else f"Tile cache build for {slug} is already in progress."
        ),
    )

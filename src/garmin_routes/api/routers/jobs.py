"""Job submission, status polling, SSE streaming, and route download endpoints."""
from __future__ import annotations

import asyncio
import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from fastapi.responses import FileResponse
from sse_starlette.sse import EventSourceResponse

from garmin_routes.api.public import check_job_request, job_admission, safe_status
from garmin_routes.api.runner_protocol import JobRunner
from garmin_routes.api.schemas import (
    JobCreatedResponse,
    JobCreateRequest,
    JobStatus,
    RoutesGeoJson,
)
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import (
    find_route_gpx,
    load_or_build_routes_zip,
    read_routes_geojson,
    read_status,
    resolve_job_dir,
    resolve_route_download_filename,
    write_status,
)
from garmin_routes.learning.registry import PUBLIC_MARKER

router = APIRouter(prefix="/api", tags=["jobs"])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_job_runner(request: Request) -> JobRunner:
    runner = getattr(request.app.state, "job_runner", None)
    if runner is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Job runner is not configured",
        )
    return runner


@router.post(
    "/jobs",
    response_model=JobCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="create_job",
)
def create_job(
    payload: JobCreateRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    runner: Annotated[JobRunner, Depends(get_job_runner)],
) -> JobCreatedResponse:
    """Create a job directory with initial status.json and schedule execution."""
    if settings.public:
        # Personal data stays out of shared runs: no learned model, no hint waypoints.
        payload = payload.model_copy(update={"use_learning": False, "hints": False})
    with job_admission(settings):
        if settings.public:
            check_job_request(settings, payload)
        job_id = uuid.uuid4().hex
        job_dir = resolve_job_dir(settings.jobs_dir, job_id)
        job_dir.mkdir(parents=True, exist_ok=True)
        (job_dir / "request.json").write_text(payload.model_dump_json(indent=2), encoding="utf-8")
        if settings.public:
            (job_dir / PUBLIC_MARKER).touch()

        initial_status = JobStatus(
            state="queued",
            phase="queued",
            progress=0.0,
            message="Job queued",
        )
        write_status(job_dir, initial_status)
        runner.submit(job_id, payload, job_dir)
    return JobCreatedResponse(job_id=job_id)


@router.get(
    "/jobs/{job_id}",
    response_model=JobStatus,
    operation_id="get_job_status",
)
def get_job_status(
    job_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> JobStatus:
    """Return the persisted status for a job."""
    job_dir = resolve_job_dir(settings.jobs_dir, job_id)
    return safe_status(settings, read_status(job_dir))


@router.get(
    "/jobs/{job_id}/events",
    operation_id="stream_job_events",
)
async def stream_job_events(
    job_id: str,
    request: Request,
    settings: Annotated[Settings, Depends(get_settings)],
) -> EventSourceResponse:
    """Stream Server-Sent Events by polling status.json every 500 ms."""
    job_dir = resolve_job_dir(settings.jobs_dir, job_id)
    initial_status = safe_status(settings, read_status(job_dir))

    async def event_generator() -> AsyncIterator[dict[str, str]]:
        last_payload: str | None = None
        last_status: JobStatus = initial_status
        current: JobStatus | None = initial_status
        while True:
            if await request.is_disconnected():
                break

            if current is None:
                current = safe_status(settings, read_status(job_dir, last_known=last_status))

            last_status = current
            serialized = json.dumps(current.model_dump(), sort_keys=True)
            if serialized != last_payload:
                last_payload = serialized
                yield {"event": "status", "data": current.model_dump_json()}

            if current.state in ("done", "error"):
                break

            current = None
            await asyncio.sleep(settings.sse_poll_interval_s)

    return EventSourceResponse(event_generator())


@router.get(
    "/jobs/{job_id}/routes",
    response_model=RoutesGeoJson,
    operation_id="get_job_routes",
)
def get_job_routes(
    job_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> RoutesGeoJson:
    """Return the GeoJSON FeatureCollection for a completed job."""
    job_dir = resolve_job_dir(settings.jobs_dir, job_id)
    return read_routes_geojson(job_dir)


@router.get(
    "/routes/{route_id}.gpx",
    operation_id="download_route_gpx",
    tags=["routes"],
)
def download_route_gpx(
    route_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> FileResponse:
    """Download a persisted GPX file by server-generated route_id."""
    gpx_path = find_route_gpx(settings.jobs_dir, route_id)
    download_name = resolve_route_download_filename(gpx_path.parent.parent, route_id)
    return FileResponse(
        path=gpx_path,
        media_type="application/gpx+xml",
        filename=download_name,
    )


@router.get(
    "/jobs/{job_id}/routes.zip",
    operation_id="download_job_routes_zip",
)
def download_job_routes_zip(
    job_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
) -> Response:
    """Download all GPX routes for a completed job as a zip archive."""
    job_dir = resolve_job_dir(settings.jobs_dir, job_id)
    archive_bytes = load_or_build_routes_zip(job_dir)
    return Response(
        content=archive_bytes,
        media_type="application/zip",
        headers={"Content-Disposition": f'attachment; filename="routes-{job_id}.zip"'},
    )

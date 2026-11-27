"""FastAPI application factory."""
from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response
from starlette.types import Scope

from garmin_routes.api.routers import data, geocode, jobs, learned, routes, runs
from garmin_routes.api.routers.geocode import GeocodeService
from garmin_routes.api.runner import ProcessJobRunner
from garmin_routes.api.runner_protocol import (
    DataBuildRunner,
    GeocoderProtocol,
    JobRunner,
    RunAnalysisRunner,
)
from garmin_routes.api.schemas import HealthResponse
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import cleanup_old_jobs


class SPAStaticFiles(StaticFiles):
    """StaticFiles handler that falls back to index.html for client-side SPA routes."""

    async def get_response(self, path: str, scope: Scope) -> Response:
        try:
            return await super().get_response(path, scope)
        except StarletteHTTPException as exc:
            normalized = path.replace("\\", "/").lstrip("/")
            is_api = normalized == "api" or normalized.startswith("api/")
            if exc.status_code == 404 and not is_api:
                return await super().get_response("index.html", scope)
            raise


def create_app(
    settings: Settings | None = None,
    job_runner: JobRunner | None = None,
    geocoder: GeocoderProtocol | None = None,
    data_builder: DataBuildRunner | None = None,
    analysis_runner: RunAnalysisRunner | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or Settings()
    default_runner = (
        ProcessJobRunner(resolved_settings)
        if job_runner is None or data_builder is None
        else None
    )
    resolved_runner: JobRunner = job_runner if job_runner is not None else default_runner  # type: ignore[assignment]
    if data_builder is not None:
        resolved_builder: DataBuildRunner = data_builder
    elif isinstance(resolved_runner, ProcessJobRunner):
        resolved_builder = resolved_runner
    else:
        assert default_runner is not None
        resolved_builder = default_runner

    if analysis_runner is not None:
        resolved_analysis: RunAnalysisRunner = analysis_runner
    elif hasattr(resolved_runner, "submit_analysis"):
        resolved_analysis = resolved_runner  # type: ignore[assignment]
    elif default_runner is not None:
        resolved_analysis = default_runner
    else:
        default_runner = ProcessJobRunner(resolved_settings)
        resolved_analysis = default_runner

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        cleanup_old_jobs(
            resolved_settings.jobs_dir,
            max_age_days=resolved_settings.job_retention_days,
        )
        try:
            yield
        finally:
            if default_runner is not None:
                default_runner.shutdown(wait=False)

    app = FastAPI(
        title="garmin-routes API",
        version="0.1.0",
        description="Local web API for generating closed running loops from OpenStreetMap data.",
        lifespan=lifespan,
    )
    app.state.settings = resolved_settings
    app.state.job_runner = resolved_runner
    app.state.data_builder = resolved_builder
    app.state.analysis_runner = resolved_analysis
    app.state.geocode_service = GeocodeService(
        geocoder=geocoder,
        min_interval_s=resolved_settings.geocode_min_interval_s,
    )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    @app.get(
        "/api/health",
        response_model=HealthResponse,
        tags=["health"],
        operation_id="health_check",
    )
    def health_check() -> HealthResponse:
        return HealthResponse(status="ok")

    app.include_router(geocode.router)
    app.include_router(jobs.router)
    app.include_router(routes.router)
    app.include_router(learned.router)
    app.include_router(data.router)
    app.include_router(runs.router)

    web_dist = resolved_settings.resolve_web_dist_dir()
    if web_dist is not None:
        app.mount("/", SPAStaticFiles(directory=web_dist, html=True), name="spa")

    return app

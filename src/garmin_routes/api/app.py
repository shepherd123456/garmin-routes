"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from app_kit.web import LocalOnly, SecurityHeaders, mount_spa
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from starlette.responses import JSONResponse

from garmin_routes.ai.gate import Gate, NotLocalError
from garmin_routes.ai.review import RouteReviewer
from garmin_routes.ai.run_review import RunReviewer
from garmin_routes.api.public import GEOCODE_PER_MINUTE, MSG_GENERIC_ERROR, SlidingWindowLimiter
from garmin_routes.api.routers import ai, data, geocode, jobs, learned, routes, runs
from garmin_routes.api.routers.geocode import GeocodeService, geocode_user_agent
from garmin_routes.api.runner import ProcessJobRunner, cleanup_expired_jobs
from garmin_routes.api.runner_protocol import (
    DataBuildRunner,
    GeocoderProtocol,
    JobRunner,
    NoteAdvisorProtocol,
    RunAnalysisRunner,
)
from garmin_routes.api.schemas import HealthResponse
from garmin_routes.api.security import SECURITY_HEADERS, BasicAuthMiddleware
from garmin_routes.api.settings import Settings
from garmin_routes.learning.advisor import GateAdvisor

logger = logging.getLogger(__name__)

APP_NAME = "garmin_routes"  # as in scope.yaml


def _default_gate(settings: Settings) -> Gate | None:
    """The AI gate client, or None without an address (and always in public mode)."""
    if settings.public_mode or not settings.ai_gate_url.strip():
        return None
    try:
        return Gate(
            settings.ai_gate_url.strip(),
            token=settings.ai_gate_token,
            allow_paid=settings.ai_allow_paid,
        )
    except NotLocalError as exc:
        logger.warning("AI is off: %s", exc)
        return None


def create_app(
    settings: Settings | None = None,
    job_runner: JobRunner | None = None,
    geocoder: GeocoderProtocol | None = None,
    data_builder: DataBuildRunner | None = None,
    analysis_runner: RunAnalysisRunner | None = None,
    note_advisor: NoteAdvisorProtocol | None = None,
    ai_gate: Gate | None = None,
) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    resolved_settings = settings or Settings()
    default_runner = (
        ProcessJobRunner(resolved_settings) if job_runner is None or data_builder is None else None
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
        cleanup_expired_jobs(resolved_settings)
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
        # The API docs would show a stranger every endpoint, so public mode hides them.
        docs_url=None if resolved_settings.public_mode else "/docs",
        redoc_url=None if resolved_settings.public_mode else "/redoc",
        openapi_url=None if resolved_settings.public_mode else "/openapi.json",
    )
    app.state.settings = resolved_settings
    app.state.job_runner = resolved_runner
    app.state.data_builder = resolved_builder
    app.state.analysis_runner = resolved_analysis
    gate = ai_gate if ai_gate is not None else _default_gate(resolved_settings)
    if resolved_settings.public_mode:
        # Public mode never spends the owner's AI quota on strangers.
        gate = None
    app.state.ai_gate = gate
    app.state.note_advisor = (
        note_advisor
        if note_advisor is not None
        else (
            GateAdvisor(gate, local_only=resolved_settings.ai_notes_local)
            if gate is not None
            else None
        )
    )
    app.state.route_reviewer = RouteReviewer(gate) if gate is not None else None
    app.state.run_reviewer = RunReviewer(gate) if gate is not None else None
    app.state.geocode_service = GeocodeService(
        geocoder=geocoder,
        min_interval_s=resolved_settings.geocode_min_interval_s,
        user_agent=geocode_user_agent(resolved_settings.contact),
    )
    app.state.geocode_limiter = SlidingWindowLimiter(GEOCODE_PER_MINUTE)
    if resolved_settings.public_mode and not resolved_settings.contact:
        logger.warning(
            "GARMIN_CONTACT is not set; Nominatim's policy asks for a contact address "
            "in the User-Agent."
        )

    app.add_middleware(
        CORSMiddleware,
        allow_origins=resolved_settings.cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    if not resolved_settings.public_mode:
        # Host and Origin must be this computer (DNS rebinding, foreign pages posting to localhost).
        app.add_middleware(LocalOnly)

    if resolved_settings.public_mode:
        assert resolved_settings.public_password is not None
        app.add_middleware(
            BasicAuthMiddleware,
            username=resolved_settings.public_user,
            password=resolved_settings.public_password,
        )
        app.add_middleware(SecurityHeaders, headers=SECURITY_HEADERS)

        @app.exception_handler(Exception)
        async def hide_server_errors(request: Request, exc: Exception) -> JSONResponse:
            # The details (paths, stack trace) stay in the log.
            logger.error("Unhandled error on %s %s", request.method, request.url.path, exc_info=exc)
            return JSONResponse({"detail": MSG_GENERIC_ERROR}, status_code=500)

    @app.get(
        "/api/health",
        response_model=HealthResponse,
        tags=["health"],
        operation_id="health_check",
    )
    def health_check() -> HealthResponse:
        return HealthResponse(
            app=APP_NAME,
            # A stranger in public mode has no use for it.
            version=None if resolved_settings.public_mode else app.version,
            public=resolved_settings.public_mode,
            llm=app.state.note_advisor is not None,
            ai_review=app.state.route_reviewer is not None,
            # Never in public mode: strangers would spend the owner's free quota.
            carto_key=(
                resolved_settings.carto_key.get_secret_value()
                if resolved_settings.carto_key and not resolved_settings.public_mode
                else None
            ),
        )

    app.include_router(geocode.router)
    app.include_router(jobs.router)
    app.include_router(routes.router)
    app.include_router(learned.router)
    app.include_router(data.router)
    app.include_router(runs.router)
    app.include_router(ai.router)

    mount_spa(app, resolved_settings.resolve_web_dist_dir(), name="garmin-routes")

    return app

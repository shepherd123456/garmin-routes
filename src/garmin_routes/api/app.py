"""FastAPI application factory."""

from __future__ import annotations

import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.middleware.trustedhost import TrustedHostMiddleware
from fastapi.staticfiles import StaticFiles
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import HTMLResponse, JSONResponse, Response
from starlette.types import Scope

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
from garmin_routes.api.security import BasicAuthMiddleware, SecurityHeadersMiddleware
from garmin_routes.api.settings import Settings
from garmin_routes.learning.advisor import GateAdvisor

logger = logging.getLogger(__name__)

MISSING_FRONTEND_HTML = (
    "<!doctype html><meta charset='utf-8'><title>garmin-routes</title>"
    "<body style='font-family:sans-serif;max-width:40rem;margin:3rem auto;padding:0 1rem'>"
    "<h1>Webové rozhraní není sestavené</h1>"
    "<p>Server běží, ale chybí složka <code>web/dist</code>. V PowerShellu spusť:</p>"
    "<pre>cd web\nnpm install\nnpm run build\ncd ..</pre>"
    "<p>Pak server restartuj (Ctrl+C a znovu <code>uv run garmin-routes-web</code>).</p></body>"
)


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


def _default_gate(settings: Settings) -> Gate | None:
    """The AI gate client, or None without an address (and always in public mode)."""
    if settings.public or not settings.ai_gate_url.strip():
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
        docs_url=None if resolved_settings.public else "/docs",
        redoc_url=None if resolved_settings.public else "/redoc",
        openapi_url=None if resolved_settings.public else "/openapi.json",
    )
    app.state.settings = resolved_settings
    app.state.job_runner = resolved_runner
    app.state.data_builder = resolved_builder
    app.state.analysis_runner = resolved_analysis
    gate = ai_gate if ai_gate is not None else _default_gate(resolved_settings)
    if resolved_settings.public:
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
    if resolved_settings.public and not resolved_settings.contact:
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

    trusted = _trusted_hosts(resolved_settings)
    if trusted is not None:
        app.add_middleware(TrustedHostMiddleware, allowed_hosts=trusted)

    if resolved_settings.public:
        assert resolved_settings.public_password is not None
        app.add_middleware(
            BasicAuthMiddleware,
            username=resolved_settings.public_user,
            password=resolved_settings.public_password,
        )
        app.add_middleware(SecurityHeadersMiddleware)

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
            status="ok",
            public=resolved_settings.public,
            llm=app.state.note_advisor is not None,
            ai_review=app.state.route_reviewer is not None,
            # Never in public mode: strangers would spend the owner's free quota.
            carto_key=(
                resolved_settings.carto_key.get_secret_value()
                if resolved_settings.carto_key and not resolved_settings.public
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

    web_dist = resolved_settings.resolve_web_dist_dir()
    if web_dist is not None:
        app.mount("/", SPAStaticFiles(directory=web_dist, html=True), name="spa")
    else:
        logger.warning("Frontend is not built (web/dist is missing); run: cd web; npm run build")

        @app.get("/", include_in_schema=False)
        def frontend_missing() -> HTMLResponse:
            return HTMLResponse(MISSING_FRONTEND_HTML, status_code=503)

    return app


def _trusted_hosts(settings: Settings) -> list[str] | None:
    """Host names the private app answers to, or None for no check (public mode, any address)."""
    if settings.public or "*" in settings.allowed_hosts or settings.host in ("0.0.0.0", "::"):
        return None
    hosts = list(settings.allowed_hosts)
    if settings.host not in hosts:
        hosts.append(settings.host)
    return hosts

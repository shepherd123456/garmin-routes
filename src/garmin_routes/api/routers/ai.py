"""AI review of planned loops and the state of the AI gate (spending included)."""

from __future__ import annotations

import json
from datetime import UTC, datetime
from typing import Annotated, Any

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import JSONResponse

from garmin_routes.ai.gate import (
    Gate,
    GateFailed,
    GateUnavailable,
    available_models,
    summarize_economy,
)
from garmin_routes.ai.history import rated_runs
from garmin_routes.ai.review import ReviewError, RouteReviewer, load_review
from garmin_routes.api.ai_schemas import (
    AiStatusOut,
    ReviewRequest,
    RouteReviewOut,
    SpendingOut,
)
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import read_routes_geojson, resolve_job_dir
from garmin_routes.learning.store import LearningStore

router = APIRouter(prefix="/api", tags=["ai"])

MSG_AI_OFF = "AI hodnocení je vypnuté (chybí adresa AI brány, nebo běží veřejný režim)."


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def _gate(request: Request) -> Gate | None:
    return getattr(request.app.state, "ai_gate", None)


def _reviewer(request: Request) -> RouteReviewer:
    reviewer = getattr(request.app.state, "route_reviewer", None)
    if reviewer is None:
        raise HTTPException(status_code=status.HTTP_503_SERVICE_UNAVAILABLE, detail=MSG_AI_OFF)
    return reviewer


@router.get("/ai/status", response_model=AiStatusOut, operation_id="ai_status")
def ai_status(request: Request) -> AiStatusOut:
    """Whether the gate answers, how many models can answer now and what this app spent."""
    gate = _gate(request)
    if gate is None:
        return AiStatusOut(configured=False)
    health = gate.health()
    economy = gate.economy(days=7) if health is not None else None
    today, week = summarize_economy(economy, datetime.now(UTC).date().isoformat())
    paid = (economy or {}).get("paid") or {}
    month_left = paid.get("month_left")
    return AiStatusOut(
        configured=True,
        reachable=health is not None,
        models_available=available_models(health),
        allow_paid=gate.allow_paid,
        today=SpendingOut.from_spending(today),
        week=SpendingOut.from_spending(week),
        paid_month_left_usd=float(month_left) if isinstance(month_left, int | float) else None,
    )


def _review_out(job_id: str, review: dict[str, Any]) -> RouteReviewOut:
    return RouteReviewOut(job_id=job_id, **review)


@router.get(
    "/jobs/{job_id}/review",
    response_model=RouteReviewOut | None,
    operation_id="get_route_review",
)
def get_route_review(
    job_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> RouteReviewOut | None:
    """The stored AI review of the job's loops, or null when there is none yet."""
    job_dir = resolve_job_dir(settings.jobs_dir, job_id)
    review = load_review(job_dir)
    return _review_out(job_id, {**review, "cached": True}) if review else None


@router.post(
    "/jobs/{job_id}/review",
    response_model=RouteReviewOut,
    operation_id="review_routes",
)
def review_routes(
    job_id: str,
    body: ReviewRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    reviewer: Annotated[RouteReviewer, Depends(_reviewer)],
) -> RouteReviewOut | JSONResponse:
    """Ask a language model (through the AI gate) which loop to run; answers are stored."""
    job_dir = resolve_job_dir(settings.jobs_dir, job_id)
    geojson = read_routes_geojson(job_dir)
    routes = [
        feature.properties.model_dump()
        for feature in geojson.features
        if getattr(feature.properties, "kind", None) != "start"
    ]
    if not routes:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Úloha nemá trasy.")
    try:
        job_request = json.loads((job_dir / "request.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        job_request = {}
    try:
        history = rated_runs(LearningStore(settings.learning_db_path))
        review = reviewer.review(job_dir, routes, job_request, fresh=body.fresh, history=history)
    except GateUnavailable as exc:
        headers = (
            {"Retry-After": str(round(exc.retry_after_s))}
            if exc.retry_after_s is not None
            else None
        )
        return JSONResponse(
            {"detail": exc.message, "retry_after_s": exc.retry_after_s},
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            headers=headers,
        )
    except (GateFailed, ReviewError) as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Hodnocení se nepodařilo. {exc}",
        ) from exc
    return _review_out(job_id, review)

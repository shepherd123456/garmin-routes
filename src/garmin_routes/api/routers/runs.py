"""Upload a finished run, follow its analysis and review the detected events."""

from __future__ import annotations

import shutil
import uuid
from pathlib import Path
from typing import Annotated

from fastapi import (
    APIRouter,
    Depends,
    File,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)
from fastapi.responses import JSONResponse

from garmin_routes.ai.gate import GateError, GateFailed, GateUnavailable
from garmin_routes.ai.run_review import (
    RunNotReadyError,
    RunReviewer,
    RunReviewError,
    load_run_review,
)
from garmin_routes.api.routers.jobs import get_settings
from garmin_routes.api.run_schemas import (
    ConfirmRunRequest,
    EventUpdate,
    MarkRequest,
    RatingRequest,
    RouteCandidateOut,
    RunCreatedResponse,
    RunDetail,
    RunReviewOut,
    RunReviewRequest,
    RunSummary,
    SuggestionOut,
    SuggestRequest,
)
from garmin_routes.api.runner_protocol import RunAnalysisRunner
from garmin_routes.api.schemas import JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import find_route_gpx, read_status, validate_safe_id, write_status
from garmin_routes.learning.advisor import AdvisorError, PlaceFacts
from garmin_routes.learning.analysis import line_geojson
from garmin_routes.learning.importer import MAX_FILE_BYTES, load_trace
from garmin_routes.learning.matching_plan import rank_candidates
from garmin_routes.learning.models import AnalysisError
from garmin_routes.learning.registry import RouteNotFoundError, RouteRegistry
from garmin_routes.learning.store import (
    EventNotFoundError,
    LearningStore,
    MarkError,
    RunAlreadyConfirmedError,
    RunNotFoundError,
)

_CHUNK = 1024 * 1024


def require_private(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Run data is personal: in public mode every /api/runs endpoint answers 403."""
    if settings.public_mode:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Tato funkce je ve veřejném režimu vypnutá.",
        )


router = APIRouter(prefix="/api/runs", tags=["runs"], dependencies=[Depends(require_private)])


def get_store(settings: Annotated[Settings, Depends(get_settings)]) -> LearningStore:
    return LearningStore(settings.learning_db_path)


def get_analysis_runner(request: Request) -> RunAnalysisRunner:
    runner = getattr(request.app.state, "analysis_runner", None)
    if runner is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Analýza záznamů není nastavená.",
        )
    return runner


def _run_id(value: str) -> str:
    return validate_safe_id(value, kind="run_id")


def _not_found() -> HTTPException:
    return HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Běh nebyl nalezen.")


@router.post(
    "",
    response_model=RunCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="create_run",
)
async def create_run(
    file: Annotated[UploadFile, File()],
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[LearningStore, Depends(get_store)],
) -> RunCreatedResponse:
    """Store the uploaded activity and propose which planned route it might match.

    This does not start the analysis yet: call POST /{run_id}/confirm with the chosen
    route_id (or null for "no plan") once the candidates have been reviewed.
    """
    chunks: list[bytes] = []
    size = 0
    while chunk := await file.read(_CHUNK):
        size += len(chunk)
        if size > MAX_FILE_BYTES:
            raise HTTPException(
                status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
                detail="Soubor je větší než 20 MB.",
            )
        chunks.append(chunk)
    if size == 0:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail="Soubor je prázdný.")
    data = b"".join(chunks)
    filename = Path(file.filename or "aktivita").name[:200]

    try:
        trace = load_trace(data, filename)
    except AnalysisError as exc:
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc

    registry = RouteRegistry(store)
    registry.sync_from_jobs(settings.jobs_dir)
    candidates = rank_candidates(trace, registry.list_routes(), settings.jobs_dir)

    run_id = uuid.uuid4().hex[:12]
    run_dir = settings.runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "activity.bin").write_bytes(data)
    store.create_run(filename, None, run_id=run_id, state="pending_confirmation")
    write_status(
        run_dir,
        JobStatus(
            state="queued",
            phase="pending_confirmation",
            progress=0.0,
            message="Čekám, než vyberete, ke které trase záznam patří…",
        ),
    )
    return RunCreatedResponse(
        run_id=run_id,
        candidates=[
            RouteCandidateOut(
                route_id=c.route_id,
                code=c.code,
                title=c.title,
                score=c.score,
                suggested=c.suggested,
            )
            for c in candidates
        ],
        actual=line_geojson(list(zip(trace.lon.tolist(), trace.lat.tolist(), strict=True))),
    )


@router.post(
    "/{run_id}/confirm",
    response_model=RunCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="confirm_run",
)
def confirm_run(
    run_id: str,
    body: ConfirmRunRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[LearningStore, Depends(get_store)],
    runner: Annotated[RunAnalysisRunner, Depends(get_analysis_runner)],
) -> RunCreatedResponse:
    """Attach the chosen route (or none) to a pending run and start its analysis."""
    run_id = _run_id(run_id)
    route_id = body.route_id
    if route_id:
        validate_safe_id(route_id, kind="route_id")
        try:
            find_route_gpx(settings.jobs_dir, route_id)
        except HTTPException as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Plánovaná trasa nebyla nalezena.",
            ) from exc
    try:
        filename = store.confirm_run(run_id, route_id)
    except RunNotFoundError as exc:
        raise _not_found() from exc
    except RunAlreadyConfirmedError as exc:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tento záznam už byl potvrzen.",
        ) from exc

    run_dir = settings.runs_dir / run_id
    write_status(
        run_dir,
        JobStatus(state="queued", phase="queued", progress=0.0, message="Čeká na zpracování…"),
    )
    runner.submit_analysis(run_id, run_dir, filename, route_id)
    return RunCreatedResponse(run_id=run_id)


@router.post(
    "/{run_id}/reanalyse",
    response_model=RunCreatedResponse,
    status_code=status.HTTP_202_ACCEPTED,
    operation_id="reanalyse_run",
)
def reanalyse_run(
    run_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[LearningStore, Depends(get_store)],
    runner: Annotated[RunAnalysisRunner, Depends(get_analysis_runner)],
) -> RunCreatedResponse:
    """Analyse a finished (or failed) run again, e.g. after a fix of the analysis.

    The runner's answers move to the new events at the same places (LearningStore.save_analysis).
    """
    run_id = _run_id(run_id)
    try:
        run = store.get_run(run_id)
    except RunNotFoundError as exc:
        raise _not_found() from exc
    run_dir = settings.runs_dir / run_id
    if run["state"] not in ("done", "error") or not (run_dir / "activity.bin").is_file():
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Tento záznam teď přepočítat nejde.",
        )
    store.set_state(run_id, "queued")
    write_status(
        run_dir,
        JobStatus(state="queued", phase="queued", progress=0.0, message="Čeká na zpracování…"),
    )
    runner.submit_analysis(run_id, run_dir, run["filename"], run.get("route_id"))
    return RunCreatedResponse(run_id=run_id)


@router.post("/{run_id}/learn", response_model=RunDetail, operation_id="learn_run")
def learn_run(
    run_id: str,
    store: Annotated[LearningStore, Depends(get_store)],
) -> RunDetail:
    """Mark the run's confirmed events as saved; promotes its route to "learned"."""
    run_id = _run_id(run_id)
    try:
        run = store.get_run(run_id)
    except RunNotFoundError as exc:
        raise _not_found() from exc
    if run["state"] != "done":
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Analýza záznamu ještě neskončila.",
        )
    route_id = run.get("route_id")
    if route_id:
        try:
            RouteRegistry(store).set_status(route_id, "learned")
        except RouteNotFoundError:
            pass  # the route predates the registry or was removed; nothing to update
    return RunDetail(**run)


@router.put("/{run_id}/rating", response_model=RunDetail, operation_id="rate_run")
def rate_run(
    run_id: str,
    body: RatingRequest,
    store: Annotated[LearningStore, Depends(get_store)],
) -> RunDetail:
    """The runner's stars for the whole run (None takes them back); a weak planning hint."""
    run_id = _run_id(run_id)
    try:
        store.set_rating(run_id, body.rating)
        return RunDetail(**store.get_run(run_id))
    except RunNotFoundError as exc:
        raise _not_found() from exc


@router.post(
    "/{run_id}/marks",
    response_model=RunDetail,
    status_code=status.HTTP_201_CREATED,
    operation_id="mark_run_place",
)
def mark_place(
    run_id: str,
    body: MarkRequest,
    store: Annotated[LearningStore, Depends(get_store)],
) -> RunDetail:
    """The runner marks a place of the run as liked or unpleasant (snapped to the run)."""
    run_id = _run_id(run_id)
    try:
        store.add_mark(run_id, body.lat, body.lon, body.label)
        return RunDetail(**store.get_run(run_id))
    except RunNotFoundError as exc:
        raise _not_found() from exc
    except MarkError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc


@router.delete(
    "/{run_id}/marks/{event_id}", response_model=RunDetail, operation_id="delete_run_mark"
)
def delete_mark(
    run_id: str,
    event_id: int,
    store: Annotated[LearningStore, Depends(get_store)],
) -> RunDetail:
    """Take back a place the runner marked; detected events stay."""
    run_id = _run_id(run_id)
    try:
        store.delete_mark(run_id, event_id)
        return RunDetail(**store.get_run(run_id))
    except RunNotFoundError as exc:
        raise _not_found() from exc
    except EventNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Značka nebyla nalezena."
        ) from exc


@router.get("", response_model=list[RunSummary], operation_id="list_runs")
def list_runs(store: Annotated[LearningStore, Depends(get_store)]) -> list[RunSummary]:
    return [RunSummary(**row) for row in store.list_runs()]


@router.get("/{run_id}", response_model=RunDetail, operation_id="get_run")
def get_run(run_id: str, store: Annotated[LearningStore, Depends(get_store)]) -> RunDetail:
    try:
        return RunDetail(**store.get_run(_run_id(run_id)))
    except RunNotFoundError as exc:
        raise _not_found() from exc


@router.get("/{run_id}/status", response_model=JobStatus, operation_id="get_run_status")
def get_run_status(
    run_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[LearningStore, Depends(get_store)],
) -> JobStatus:
    run_id = _run_id(run_id)
    try:
        run = store.get_run(run_id)
    except RunNotFoundError as exc:
        raise _not_found() from exc
    if run["state"] in ("done", "error"):
        message = run["error"] or ("Hotovo" if run["state"] == "done" else "Chyba")
        return JobStatus(
            state=run["state"],
            phase=run["state"],
            progress=1.0 if run["state"] == "done" else 0.0,
            message=message,
            error=run["error"],
        )
    return read_status(settings.runs_dir / run_id)


@router.patch(
    "/{run_id}/events/{event_id}", response_model=RunDetail, operation_id="update_run_event"
)
def update_event(
    run_id: str,
    event_id: int,
    body: EventUpdate,
    store: Annotated[LearningStore, Depends(get_store)],
) -> RunDetail:
    run_id = _run_id(run_id)
    try:
        store.update_event(
            run_id,
            event_id,
            label=body.label,
            permanence=body.permanence,
            confirmed=body.confirmed,
            note=body.note,
        )
        return RunDetail(**store.get_run(run_id))
    except (RunNotFoundError, EventNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Událost nebyla nalezena."
        ) from exc


@router.post(
    "/{run_id}/events/{event_id}/suggest",
    response_model=SuggestionOut,
    operation_id="suggest_event_answer",
)
def suggest_event_answer(
    run_id: str,
    event_id: int,
    body: SuggestRequest,
    request: Request,
    store: Annotated[LearningStore, Depends(get_store)],
) -> SuggestionOut:
    """Ask the language model how to file the runner's own note; nothing is saved here."""
    advisor = getattr(request.app.state, "note_advisor", None)
    if advisor is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="Jazykový model není nastavený.",
        )
    run_id = _run_id(run_id)
    try:
        events = store.get_run(run_id)["events"]
    except RunNotFoundError as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Záznam nebyl nalezen."
        ) from exc
    event = next((item for item in events if item["id"] == event_id), None)
    if event is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Událost nebyla nalezena."
        )
    facts = PlaceFacts(
        kind=event["kind"],
        duration_s=event["magnitude"] if event["kind"] == "stop" else None,
        context=event.get("context"),
    )
    try:
        suggestion = advisor.suggest(body.note, facts)
    except AdvisorError as exc:
        # The gate says why in plain Czech (down, busy, ...); keep that for the runner.
        cause = exc.__cause__
        reason = f" {cause.message}" if isinstance(cause, GateError) else ""
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=f"Návrh se nepodařilo získat.{reason}",
        ) from exc
    return SuggestionOut(
        label=suggestion.label,  # type: ignore[arg-type]
        permanence=suggestion.permanence,  # type: ignore[arg-type]
        summary=suggestion.summary,
    )


@router.delete("/{run_id}", status_code=status.HTTP_204_NO_CONTENT, operation_id="delete_run")
def delete_run(
    run_id: str,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[LearningStore, Depends(get_store)],
) -> Response:
    run_id = _run_id(run_id)
    try:
        store.delete_run(run_id)
    except RunNotFoundError as exc:
        raise _not_found() from exc
    shutil.rmtree(settings.runs_dir / run_id, ignore_errors=True)
    return Response(status_code=status.HTTP_204_NO_CONTENT)


def _run_reviewer(request: Request) -> RunReviewer:
    reviewer = getattr(request.app.state, "run_reviewer", None)
    if reviewer is None:
        raise HTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail="AI shrnutí je vypnuté (chybí adresa AI brány).",
        )
    return reviewer


@router.get(
    "/{run_id}/review", response_model=RunReviewOut | None, operation_id="get_run_review"
)
def get_run_review(
    run_id: str, settings: Annotated[Settings, Depends(get_settings)]
) -> RunReviewOut | None:
    """The stored AI debrief of a run, or null when there is none yet."""
    run_id = _run_id(run_id)
    review = load_run_review(settings.runs_dir / run_id)
    return RunReviewOut(run_id=run_id, **{**review, "cached": True}) if review else None


@router.post("/{run_id}/review", response_model=RunReviewOut, operation_id="review_run")
def review_run(
    run_id: str,
    body: RunReviewRequest,
    settings: Annotated[Settings, Depends(get_settings)],
    store: Annotated[LearningStore, Depends(get_store)],
    reviewer: Annotated[RunReviewer, Depends(_run_reviewer)],
) -> RunReviewOut | JSONResponse:
    """Ask a language model (through the AI gate) to debrief the run against its plan."""
    run_id = _run_id(run_id)
    try:
        run = store.get_run(run_id)
    except RunNotFoundError as exc:
        raise _not_found() from exc
    plan = None
    if run.get("route_id"):
        try:
            route = RouteRegistry(store).get_route(run["route_id"])
            plan = {"profile": route.profile, "length_km": route.length_km}
        except RouteNotFoundError:
            plan = None
    try:
        review = reviewer.review(settings.runs_dir / run_id, run, plan, fresh=body.fresh)
    except RunNotReadyError as exc:
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except RunReviewError as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Shrnutí se nepodařilo. {exc}"
        ) from exc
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
    except GateFailed as exc:
        raise HTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY, detail=f"Shrnutí se nepodařilo. {exc}"
        ) from exc
    return RunReviewOut(run_id=run_id, **review)

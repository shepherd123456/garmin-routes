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
    Form,
    HTTPException,
    Request,
    Response,
    UploadFile,
    status,
)

from garmin_routes.api.routers.jobs import get_settings
from garmin_routes.api.run_schemas import (
    EventUpdate,
    RunCreatedResponse,
    RunDetail,
    RunSummary,
)
from garmin_routes.api.runner_protocol import RunAnalysisRunner
from garmin_routes.api.schemas import JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import find_route_gpx, read_status, validate_safe_id, write_status
from garmin_routes.learning.importer import MAX_FILE_BYTES
from garmin_routes.learning.store import EventNotFoundError, LearningStore, RunNotFoundError

_CHUNK = 1024 * 1024


def require_private(settings: Annotated[Settings, Depends(get_settings)]) -> None:
    """Run data is personal: in public mode every /api/runs endpoint answers 403."""
    if settings.public:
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
    runner: Annotated[RunAnalysisRunner, Depends(get_analysis_runner)],
    route_id: Annotated[str | None, Form()] = None,
) -> RunCreatedResponse:
    """Store the uploaded activity locally and schedule its analysis."""
    if route_id:
        validate_safe_id(route_id, kind="route_id")
        try:
            find_route_gpx(settings.jobs_dir, route_id)
        except HTTPException as exc:
            raise HTTPException(
                status_code=status.HTTP_404_NOT_FOUND,
                detail="Plánovaná trasa nebyla nalezena.",
            ) from exc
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

    filename = Path(file.filename or "aktivita").name[:200]
    run_id = uuid.uuid4().hex[:12]
    run_dir = settings.runs_dir / run_id
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "activity.bin").write_bytes(b"".join(chunks))
    store.create_run(filename, route_id or None, run_id=run_id)
    write_status(
        run_dir,
        JobStatus(state="queued", phase="queued", progress=0.0, message="Čeká na zpracování…"),
    )
    runner.submit_analysis(run_id, run_dir, filename, route_id or None)
    return RunCreatedResponse(run_id=run_id)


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
        message = "Hotovo" if run["state"] == "done" else (run["error"] or "Chyba")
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
        )
        return RunDetail(**store.get_run(run_id))
    except (RunNotFoundError, EventNotFoundError) as exc:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Událost nebyla nalezena."
        ) from exc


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

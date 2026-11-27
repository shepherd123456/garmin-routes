"""What the app learned from earlier runs: list it, switch items off, delete them."""

from __future__ import annotations

from typing import Annotated, Literal

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from pydantic import BaseModel

from garmin_routes.api.routers.runs import require_private
from garmin_routes.api.settings import Settings
from garmin_routes.learning.learned_items import LearnedItem, find_learned_item, list_learned_items
from garmin_routes.learning.report import build_report
from garmin_routes.learning.store import LearningStore

LearnedKind = Literal["stop", "blocked", "junction", "unpleasant", "liked"]


class LearnedItemOut(BaseModel):
    """One learned item as the "Co se naučilo" page shows it."""

    id: str
    kind: LearnedKind
    label: str | None = None
    lat: float
    lon: float
    strength: float
    runs: int
    last_seen: str | None = None
    disabled: bool = False
    seconds: float | None = None
    multiplier: float | None = None
    context: str | None = None
    events_count: int = 0


class LearningReportOut(BaseModel):
    """What the app learned, in sentences: what it avoids, what it prefers, what to do next."""

    level: Literal["none", "early", "good"]
    runs: int
    headline: str
    avoid: list[str]
    prefer: list[str]
    switched_off: int
    next_step: str


class LearnedItemUpdate(BaseModel):
    enabled: bool


router = APIRouter(prefix="/api/learned", tags=["learned"], dependencies=[Depends(require_private)])


def get_settings(request: Request) -> Settings:
    return request.app.state.settings


def get_store(settings: Annotated[Settings, Depends(get_settings)]) -> LearningStore:
    return LearningStore(settings.learning_db_path)


def _out(item: LearnedItem) -> LearnedItemOut:
    return LearnedItemOut(
        id=item.id,
        kind=item.kind,  # type: ignore[arg-type]
        label=item.label,
        lat=item.lat,
        lon=item.lon,
        strength=item.strength,
        runs=item.runs,
        last_seen=item.last_seen,
        disabled=item.disabled,
        seconds=item.seconds,
        multiplier=item.multiplier,
        context=item.context,
        events_count=len(item.event_ids),
    )


def _find(store: LearningStore, item_id: str) -> LearnedItem:
    item = find_learned_item(store, item_id)
    if item is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND, detail="Tento poznatek už neexistuje."
        )
    return item


@router.get("/report", response_model=LearningReportOut, operation_id="learning_report")
def learning_report(store: Annotated[LearningStore, Depends(get_store)]) -> LearningReportOut:
    report = build_report(store)
    return LearningReportOut(
        level=report.level,  # type: ignore[arg-type]
        runs=report.runs,
        headline=report.headline,
        avoid=report.avoid,
        prefer=report.prefer,
        switched_off=report.switched_off,
        next_step=report.next_step,
    )


@router.get("", response_model=list[LearnedItemOut], operation_id="list_learned")
def list_learned(store: Annotated[LearningStore, Depends(get_store)]) -> list[LearnedItemOut]:
    return [_out(item) for item in list_learned_items(store)]


@router.patch("/{item_id}", response_model=LearnedItemOut, operation_id="update_learned")
def update_learned(
    item_id: str,
    body: LearnedItemUpdate,
    store: Annotated[LearningStore, Depends(get_store)],
) -> LearnedItemOut:
    """Switch one learned item off (the planner ignores it) or on again."""
    item = _find(store, item_id)
    store.set_events_disabled(item.event_ids, not body.enabled)
    return _out(_find(store, item_id))


@router.delete(
    "/{item_id}", status_code=status.HTTP_204_NO_CONTENT, operation_id="delete_learned"
)
def delete_learned(
    item_id: str,
    store: Annotated[LearningStore, Depends(get_store)],
) -> Response:
    """Delete the events behind one learned item for good."""
    item = _find(store, item_id)
    store.delete_events(item.event_ids)
    return Response(status_code=status.HTTP_204_NO_CONTENT)

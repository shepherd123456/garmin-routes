"""Pydantic models of the /api/runs endpoints."""

from __future__ import annotations

from typing import Any, Literal

from pydantic import BaseModel, Field, model_validator

RelabelName = Literal[
    "traffic_light",
    "level_crossing",
    "confusing_junction",
    "blocked",
    "unpleasant",
    "liked",
    "ignore",
]
PermanenceName = Literal["permanent", "occasional"]


class RouteCandidateOut(BaseModel):
    route_id: str
    code: str
    title: str
    score: float
    suggested: bool


class RunCreatedResponse(BaseModel):
    run_id: str
    candidates: list[RouteCandidateOut] = []
    # The recorded track as a GeoJSON LineString feature, so the wizard can draw it next to the
    # proposed plan before the analysis starts. Only the upload answer carries it.
    actual: dict[str, Any] | None = None


class ConfirmRunRequest(BaseModel):
    route_id: str | None = None


class RunSummary(BaseModel):
    id: str
    created_at: str
    filename: str
    route_id: str | None = None
    state: str
    error: str | None = None
    started_at: str | None = None
    duration_s: float | None = None
    distance_km: float | None = None
    events_count: int = 0
    # The runner's stars (1-5); a weak preference for the edges of this run.
    rating: int | None = None


class EventOut(BaseModel):
    id: int
    kind: str
    lat: float
    lon: float
    u: int | None = None
    v: int | None = None
    way_id: int | None = None
    t_s: float
    magnitude: float
    context: str | None = None
    extra: dict[str, Any] = {}
    confirmed: bool = False
    label: str | None = None
    permanence: str | None = None


class RunDetail(RunSummary):
    metrics: dict[str, Any] | None = None
    events: list[EventOut] = []
    plan: dict[str, Any] | None = None
    actual: dict[str, Any] | None = None
    matched: dict[str, Any] | None = None
    # The analysis knows the edges of the run, so places can be marked on its map.
    can_mark: bool = False


class MarkRequest(BaseModel):
    lat: float = Field(ge=-90.0, le=90.0)
    lon: float = Field(ge=-180.0, le=180.0)
    label: Literal["liked", "unpleasant"]


class RatingRequest(BaseModel):
    rating: int | None = Field(default=None, ge=1, le=5)


class SuggestRequest(BaseModel):
    note: str = Field(min_length=1, max_length=200)


class SuggestionOut(BaseModel):
    label: RelabelName
    permanence: PermanenceName | None = None
    summary: str


class EventUpdate(BaseModel):
    label: RelabelName | None = None
    permanence: PermanenceName | None = None
    confirmed: bool | None = None
    # The runner's own words when none of the answers fit; kept with the event, never learned.
    note: str | None = Field(default=None, max_length=200)

    @model_validator(mode="after")
    def _at_least_one(self) -> EventUpdate:
        if (
            self.label is None
            and self.permanence is None
            and self.confirmed is None
            and self.note is None
        ):
            raise ValueError("Zadej štítek, trvalost nebo potvrzení.")
        return self


class RunReviewRequest(BaseModel):
    # Ask again (another model) even when nothing about the run changed.
    fresh: bool = False


class RunReviewOut(BaseModel):
    run_id: str
    summary: str
    went_well: list[str] = []
    next_time: list[str] = []
    plan_fit: str = ""
    model: str
    provider: str
    created_at: str
    cached: bool = False

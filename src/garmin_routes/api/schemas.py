"""Pydantic v2 request and response schemas for the API."""
from __future__ import annotations

from datetime import datetime
from typing import Literal

from app_kit.web import Health
from pydantic import BaseModel, ConfigDict, Field, model_validator

ProfileName = Literal["nature", "mixed", "far"]
Terrain = Literal["any", "flat", "hilly"]
JobState = Literal["queued", "running", "done", "error"]
TileCacheState = Literal["missing", "ready", "building", "error"]


class HealthResponse(Health):
    """The shared answer of /api/health (status, app, version) with the fields the web app reads.

    A subclass instead of app_kit's health_router: its `extra` fields would be missing in the API
    schema the web types come from, and an unset carto_key would be left out instead of null.
    """

    model_config = ConfigDict(extra="ignore")
    # Lets the web app hide what public mode switches off.
    public: bool = False
    # The AI gate is configured, so own notes can be turned into a suggested answer.
    llm: bool = False
    # ... and planned loops can get an AI review.
    ai_review: bool = False
    # The CARTO basemap key; the browser puts it on the tile URLs (None: no CARTO layer).
    carto_key: str | None = None


class GeocodeRequest(BaseModel):
    query: str = Field(..., min_length=1, max_length=200)
    country: str | None = Field(default=None, max_length=10)

    @model_validator(mode="after")
    def _strip_fields(self) -> GeocodeRequest:
        self.query = self.query.strip()
        if not self.query:
            raise ValueError("query must not be empty")
        if self.country is not None:
            stripped = self.country.strip().lower()
            self.country = stripped or None
        return self


class GeocodeCandidate(BaseModel):
    label: str
    lat: float
    lon: float
    country_code: str | None = None
    approximate: bool = False
    """Found only by a looser query: a street or a town, not the address as typed."""


class StartPoint(BaseModel):
    lat: float = Field(..., ge=-90.0, le=90.0)
    lon: float = Field(..., ge=-180.0, le=180.0)
    label: str = Field(..., min_length=1, max_length=200)
    country_code: str | None = Field(default=None, max_length=10)


class JobCreateRequest(BaseModel):
    start: StartPoint
    min_km: float = Field(default=10.0, ge=3.0, le=50.0)
    max_km: float = Field(default=15.0, ge=3.0, le=50.0)
    steps: int = Field(default=3, ge=1, le=5)
    profiles: list[ProfileName] = Field(
        default_factory=lambda: ["nature", "mixed", "far"],
        min_length=1,
    )
    variants: int = Field(default=2, ge=1, le=3)
    tolerance: float = Field(default=0.07, gt=0.0, le=0.5)
    min_reach_ratio: float = Field(default=0.12, ge=0.0, le=1.0)
    radius_m: int | None = Field(default=None, ge=500, le=50000)
    min_path_width_m: float = Field(default=0.0, ge=0.0, le=6.0)
    avoid_soft_surfaces: bool = False
    straightness: int = Field(default=1, ge=0, le=3)
    # Use what earlier runs taught the planner (stops, blockages, liked and unpleasant stretches).
    use_learning: bool = True
    # Name the turns and the expected waits at known trouble spots as waypoints in the GPX.
    hints: bool = True
    # Prefer flat or hilly loops (by SRTM climbing per km); "any" leaves the ranking alone.
    terrain: Terrain = "any"

    @model_validator(mode="after")
    def _validate_ranges(self) -> JobCreateRequest:
        if self.max_km < self.min_km:
            raise ValueError("max_km must be greater than or equal to min_km")
        deduped: list[ProfileName] = []
        for profile in self.profiles:
            if profile not in deduped:
                deduped.append(profile)
        self.profiles = deduped
        return self


class JobCreatedResponse(BaseModel):
    job_id: str


class JobStatus(BaseModel):
    state: JobState
    phase: str
    progress: float = Field(..., ge=0.0, le=1.0)
    message: str
    error: str | None = None


class SteepStretch(BaseModel):
    """The steepest way up on the route."""

    from_km: float
    to_km: float
    grade_pct: float


class ElevationProfile(BaseModel):
    # Heights in metres at evenly spaced places from the start to the end, both included.
    heights_m: list[float] = Field(..., min_length=2)
    # None on a route without a slope worth naming.
    steepest: SteepStretch | None = None


class SurfaceStretch(BaseModel):
    """A stretch on one kind of surface; the stretches follow each other without gaps."""

    from_km: float
    to_km: float
    unpaved: bool


class RouteFeatureProperties(BaseModel):
    id: str
    profile: ProfileName
    length_km: float
    green_pct: float
    unpaved_pct: float
    max_dist_km: float
    overlap_pct: float
    hotspots_used: int
    narrowest_m: float | None = None
    width_estimated_pct: float | None = None
    turns_per_km: float | None = None
    sharp_turns_per_km: float | None = None
    # Small loops left in the route; 0 unless no loop without them was found (None: older jobs).
    small_loops: int | None = None
    # The planner's best loop of its profile (None in jobs made before the planner said so).
    recommended: bool | None = None
    code: str | None = None
    title: str | None = None
    landmarks: list[str] = []
    gpx_filename: str | None = None
    expected_stop_s: float | None = None
    learned_items_used: int | None = None
    # Total climbing and descending in metres (SRTM); None when the elevation is unknown.
    ascent_m: float | None = None
    descent_m: float | None = None
    # None when the elevation is unknown and in jobs made before the profile existed.
    elevation: ElevationProfile | None = None
    # None when the ways of the loop are not known, and in older jobs.
    surfaces: list[SurfaceStretch] | None = None
    # A few Czech sentences about the run, put together by code. It may name places, so it never
    # goes to a language model (ai/review.py picks its facts one by one).
    story: str | None = None
    # The neighbouring country the loop runs into (ISO 3166-1 alpha-2, "?" when not known).
    crosses_border: str | None = None


class StartFeatureProperties(BaseModel):
    kind: Literal["start"] = "start"
    label: str


class LineStringGeometry(BaseModel):
    type: Literal["LineString"] = "LineString"
    coordinates: list[list[float]]


class PointGeometry(BaseModel):
    type: Literal["Point"] = "Point"
    coordinates: list[float]


class RouteFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    geometry: LineStringGeometry
    properties: RouteFeatureProperties


class StartFeature(BaseModel):
    type: Literal["Feature"] = "Feature"
    geometry: PointGeometry
    properties: StartFeatureProperties


class RoutesGeoJson(BaseModel):
    type: Literal["FeatureCollection"] = "FeatureCollection"
    features: list[RouteFeature | StartFeature]
    # The minimum path width the job asked for (None for older jobs and for "any width").
    min_path_width_m: float | None = None
    # What the runner should know about the whole job, in Czech (why no loop crosses the border).
    warnings: list[str] | None = None


class TileCacheStatus(BaseModel):
    country: str
    exists: bool
    size_bytes: int = Field(..., ge=0)
    built_at: datetime | None = None
    state: TileCacheState
    message: str | None = None


class DataStatusResponse(BaseModel):
    countries: list[TileCacheStatus]


class DataBuildRequest(BaseModel):
    country: str = Field(..., min_length=1, max_length=100)


class DataBuildResponse(BaseModel):
    country: str
    state: TileCacheState
    started: bool
    message: str

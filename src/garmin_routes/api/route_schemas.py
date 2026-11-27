"""Pydantic schemas for the /api/routes registry endpoints."""
from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field

RouteStatus = Literal["proposed", "chosen", "ran", "learned"]


class RouteSummary(BaseModel):
    route_id: str
    code: str
    title: str
    user_title: str | None = None
    display_title: str
    landmarks: list[str] = []
    job_id: str
    profile: str
    length_km: float
    start_label: str | None = None
    start_lat: float | None = None
    start_lon: float | None = None
    created_at: str
    status: RouteStatus
    chosen_at: str | None = None
    gpx_filename: str | None = None
    gpx_url: str | None = None
    gpx_available: bool = False


class RouteUpdate(BaseModel):
    user_title: str | None = Field(default=None, max_length=200)


class ChooseResponse(BaseModel):
    route: RouteSummary
    gpx_url: str | None = None

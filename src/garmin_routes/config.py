"""Configuration constants and routing modes."""
from __future__ import annotations

import os
from enum import StrEnum


class RouteMode(StrEnum):
    """Supported route optimization strategies."""

    QUIET = "quiet"
    SHORTEST = "shortest"


DEFAULT_START = "Horní náměstí, Olomouc"

PRESETS: dict[str, list[str]] = {
    "centrum": [
        "Dolní náměstí, Olomouc",
        "Katedrála svatého Václava, Olomouc",
        "Bezručovy sady, Olomouc",
        "Smetanovy sady, Olomouc",
        "Korunní pevnůstka, Olomouc",
        "Rudolfova alej, Olomouc",
    ],
    "parky": [
        "Smetanovy sady, Olomouc",
        "Bezručovy sady, Olomouc",
        "Rozárium, Olomouc",
        "Botanická zahrada, Olomouc",
    ],
}

QUIET_HIGHWAY_WEIGHTS: dict[str, float] = {
    "pedestrian": 0.75,
    "footway": 0.80,
    "path": 0.85,
    "cycleway": 0.80,
    "track": 0.90,
    "living_street": 0.95,
    "residential": 1.0,
    "unclassified": 1.0,
    "service": 1.1,
    "tertiary": 1.25,
    "tertiary_link": 1.25,
    "secondary": 1.7,
    "secondary_link": 1.7,
    "primary": 2.2,
    "primary_link": 2.2,
    "steps": 1.6,
    "corridor": 1.5,
}

DEFAULT_OVERPASS_ENDPOINTS: tuple[str, ...] = (
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass-api.de/api/interpreter",
    "https://maps.mail.ru/osm/tools/overpass/api/interpreter",
)


def get_overpass_endpoints(raw: str | None = None) -> tuple[str, ...]:
    """Return Overpass API endpoints from configuration or defaults."""
    value = os.getenv("GARMIN_ROUTES_OVERPASS_ENDPOINTS") if raw is None else raw
    if not value:
        return DEFAULT_OVERPASS_ENDPOINTS
    endpoints = tuple(item.strip() for item in value.split(",") if item.strip())
    return endpoints or DEFAULT_OVERPASS_ENDPOINTS


OVERPASS_ENDPOINTS: tuple[str, ...] = get_overpass_endpoints()

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "garmin-routes/0.1.0 (personal GPX tool)"

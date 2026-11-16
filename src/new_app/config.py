"""Configuration constants and routing modes."""
from __future__ import annotations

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

OVERPASS_ENDPOINTS: tuple[str, ...] = (
    "https://overpass-api.de/api/interpreter",
    "https://overpass.kumi.systems/api/interpreter",
)

NOMINATIM_URL = "https://nominatim.openstreetmap.org/search"
USER_AGENT = "new-app/0.1.0 (personal GPX tool)"

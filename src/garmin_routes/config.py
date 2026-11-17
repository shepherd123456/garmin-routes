"""Configuration constants, routing modes, and running loop profiles."""
from __future__ import annotations

import os
from collections.abc import Mapping
from enum import StrEnum
from typing import Any


class RouteMode(StrEnum):
    """Supported route optimization strategies for waypoint routing."""

    QUIET = "quiet"
    SHORTEST = "shortest"


class LoopProfile(StrEnum):
    """Supported running loop optimization profiles."""

    NATURE = "nature"
    MIXED = "mixed"
    FAR = "far"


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

EXTRA_WAY_TAGS: tuple[str, ...] = (
    "surface",
    "tracktype",
    "smoothness",
    "sac_scale",
)

UNPAVED_SURFACES: frozenset[str] = frozenset(
    {
        "unpaved",
        "ground",
        "dirt",
        "earth",
        "mud",
        "grass",
        "gravel",
        "fine_gravel",
        "pebblestone",
        "compacted",
        "sand",
        "woodchips",
    }
)

TRAIL_HIGHWAYS: frozenset[str] = frozenset(
    {
        "path",
        "track",
        "footway",
        "bridleway",
    }
)

GREEN_TAGS: dict[str, list[str]] = {
    "leisure": ["park", "garden", "nature_reserve", "recreation_ground"],
    "landuse": ["forest", "meadow", "grass"],
    "natural": ["wood", "scrub", "grassland", "heath"],
}

DEFAULT_OVERPASS_ENDPOINTS: tuple[str, ...] = (
    "https://overpass.private.coffee/api/interpreter",
    "https://overpass-api.de/api/interpreter",
)

GEOFABRIK_BASE_URL = "https://download.geofabrik.de"

# Mapping of ISO 3166-1 alpha-2 country code -> (Geofabrik extract path, approx download size)
GEOFABRIK_REGIONS: dict[str, tuple[str, str]] = {
    "cz": ("europe/czech-republic", "~950 MB"),
    "sk": ("europe/slovakia", "~240 MB"),
    "pl": ("europe/poland", "~1.9 GB"),
    "at": ("europe/austria", "~730 MB"),
    "de": ("europe/germany", "~4.4 GB"),
}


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


def normalize_tag_values(value: Any) -> list[str]:
    """Normalize an OSM tag value (str, sequence, or None) into lowercase tokens."""
    if value is None:
        return []
    if isinstance(value, (list, tuple, set)):
        items: list[str] = []
        for elem in value:
            items.extend(normalize_tag_values(elem))
        return items
    text = str(value).strip().lower()
    if not text:
        return []
    return [part.strip() for part in text.split(";") if part.strip()]


def edge_cost_multiplier(edge_data: Mapping[str, Any], profile: LoopProfile) -> float:
    """Compute the edge traversal cost multiplier for a given LoopProfile."""
    highways = normalize_tag_values(edge_data.get("highway"))
    footway_tags = normalize_tag_values(edge_data.get("footway"))
    is_sidewalk = "sidewalk" in footway_tags or bool(edge_data.get("sidewalk"))
    green_share = max(0.0, min(1.0, float(edge_data.get("green_share", 0.0))))
    is_unpaved = bool(edge_data.get("unpaved", False))

    if profile == LoopProfile.FAR:
        if not highways:
            return 1.05
        return max(QUIET_HIGHWAY_WEIGHTS.get(hw, 1.05) for hw in highways)

    if profile == LoopProfile.NATURE:
        hw_weights = {
            "path": 0.50,
            "track": 0.55,
            "bridleway": 0.55,
            "footway": 1.45 if (is_sidewalk and green_share < 0.2) else 0.65,
            "pedestrian": 0.85,
            "cycleway": 0.85,
            "living_street": 1.05,
            "residential": 1.35,
            "unclassified": 1.30,
            "service": 1.35,
            "steps": 1.25,
            "tertiary": 2.4,
            "tertiary_link": 2.4,
            "secondary": 4.5,
            "secondary_link": 4.5,
            "primary": 6.5,
            "primary_link": 6.5,
            "trunk": 7.0,
            "trunk_link": 7.0,
        }
        base = max((hw_weights.get(hw, 1.25) for hw in highways), default=1.25)
        multiplier = base * (1.0 - 0.65 * green_share)
        if is_unpaved:
            multiplier *= 0.72
        return max(0.15, multiplier)

    # LoopProfile.MIXED
    hw_weights = {
        "path": 0.75,
        "track": 0.80,
        "bridleway": 0.80,
        "footway": 1.10 if (is_sidewalk and green_share < 0.2) else 0.80,
        "pedestrian": 0.85,
        "cycleway": 0.88,
        "living_street": 0.92,
        "residential": 1.0,
        "unclassified": 1.0,
        "service": 1.1,
        "steps": 1.35,
        "tertiary": 1.4,
        "tertiary_link": 1.4,
        "secondary": 2.1,
        "secondary_link": 2.1,
        "primary": 3.0,
        "primary_link": 3.0,
        "trunk": 3.5,
        "trunk_link": 3.5,
    }
    base = max((hw_weights.get(hw, 1.05) for hw in highways), default=1.05)
    multiplier = base * (1.0 - 0.35 * green_share)
    if is_unpaved:
        multiplier *= 0.88
    return max(0.30, multiplier)


def compute_edge_cost(edge_data: Mapping[str, Any], profile: LoopProfile) -> float:
    """Compute effective routing cost in weighted meters for a graph edge."""
    length_m = max(1.0, float(edge_data.get("length", 1.0)))
    return length_m * edge_cost_multiplier(edge_data, profile)

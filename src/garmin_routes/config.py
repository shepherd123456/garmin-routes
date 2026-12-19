"""Configuration constants, routing modes, and running loop profiles."""
from __future__ import annotations

import os
import re
from collections.abc import Mapping
from enum import StrEnum
from typing import Any

import numpy as np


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

# Surfaces counted as paved / soft when estimating path width and avoiding soft ground.
PAVED_SURFACES: frozenset[str] = frozenset(
    {
        "asphalt",
        "concrete",
        "paving_stones",
        "sett",
        "paved",
        "concrete:plates",
        "concrete:lanes",
        "metal",
        "wood",
    }
)
SOFT_SURFACES: frozenset[str] = frozenset(
    {"grass", "ground", "dirt", "earth", "mud", "sand", "grass_paver"}
)

# Default widths in metres per OSM highway class, used only when an edge has no width tag.
# Classes with special rules (path, footway, track) are handled in estimate_width_m().
PATH_WIDTH_ESTIMATES: dict[str, float] = {
    "primary": 8.0,
    "secondary": 7.0,
    "tertiary": 6.0,
    "residential": 5.0,
    "unclassified": 5.0,
    "living_street": 4.5,
    "service": 3.5,
    "pedestrian": 4.0,
    "cycleway": 2.5,
    "bridleway": 2.0,
    "steps": 1.5,
    "corridor": 1.5,
}
PATH_WIDTH_PATH_M = 1.0
PATH_WIDTH_PATH_PAVED_M = 1.5
FOOTWAY_WIDTH_SIDEWALK_M = 1.5
FOOTWAY_WIDTH_CROSSING_M = 2.0
FOOTWAY_WIDTH_PAVED_M = 2.0
FOOTWAY_WIDTH_UNPAVED_M = 1.2
TRACK_WIDTH_BY_TRACKTYPE: dict[str, float] = {
    "grade1": 3.5,
    "grade2": 3.0,
    "grade3": 2.5,
    "grade4": 2.0,
    "grade5": 2.0,
}
TRACK_WIDTH_DEFAULT_M = 2.5
# Used for highway classes that are not in any table above (never below this guess).
UNKNOWN_HIGHWAY_WIDTH_M = 3.0
MAX_PLAUSIBLE_WIDTH_M = 100.0
MAX_MIN_PATH_WIDTH_M = 6.0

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


_WIDTH_RE = re.compile(r"^(\d+(?:[.,]\d+)?)\s*(?:m|meter|meters|metre|metres)?$")


def parse_width_m(value: Any) -> float | None:
    """Parse an OSM width value into metres; return None when it is missing or unusable.

    Accepts "2", "2.5", "2,5", "2 m" and "2.5m". Anything with feet or inches ("6'", "6 ft",
    "6'6\"") and any other unparsable or non-positive value yields None. With several values
    (list or "a;b") the narrowest one is used, but a single unusable value makes the result None.
    """
    tokens = normalize_tag_values(value)
    if not tokens:
        return None
    widths: list[float] = []
    for token in tokens:
        match = _WIDTH_RE.match(token.strip())
        if match is None:
            return None
        width = float(match.group(1).replace(",", "."))
        if not 0.0 < width <= MAX_PLAUSIBLE_WIDTH_M:
            return None
        widths.append(width)
    return min(widths)


def is_paved_edge(edge_data: Mapping[str, Any]) -> bool:
    """Return True when every surface token of the edge is a known paved surface."""
    surfaces = normalize_tag_values(edge_data.get("surface"))
    return bool(surfaces) and all(s in PAVED_SURFACES for s in surfaces)


def is_soft_surface(edge_data: Mapping[str, Any]) -> bool:
    """Return True when any surface token of the edge is a soft surface (grass, dirt, ...)."""
    return any(s in SOFT_SURFACES for s in normalize_tag_values(edge_data.get("surface")))


def _estimate_single_highway_width(highway: str, edge_data: Mapping[str, Any]) -> float:
    paved = is_paved_edge(edge_data)
    if highway == "path":
        return PATH_WIDTH_PATH_PAVED_M if paved else PATH_WIDTH_PATH_M
    if highway == "footway":
        footway_tags = normalize_tag_values(edge_data.get("footway"))
        if "sidewalk" in footway_tags:
            return FOOTWAY_WIDTH_SIDEWALK_M
        if "crossing" in footway_tags:
            return FOOTWAY_WIDTH_CROSSING_M
        return FOOTWAY_WIDTH_PAVED_M if paved else FOOTWAY_WIDTH_UNPAVED_M
    if highway == "track":
        tracktypes = normalize_tag_values(edge_data.get("tracktype"))
        known = [TRACK_WIDTH_BY_TRACKTYPE[t] for t in tracktypes if t in TRACK_WIDTH_BY_TRACKTYPE]
        return min(known) if known else TRACK_WIDTH_DEFAULT_M
    base = highway.removesuffix("_link")
    return PATH_WIDTH_ESTIMATES.get(base, UNKNOWN_HIGHWAY_WIDTH_M)


def estimate_width_m(edge_data: Mapping[str, Any]) -> float:
    """Estimate the width in metres from highway class, surface and tags (narrowest class wins)."""
    highways = normalize_tag_values(edge_data.get("highway"))
    if not highways:
        return UNKNOWN_HIGHWAY_WIDTH_M
    return min(_estimate_single_highway_width(hw, edge_data) for hw in highways)


def resolve_edge_width(edge_data: Mapping[str, Any]) -> tuple[float, str]:
    """Return (width_m, source) with priority: width tag, est_width tag, estimate table."""
    tagged = parse_width_m(edge_data.get("width"))
    if tagged is not None:
        return tagged, "tag"
    est_tag = parse_width_m(edge_data.get("est_width"))
    if est_tag is not None:
        return est_tag, "est_width"
    return estimate_width_m(edge_data), "estimate"


# Highway weights per profile. "footway" is missing on purpose: its weight depends on whether it
# is a bare city sidewalk (see profile_base_weight).
_NATURE_HIGHWAY_WEIGHTS: dict[str, float] = {
    "path": 0.50,
    "track": 0.55,
    "bridleway": 0.55,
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
_MIXED_HIGHWAY_WEIGHTS: dict[str, float] = {
    "path": 0.75,
    "track": 0.80,
    "bridleway": 0.80,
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


# Ways of a marked trail (rules.TRAIL_ROUTES; KČT in Czechia) cost this much less: the runner
# follows the waymarks instead of the watch. Applied by the planner next to the restricted factor.
MARKED_TRAIL_COST_FACTOR: dict[LoopProfile, float] = {
    LoopProfile.NATURE: 0.8,
    LoopProfile.MIXED: 0.9,
}


def edge_cost_features(edge_data: Mapping[str, Any]) -> tuple[tuple[str, ...], bool, float, bool]:
    """The profile-independent inputs of the edge cost: highways, sidewalk, green share, unpaved."""
    highways = tuple(normalize_tag_values(edge_data.get("highway")))
    footway_tags = normalize_tag_values(edge_data.get("footway"))
    is_sidewalk = "sidewalk" in footway_tags or bool(edge_data.get("sidewalk"))
    green_share = max(0.0, min(1.0, float(edge_data.get("green_share", 0.0))))
    is_unpaved = bool(edge_data.get("unpaved", False))
    return highways, is_sidewalk, green_share, is_unpaved


def profile_base_weight(
    highways: tuple[str, ...], bare_sidewalk: bool, profile: LoopProfile
) -> float:
    """The highway part of the multiplier. bare_sidewalk: a sidewalk with green share below 0.2."""
    if profile == LoopProfile.FAR:
        if not highways:
            return 1.05
        return max(QUIET_HIGHWAY_WEIGHTS.get(hw, 1.05) for hw in highways)
    if profile == LoopProfile.NATURE:
        weights, footway, default = _NATURE_HIGHWAY_WEIGHTS, (1.45 if bare_sidewalk else 0.65), 1.25
    else:
        weights, footway, default = _MIXED_HIGHWAY_WEIGHTS, (1.10 if bare_sidewalk else 0.80), 1.05
    return max(
        (footway if hw == "footway" else weights.get(hw, default) for hw in highways),
        default=default,
    )


def edge_cost_multiplier(edge_data: Mapping[str, Any], profile: LoopProfile) -> float:
    """Compute the edge traversal cost multiplier for a given LoopProfile."""
    highways, is_sidewalk, green_share, is_unpaved = edge_cost_features(edge_data)
    base = profile_base_weight(highways, is_sidewalk and green_share < 0.2, profile)
    if profile == LoopProfile.FAR:
        return base
    if profile == LoopProfile.NATURE:
        multiplier = base * (1.0 - 0.65 * green_share)
        if is_unpaved:
            multiplier *= 0.72
        return max(0.15, multiplier)
    multiplier = base * (1.0 - 0.35 * green_share)
    if is_unpaved:
        multiplier *= 0.88
    return max(0.30, multiplier)


def edge_costs(
    length_m: np.ndarray,
    base: np.ndarray,
    green_share: np.ndarray,
    is_unpaved: np.ndarray,
    profile: LoopProfile,
) -> np.ndarray:
    """compute_edge_cost for many edges at once, bit for bit the same numbers.

    length_m is already max(1, length); base comes from profile_base_weight.
    """
    if profile == LoopProfile.FAR:
        return length_m * base
    green_k, unpaved_k, floor = (
        (0.65, 0.72, 0.15) if profile == LoopProfile.NATURE else (0.35, 0.88, 0.30)
    )
    multiplier = base * (1.0 - green_k * green_share)
    multiplier = np.where(is_unpaved, multiplier * unpaved_k, multiplier)
    return length_m * np.maximum(floor, multiplier)


def compute_edge_cost(edge_data: Mapping[str, Any], profile: LoopProfile) -> float:
    """Compute effective routing cost in weighted meters for a graph edge."""
    length_m = max(1.0, float(edge_data.get("length", 1.0)))
    return length_m * edge_cost_multiplier(edge_data, profile)

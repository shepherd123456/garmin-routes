"""Rank registered routes against an uploaded trace, to propose "did you run this?" candidates.

This is a light, purely-geometric pre-check (no graph map-matching): it compares the raw trace
polyline against each candidate route's stored geometry, so it can run before any OSM data is
loaded and before the (potentially slow) full analysis starts.
"""
from __future__ import annotations

import json
import logging
import math
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

import shapely

from garmin_routes.geometry import haversine
from garmin_routes.learning.models import Trace
from garmin_routes.learning.registry import RegisteredRoute
from garmin_routes.models import Coordinate

logger = logging.getLogger(__name__)

START_RADIUS_M = 300.0
COVERAGE_BUFFER_M = 40.0
TRACE_BUFFER_M = 60.0
DATE_BONUS = 0.05
AUTO_PICK_THRESHOLD = 0.7
TOP_N = 10

_START_WEIGHT = 0.20
_COVERAGE_WEIGHT = 0.45
_TRACE_SHARE_WEIGHT = 0.35


@dataclass(slots=True)
class RouteCandidate:
    """One ranked candidate: a registered route that might be what the trace followed."""

    route_id: str
    code: str
    title: str
    score: float
    suggested: bool


def _project(lon: float, lat: float, origin_lon: float, origin_lat: float) -> tuple[float, float]:
    kx = 111_320.0 * max(0.01, math.cos(math.radians(origin_lat)))
    ky = 110_540.0
    return (lon - origin_lon) * kx, (lat - origin_lat) * ky


def _project_line(
    coords: Sequence[tuple[float, float]], origin: tuple[float, float]
) -> shapely.LineString:
    return shapely.LineString([_project(lon, lat, origin[0], origin[1]) for lon, lat in coords])


def load_route_polyline(jobs_dir: Path, route: RegisteredRoute) -> list[tuple[float, float]] | None:
    """Load a registered route's (lon, lat) geometry straight from its stored routes.geojson.

    Unlike `analysis.load_plan_ref`, this does not require the route's GPX file to still exist
    on disk, since scoring candidates only needs the geometry, not the downloadable file.
    """
    geojson_path = (
        Path(route.geojson_path)
        if route.geojson_path
        else jobs_dir / route.job_id / "routes.geojson"
    )
    if not geojson_path.is_file():
        return None
    try:
        data = json.loads(geojson_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None
    for feature in data.get("features", []):
        props = feature.get("properties") or {}
        geometry = feature.get("geometry") or {}
        if props.get("id") == route.route_id and geometry.get("type") == "LineString":
            try:
                return [(float(x), float(y)) for x, y in geometry["coordinates"]]
            except (TypeError, ValueError, KeyError):
                return None
    return None


def score_candidate(
    trace_lonlat: Sequence[tuple[float, float]],
    trace_start_time: datetime,
    plan_lonlat: Sequence[tuple[float, float]],
    plan_start: tuple[float, float] | None,
    chosen_at: str | None,
) -> float:
    """Score how well `plan_lonlat` matches `trace_lonlat`, in 0..1."""
    if len(trace_lonlat) < 2 or len(plan_lonlat) < 2:
        return 0.0

    origin = trace_lonlat[0]
    trace_line = _project_line(trace_lonlat, origin)
    plan_line = _project_line(plan_lonlat, origin)
    if trace_line.length <= 0 or plan_line.length <= 0:
        return 0.0

    start_lon, start_lat = plan_start or plan_lonlat[0]
    start_dist = haversine(
        Coordinate(lat=trace_lonlat[0][1], lon=trace_lonlat[0][0]),
        Coordinate(lat=start_lat, lon=start_lon),
    )
    start_score = max(0.0, 1.0 - start_dist / START_RADIUS_M)

    trace_buffer = trace_line.buffer(COVERAGE_BUFFER_M)
    coverage = plan_line.intersection(trace_buffer).length / plan_line.length

    plan_buffer = plan_line.buffer(TRACE_BUFFER_M)
    trace_share = trace_line.intersection(plan_buffer).length / trace_line.length

    score = (
        _START_WEIGHT * start_score
        + _COVERAGE_WEIGHT * min(1.0, coverage)
        + _TRACE_SHARE_WEIGHT * min(1.0, trace_share)
    )

    if chosen_at:
        try:
            chosen_dt = datetime.fromisoformat(chosen_at)
            if trace_start_time.tzinfo is None:
                trace_start_time = trace_start_time.replace(tzinfo=chosen_dt.tzinfo)
            if trace_start_time > chosen_dt:
                score += DATE_BONUS
        except ValueError:
            pass

    return max(0.0, min(1.0, score))


def rank_candidates(
    trace: Trace,
    routes: Sequence[RegisteredRoute],
    jobs_dir: Path,
) -> list[RouteCandidate]:
    """Score every registered route against the trace and return the top ones, best first."""
    trace_lonlat = list(zip(trace.lon.tolist(), trace.lat.tolist(), strict=True))
    scored: list[RouteCandidate] = []
    for route in routes:
        polyline = load_route_polyline(jobs_dir, route)
        if polyline is None:
            continue
        plan_start = (
            (route.start_lon, route.start_lat)
            if route.start_lon is not None and route.start_lat is not None
            else None
        )
        try:
            score = score_candidate(
                trace_lonlat, trace.start_time, polyline, plan_start, route.chosen_at
            )
        except Exception:  # noqa: BLE001
            logger.warning("Failed to score candidate route %s", route.route_id, exc_info=True)
            continue
        scored.append(
            RouteCandidate(
                route_id=route.route_id,
                code=route.code,
                title=route.display_title,
                score=round(score, 3),
                suggested=score > AUTO_PICK_THRESHOLD,
            )
        )
    scored.sort(key=lambda c: c.score, reverse=True)
    return scored[:TOP_N]

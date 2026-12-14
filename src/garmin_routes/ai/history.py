"""The runner's stars for earlier runs, as a hint of taste for the route review.

Only numbers and the planner's profile: never where the runs went, their files or notes.
"""

from __future__ import annotations

import logging
from typing import Any

from garmin_routes.learning.registry import RouteNotFoundError, RouteRegistry
from garmin_routes.learning.store import LearningStore

logger = logging.getLogger(__name__)

MAX_RATED_RUNS = 8


def _round(value: Any, digits: int = 1) -> float | None:
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def rated_runs(store: LearningStore, limit: int = MAX_RATED_RUNS) -> list[dict[str, Any]]:
    """The latest rated runs: stars, the planned profile and length, what the run was like."""
    try:
        rows = [r for r in store.list_runs() if r.get("rating") and r["state"] == "done"]
    except Exception:  # noqa: BLE001 - a broken learning database must not stop the review
        logger.warning("Failed to read rated runs", exc_info=True)
        return []
    registry = RouteRegistry(store)
    history: list[dict[str, Any]] = []
    for row in rows[:limit]:
        metrics = store.get_run(row["id"]).get("metrics") or {}
        profile, planned_km = None, None
        if row.get("route_id"):
            try:
                route = registry.get_route(row["route_id"])
                profile, planned_km = route.profile, _round(route.length_km)
            except RouteNotFoundError:
                pass
        km = _round(row.get("distance_km"))
        duration = row.get("duration_s")
        pace = _round(float(duration) / 60.0 / km) if km and duration else None
        history.append(
            {
                "stars": int(row["rating"]),
                "profile": profile,
                "planned_km": planned_km,
                "ran_km": km,
                "min_per_km": pace,
                "stops": metrics.get("stops_count"),
                "plan_followed_pct": _round(metrics.get("plan_followed_pct"), 0),
            }
        )
    return history

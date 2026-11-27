"""The learned model as a list the user can read, switch off and delete, item by item."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from garmin_routes.learning.model import (
    Edge,
    edge_multiplier,
    expected_stop_seconds,
    group_events,
    strength_of,
)
from garmin_routes.learning.store import LearningStore

STOP_KIND = "stop"
BLOCKED_KIND = "blocked"
JUNCTION_KIND = "junction"
UNPLEASANT_KIND = "unpleasant"
LIKED_KIND = "liked"


@dataclass(slots=True)
class LearnedItem:
    """One thing the app learned about a place, with the events it was derived from."""

    id: str
    kind: str  # stop, blocked, junction, unpleasant, liked
    label: str | None  # the user's label, when there is one
    lat: float
    lon: float
    strength: float  # 0..1: confidence times freshness
    runs: int  # how many runs saw it
    last_seen: str | None  # date of the most recent run that saw it
    disabled: bool
    seconds: float | None = None  # expected waiting, for stops
    multiplier: float | None = None  # cost multiplier, for edge penalties
    context: str | None = None  # what the map says is there (traffic_signals, crossing, ...)
    event_ids: list[int] = field(default_factory=list)


def _common(group: list[dict[str, Any]], now: datetime) -> dict[str, Any]:
    first = group[0]
    return {
        "lat": float(first["lat"]),
        "lon": float(first["lon"]),
        "strength": round(strength_of(group, now), 3),
        "runs": len({row["run_id"] for row in group}),
        "last_seen": max((row.get("run_created_at") or "" for row in group), default="") or None,
        "disabled": all(bool(row.get("disabled")) for row in group),
        "context": next((row["context"] for row in group if row.get("context")), None),
        "event_ids": [int(row["id"]) for row in group],
    }


def _edge_id(prefix: str, key: Edge, suffix: str | None = None) -> str:
    base = f"{prefix}:{key[0]}-{key[1]}"
    return f"{base}:{suffix}" if suffix else base


def list_learned_items(store: LearningStore, now: datetime | None = None) -> list[LearnedItem]:
    """Every learned item, strongest first, including the ones switched off."""
    now = now or datetime.now(UTC)
    rows = store.learned_events(include_disabled=True)
    passes = store.edge_pass_counts()
    groups = group_events(rows)
    items: list[LearnedItem] = []

    for node_id, group in groups.stops.items():
        seconds = expected_stop_seconds(group, passes, node_id, now)
        items.append(
            LearnedItem(
                id=f"{STOP_KIND}:{node_id}",
                kind=STOP_KIND,
                label=group[0]["label"],
                seconds=round(seconds, 1),
                **_common(group, now),
            )
        )

    for key, group in groups.blocked.items():
        items.append(
            LearnedItem(
                id=_edge_id(BLOCKED_KIND, key),
                kind=BLOCKED_KIND,
                label="blocked",
                **_common(group, now),
            )
        )

    for key, group in groups.junctions.items():
        items.append(
            LearnedItem(
                id=_edge_id(JUNCTION_KIND, key),
                kind=JUNCTION_KIND,
                label="confusing_junction",
                **_common(group, now),
            )
        )

    for (key, label, kind), group in groups.edges.items():
        multiplier = edge_multiplier(label, kind, group, now)
        if multiplier is None:
            continue
        items.append(
            LearnedItem(
                id=_edge_id("edge", key, label or kind),
                kind=LIKED_KIND if multiplier < 1.0 else UNPLEASANT_KIND,
                label=label,
                multiplier=round(multiplier, 3),
                **_common(group, now),
            )
        )

    items.sort(key=lambda item: (-item.strength, item.id))
    return items


def find_learned_item(
    store: LearningStore, item_id: str, now: datetime | None = None
) -> LearnedItem | None:
    """Look one item up by the id a listing gave, or None when it is gone."""
    return next((item for item in list_learned_items(store, now) if item.id == item_id), None)

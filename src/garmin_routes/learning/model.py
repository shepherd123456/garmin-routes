"""Turn analysed runs into planner input: edge multipliers, node stop costs and exclusions.

Every item decays with a 90-day half-life, auto-detected items without a user confirmation
count at most 30 %, and multipliers are clamped, so one odd run can never dominate the plan.
"""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import UTC, datetime
from typing import Any

from garmin_routes.learning.store import LearningStore

HALF_LIFE_DAYS = 90.0
STOP_SECOND_COST_M = 3.0  # one second standing costs as much as running three metres
MULTIPLIER_MIN = 0.7
MULTIPLIER_MAX = 3.0
UNPLEASANT_MAX = 3.0
LIKED_MULTIPLIER = 0.85
AUTO_WEIGHT = 0.3  # auto-detected, unconfirmed items count at most 30 %
CONFIRMED_N = 2.0  # a user-confirmed event counts as two observations
FALLBACK_RADIUS_M = 10.0  # nearest-edge fallback after the map was rebuilt

Edge = tuple[int, int]
logger = logging.getLogger(__name__)


@dataclass(slots=True)
class LearnedEdge:
    """What earlier runs say about one edge."""

    multiplier: float = 1.0
    items: int = 0
    blocked: bool = False


@dataclass(slots=True)
class LearnedNode:
    """Expected waiting at one node, as metres of extra cost and as seconds."""

    stop_s: float = 0.0
    items: int = 0

    @property
    def cost_m(self) -> float:
        return self.stop_s * STOP_SECOND_COST_M


@dataclass(slots=True)
class Anchor:
    """Where a learned item sits on the map, for matching after a rebuild."""

    lat: float
    lon: float
    edge: Edge | None = None
    node: int | None = None


@dataclass(slots=True)
class LearnedModel:
    """Everything the planner needs; empty when nothing has been learned yet."""

    edges: dict[Edge, LearnedEdge] = field(default_factory=dict)
    ways: dict[int, LearnedEdge] = field(default_factory=dict)
    nodes: dict[int, LearnedNode] = field(default_factory=dict)
    edge_anchors: list[Anchor] = field(default_factory=list)
    node_anchors: list[Anchor] = field(default_factory=list)
    hints: dict[Edge, str] = field(default_factory=dict)
    items: int = 0

    @property
    def is_empty(self) -> bool:
        return not (self.edges or self.ways or self.nodes)

    def edge_entry(self, u: int, v: int, way_id: int | None = None) -> LearnedEdge | None:
        """Look an edge up by its node ids, then by its way id."""
        entry = self.edges.get(canonical_edge(u, v))
        if entry is None and way_id is not None:
            entry = self.ways.get(int(way_id))
        return entry

    def node_entry(self, node_id: int) -> LearnedNode | None:
        return self.nodes.get(node_id)


def canonical_edge(u: int, v: int) -> Edge:
    return (u, v) if u <= v else (v, u)


def _decay(created_at: str | None, now: datetime) -> float:
    """Weight of an item by age: 1.0 today, 0.5 after 90 days, 0.25 after 180."""
    if not created_at:
        return 1.0
    try:
        stamp = datetime.fromisoformat(created_at)
    except ValueError:
        return 1.0
    if stamp.tzinfo is None:
        stamp = stamp.replace(tzinfo=UTC)
    age_days = max(0.0, (now - stamp).total_seconds() / 86_400.0)
    return float(0.5 ** (age_days / HALF_LIFE_DAYS))


def _strength(group: list[dict[str, Any]], now: datetime) -> float:
    """Confidence times mean freshness, in 0..1; unconfirmed items are capped at 30 %."""
    if not group:
        return 0.0
    n = sum(CONFIRMED_N if row["confirmed"] else 1.0 for row in group)
    confidence = min(1.0, n / CONFIRMED_N)
    weights = [
        _decay(row.get("run_created_at"), now) * (1.0 if row["confirmed"] else AUTO_WEIGHT)
        for row in group
    ]
    return confidence * (sum(weights) / len(weights))


def _mean_magnitude(group: list[dict[str, Any]], now: datetime) -> float:
    """Freshness-weighted mean of the group's magnitudes."""
    total_w = 0.0
    total = 0.0
    for row in group:
        w = _decay(row.get("run_created_at"), now)
        total_w += w
        total += w * float(row["magnitude"] or 0.0)
    return total / total_w if total_w > 0 else 0.0


def _slow_fraction(row: dict[str, Any]) -> float:
    """How much slower than the run's own median this segment was, in 0..1."""
    magnitude = float(row["magnitude"] or 0.0)
    return max(0.0, min(1.0, (100.0 - magnitude) / 100.0))


def _apply(entry: LearnedEdge, multiplier: float, items: int) -> None:
    entry.multiplier = max(MULTIPLIER_MIN, min(MULTIPLIER_MAX, entry.multiplier * multiplier))
    entry.items += items


def _edge_multiplier(
    label: str | None, kind: str, group: list[dict[str, Any]], now: datetime
) -> float | None:
    """Multiplier for one group of items on the same edge, or None when it costs nothing."""
    strength = _strength(group, now)
    if strength <= 0.0:
        return None
    if label == "liked":
        return 1.0 - (1.0 - LIKED_MULTIPLIER) * strength
    if label in ("unpleasant", "blocked"):  # occasional blockage: the expected value
        return 1.0 + (UNPLEASANT_MAX - 1.0) * strength
    if label is not None:
        return None  # traffic_light / level_crossing are node costs, confusing_junction a hint
    if kind == "slow_segment":
        slow = sum(_slow_fraction(row) for row in group) / len(group)
        return 1.0 + (UNPLEASANT_MAX - 1.0) * strength * slow
    if kind == "skipped_segment" and any(row["extra"].get("suspect_blocked") for row in group):
        return 1.0 + (UNPLEASANT_MAX - 1.0) * strength
    return None


def build_learned_model(store: LearningStore, now: datetime | None = None) -> LearnedModel:
    """Read every finished run's events and turn them into planner penalties."""
    now = now or datetime.now(UTC)
    model = LearnedModel()
    try:
        rows = store.learned_events()
        passes = store.edge_pass_counts()
    except Exception:  # noqa: BLE001 - a broken learning database must not stop planning
        logger.warning("Failed to read learned events", exc_info=True)
        return model

    stop_groups: dict[int, list[dict[str, Any]]] = defaultdict(list)
    edge_groups: dict[tuple[Edge, str | None, str], list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        label = row["label"]
        if label == "ignore":
            continue
        u, v = row["u"], row["v"]
        is_stop = label is None and row["kind"] == "stop"
        if label in ("traffic_light", "level_crossing") or is_stop:
            if v is not None:
                stop_groups[int(v)].append(row)
                model.node_anchors.append(Anchor(row["lat"], row["lon"], node=int(v)))
            continue
        if u is None or v is None:
            continue
        key = canonical_edge(int(u), int(v))
        if label == "blocked" and row["permanence"] == "permanent":
            entry = model.edges.setdefault(key, LearnedEdge())
            entry.blocked = True
            entry.items += 1
            model.items += 1
            if row["way_id"] is not None:
                model.ways.setdefault(int(row["way_id"]), entry)
            model.edge_anchors.append(Anchor(row["lat"], row["lon"], edge=key))
            continue
        if label == "confusing_junction":
            model.hints[key] = "junction"
            continue
        edge_groups[(key, label, row["kind"])].append(row)

    for node_id, group in stop_groups.items():
        first = group[0]
        directed = (int(first["u"]), node_id) if first["u"] is not None else None
        seen_runs = {row["run_id"] for row in group}
        n_passes = passes.get(directed, 0) if directed else 0
        share = min(1.0, len(seen_runs) / n_passes) if n_passes > 0 else 1.0
        stop_s = _mean_magnitude(group, now) * share * _strength(group, now)
        if stop_s <= 0.0:
            continue
        model.nodes[node_id] = LearnedNode(stop_s=stop_s, items=len(group))
        model.items += len(group)

    for (key, label, kind), group in edge_groups.items():
        multiplier = _edge_multiplier(label, kind, group, now)
        if multiplier is None:
            continue
        entry = model.edges.setdefault(key, LearnedEdge())
        _apply(entry, multiplier, len(group))
        model.items += len(group)
        way_id = next((row["way_id"] for row in group if row["way_id"] is not None), None)
        if way_id is not None:
            model.ways[int(way_id)] = entry
        first = group[0]
        model.edge_anchors.append(Anchor(first["lat"], first["lon"], edge=key))

    logger.info(
        "Learned model: %d edge(s), %d node(s), %d item(s)",
        len(model.edges),
        len(model.nodes),
        model.items,
    )
    return model

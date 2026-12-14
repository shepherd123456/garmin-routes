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
OCCASIONAL_WEIGHT = 0.35  # "only this time" (a train on the crossing) counts a third
CONFIRMED_N = 2.0  # a user-confirmed event counts as two observations
FALLBACK_RADIUS_M = 10.0  # nearest-edge fallback after the map was rebuilt
# Stars for a whole run are a weak hint about all of its edges: five stars count at most 30 %
# of a confirmed "liked", one star at most 30 % of a confirmed "unpleasant". Never more.
RATING_WEIGHT = 0.3
RATING_NEUTRAL = 3.0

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
    label: str | None = None  # what the runner called it, e.g. "traffic_light"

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
    hint_anchors: list[Anchor] = field(default_factory=list)
    items: int = 0
    rated_edges: int = 0  # edges nudged only by the runner's stars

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


def strength_of(group: list[dict[str, Any]], now: datetime) -> float:
    """Confidence times mean freshness, in 0..1; unconfirmed items are capped at 30 %."""
    if not group:
        return 0.0
    n = sum(CONFIRMED_N if row["confirmed"] else 1.0 for row in group)
    confidence = min(1.0, n / CONFIRMED_N)
    weights = [
        _decay(row.get("run_created_at"), now)
        * (1.0 if row["confirmed"] else AUTO_WEIGHT)
        * _occasional_factor(row)
        for row in group
    ]
    return confidence * (sum(weights) / len(weights))


def _occasional_factor(row: dict[str, Any]) -> float:
    return OCCASIONAL_WEIGHT if row.get("permanence") == "occasional" else 1.0


def _mean_magnitude(group: list[dict[str, Any]], now: datetime) -> float:
    """Freshness-weighted mean of the group's magnitudes."""
    total_w = 0.0
    total = 0.0
    for row in group:
        w = _decay(row.get("run_created_at"), now) * _occasional_factor(row)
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


def edge_multiplier(
    label: str | None, kind: str, group: list[dict[str, Any]], now: datetime
) -> float | None:
    """Multiplier for one group of items on the same edge, or None when it costs nothing."""
    strength = strength_of(group, now)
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


@dataclass(slots=True)
class EventGroups:
    """Learned events grouped by what they say about one place, for the planner and the UI."""

    stops: dict[int, list[dict[str, Any]]] = field(default_factory=dict)
    edges: dict[tuple[Edge, str | None, str], list[dict[str, Any]]] = field(default_factory=dict)
    blocked: dict[Edge, list[dict[str, Any]]] = field(default_factory=dict)
    junctions: dict[Edge, list[dict[str, Any]]] = field(default_factory=dict)


def group_events(rows: list[dict[str, Any]]) -> EventGroups:
    """Sort events into stop, edge-penalty, blocked and junction-hint groups."""
    stops: dict[int, list[dict[str, Any]]] = defaultdict(list)
    edges: dict[tuple[Edge, str | None, str], list[dict[str, Any]]] = defaultdict(list)
    blocked: dict[Edge, list[dict[str, Any]]] = defaultdict(list)
    junctions: dict[Edge, list[dict[str, Any]]] = defaultdict(list)
    for row in rows:
        label = row["label"]
        if label == "ignore":
            continue
        u, v = row["u"], row["v"]
        is_stop = label is None and row["kind"] == "stop"
        if label in ("traffic_light", "level_crossing") or is_stop:
            if v is not None:
                stops[int(v)].append(row)
            continue
        if u is None or v is None:
            continue
        key = canonical_edge(int(u), int(v))
        if label == "blocked" and row["permanence"] == "permanent":
            blocked[key].append(row)
        elif label == "confusing_junction":
            junctions[key].append(row)
        else:
            edges[(key, label, row["kind"])].append(row)
    return EventGroups(stops=dict(stops), edges=dict(edges), blocked=dict(blocked),
                       junctions=dict(junctions))


def expected_stop_seconds(
    group: list[dict[str, Any]], passes: dict[tuple[int, int], int], node_id: int, now: datetime
) -> float:
    """Expected waiting at a node: mean stop, times the share of passes, times confidence."""
    first = group[0]
    directed = (int(first["u"]), node_id) if first["u"] is not None else None
    seen_runs = {row["run_id"] for row in group}
    n_passes = passes.get(directed, 0) if directed else 0
    share = min(1.0, len(seen_runs) / n_passes) if n_passes > 0 else 1.0
    return _mean_magnitude(group, now) * share * strength_of(group, now)


def rating_multiplier(rows: list[dict[str, Any]], now: datetime) -> float | None:
    """Multiplier from the stars of the runs that passed one edge (fresher runs count more)."""
    weights = [_decay(row.get("run_created_at"), now) for row in rows]
    total = sum(weights)
    if total <= 0.0:
        return None
    # -1 (one star) .. +1 (five stars), freshness-weighted over the runs on this edge
    leans = [(float(row["rating"]) - RATING_NEUTRAL) / 2.0 for row in rows]
    lean = sum(w * x for w, x in zip(weights, leans, strict=True)) / total
    lean *= max(weights)  # an old opinion fades like any other learned item
    if abs(lean) < 1e-6:
        return None
    if lean > 0:
        return 1.0 - (1.0 - LIKED_MULTIPLIER) * RATING_WEIGHT * lean
    return 1.0 + (UNPLEASANT_MAX - 1.0) * RATING_WEIGHT * -lean


def _apply_ratings(store: LearningStore, model: LearnedModel, now: datetime) -> None:
    """Nudge the edges of rated runs, except where the runner already said something specific."""
    by_edge: dict[Edge, dict[str, dict[str, Any]]] = defaultdict(dict)
    for row in store.rated_edges():
        by_edge[canonical_edge(int(row["u"]), int(row["v"]))][row["run_id"]] = row
    for key, runs in by_edge.items():
        if key in model.edges:  # a confirmed answer (or a blockage) always wins over stars
            continue
        multiplier = rating_multiplier(list(runs.values()), now)
        if multiplier is None:
            continue
        model.edges[key] = LearnedEdge(multiplier=multiplier)
        model.rated_edges += 1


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

    groups = group_events(rows)
    for node_id, group in groups.stops.items():
        model.node_anchors.extend(
            Anchor(row["lat"], row["lon"], node=node_id) for row in group
        )
        stop_s = expected_stop_seconds(group, passes, node_id, now)
        if stop_s <= 0.0:
            continue
        model.nodes[node_id] = LearnedNode(
            stop_s=stop_s, items=len(group), label=group[0]["label"]
        )
        model.items += len(group)

    for key, group in groups.blocked.items():
        entry = model.edges.setdefault(key, LearnedEdge())
        entry.blocked = True
        entry.items += len(group)
        model.items += len(group)
        way_id = next((row["way_id"] for row in group if row["way_id"] is not None), None)
        if way_id is not None:
            model.ways.setdefault(int(way_id), entry)
        model.edge_anchors.append(Anchor(group[0]["lat"], group[0]["lon"], edge=key))

    for key, group in groups.junctions.items():
        model.hints[key] = "junction"
        model.hint_anchors.append(Anchor(group[0]["lat"], group[0]["lon"], edge=key))

    for (key, label, kind), group in groups.edges.items():
        multiplier = edge_multiplier(label, kind, group, now)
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

    try:
        _apply_ratings(store, model, now)
    except Exception:  # noqa: BLE001 - stars are a nicety, planning goes on without them
        logger.warning("Failed to read run ratings", exc_info=True)

    logger.info(
        "Learned model: %d edge(s), %d node(s), %d item(s)",
        len(model.edges),
        len(model.nodes),
        model.items,
    )
    return model

"""Plain data containers shared by the learning modules."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import numpy as np

EVENT_KINDS = ("stop", "skipped_segment", "detour", "reversed", "slow_segment")
# A place the runner marked on the map of a run themselves; it always carries one of MARK_LABELS.
MARK_KIND = "mark"
MARK_LABELS = ("liked", "unpleasant")
RELABELS = (
    "traffic_light",
    "level_crossing",
    "confusing_junction",
    "blocked",
    "unpleasant",
    "liked",
    "ignore",
)
PERMANENCE = ("permanent", "occasional")
Edge = tuple[int, int]


class AnalysisError(Exception):
    """User-facing failure of an analysis; the message is Czech."""


@dataclass(slots=True)
class Trace:
    """A cleaned activity: times are seconds since the first point, x/y are local metres."""

    t: np.ndarray
    lat: np.ndarray
    lon: np.ndarray
    x: np.ndarray
    y: np.ndarray
    dist: np.ndarray  # cumulative distance in metres
    speed: np.ndarray  # smoothed speed in m/s, NaN where the recording has a gap
    gap_before: np.ndarray  # True where the point follows a recording pause
    start_time: datetime
    source: str = ""

    def __len__(self) -> int:
        return int(self.t.shape[0])

    @property
    def distance_m(self) -> float:
        return float(self.dist[-1]) if len(self) else 0.0


@dataclass(slots=True)
class EdgeVisit:
    """Consecutive trace points matched to the same directed graph edge."""

    edge: Edge
    first_idx: int
    last_idx: int


@dataclass(slots=True)
class MatchResult:
    """A trace snapped to the graph."""

    point_edges: list[Edge | None]  # directed edge per trace point
    edge_path: list[Edge]  # every directed edge passed, in order
    visits: list[EdgeVisit]


@dataclass(slots=True)
class Event:
    """Something notable on a run, anchored to a place, an edge and a run-relative time."""

    kind: str
    lat: float
    lon: float
    t_s: float
    magnitude: float  # stop: seconds; segments and detours: metres; slow_segment: percent of pace
    u: int | None = None
    v: int | None = None
    way_id: int | None = None
    context: str | None = None
    extra: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class EdgeStat:
    """Per-edge summary of one run (input for the learned model)."""

    u: int
    v: int
    way_id: int | None
    length_m: float
    time_s: float
    median_speed: float | None
    n_points: int

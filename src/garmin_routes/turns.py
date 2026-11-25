"""Turn metrics for running routes: how often does the runner have to change direction."""
from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass

import numpy as np
from shapely.geometry import LineString

from garmin_routes.models import Coordinate

SIMPLIFY_TOLERANCE_M = 8.0
MIN_SEGMENT_M = 15.0
TURN_ANGLE_DEG = 45.0
SHARP_TURN_ANGLE_DEG = 90.0
_LAT_M = 110_540.0
_LON_M = 111_320.0


@dataclass(frozen=True, slots=True)
class TurnMetrics:
    """Counts of turns (above 45 degrees) and sharp turns (above 90 degrees) for one route."""

    turns: int
    sharp_turns: int
    turns_per_km: float
    sharp_turns_per_km: float


def _project_m(track: Sequence[Coordinate]) -> np.ndarray:
    lat0 = sum(pt.lat for pt in track) / len(track)
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
    return np.array([[pt.lon * kx, pt.lat * _LAT_M] for pt in track], dtype=np.float64)


def _merge_short_segments(points: np.ndarray, min_len_m: float) -> np.ndarray:
    """Drop interior vertices closer than min_len_m to the previous kept vertex."""
    kept = [points[0]]
    for pt in points[1:-1]:
        if float(np.hypot(*(pt - kept[-1]))) >= min_len_m:
            kept.append(pt)
    kept.append(points[-1])
    while len(kept) > 2 and float(np.hypot(*(kept[-1] - kept[-2]))) < min_len_m:
        del kept[-2]
    return np.array(kept)


def _heading_changes(points: np.ndarray, closed: bool) -> np.ndarray:
    """Absolute heading change in degrees at every interior vertex (and at the start if closed)."""
    deltas = np.diff(points, axis=0)
    headings = np.degrees(np.arctan2(deltas[:, 0], deltas[:, 1]))
    if closed and len(headings) >= 2:
        incoming = headings
        outgoing = np.roll(headings, -1)
    else:
        incoming = headings[:-1]
        outgoing = headings[1:]
    return np.abs((outgoing - incoming + 180.0) % 360.0 - 180.0)


def compute_turn_metrics(
    track: Sequence[Coordinate], length_m: float | None = None
) -> TurnMetrics | None:
    """Count turns on a route track; return None when the track is too short to judge.

    The track is projected to metres, simplified with Douglas-Peucker at 8 m and stripped of
    segments shorter than 15 m. A track that ends where it starts (a loop) also counts the turn
    at the start/finish point.
    """
    if len(track) < 3:
        return None
    pts = _project_m(track)
    if length_m is None:
        length_m = float(np.hypot(*np.diff(pts, axis=0).T).sum())
    if length_m <= 0.0:
        return None
    line = LineString(pts).simplify(SIMPLIFY_TOLERANCE_M, preserve_topology=False)
    simplified = np.array(line.coords)
    if len(simplified) < 3:
        return TurnMetrics(0, 0, 0.0, 0.0)
    merged = _merge_short_segments(simplified, MIN_SEGMENT_M)
    if len(merged) < 3:
        return TurnMetrics(0, 0, 0.0, 0.0)
    closed = float(np.hypot(*(merged[0] - merged[-1]))) < 1.0
    changes = _heading_changes(merged, closed)
    turns = int((changes > TURN_ANGLE_DEG).sum())
    sharp = int((changes > SHARP_TURN_ANGLE_DEG).sum())
    km = length_m / 1000.0
    return TurnMetrics(turns, sharp, turns / km, sharp / km)

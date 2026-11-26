"""Context for a stop: which OSM node (signals, crossing, level crossing, stop sign) explains it."""

from __future__ import annotations

import math
from collections.abc import Sequence

import numpy as np
from scipy.spatial import cKDTree

from garmin_routes.extract import ContextPoint

CONTEXT_RADIUS_M = 20.0
_PRIORITY = {"level_crossing": 0, "traffic_signals": 1, "stop": 2, "crossing": 3}
_LAT_M = 110_540.0
_LON_M = 111_320.0


class ContextIndex:
    """Nearest-point lookup for context nodes in local metres."""

    def __init__(self, points: Sequence[ContextPoint]) -> None:
        self._points = list(points)
        self._tree: cKDTree | None = None
        self._lat0 = self._points[0].lat if self._points else 0.0
        self._kx = _LON_M * max(0.01, math.cos(math.radians(self._lat0)))
        if self._points:
            self._tree = cKDTree(np.array([self._xy(p.lat, p.lon) for p in self._points]))

    def _xy(self, lat: float, lon: float) -> tuple[float, float]:
        return lon * self._kx, (lat - self._lat0) * _LAT_M

    def kind_near(self, lat: float, lon: float, radius_m: float = CONTEXT_RADIUS_M) -> str:
        """Return the most telling context kind within radius_m, or "other"."""
        if self._tree is None:
            return "other"
        found = self._tree.query_ball_point(self._xy(lat, lon), radius_m)
        if not found:
            return "other"
        return min((self._points[i].kind for i in found), key=lambda k: _PRIORITY.get(k, 9))

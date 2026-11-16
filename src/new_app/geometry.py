"""Geographic distance and polyline simplification utilities."""
from __future__ import annotations

import math
from collections.abc import Sequence

from new_app.models import Coordinate

_EARTH_DIAMETER_M = 12_742_000.0


def haversine(a: Coordinate, b: Coordinate) -> float:
    """Calculate great-circle distance in meters between two coordinates."""
    lat1, lat2 = math.radians(a.lat), math.radians(b.lat)
    dlat = lat2 - lat1
    dlon = math.radians(b.lon - a.lon)
    h = math.sin(dlat / 2) ** 2 + math.cos(lat1) * math.cos(lat2) * math.sin(dlon / 2) ** 2
    return _EARTH_DIAMETER_M * math.asin(math.sqrt(h))


def path_length_m(points: Sequence[Coordinate]) -> float:
    """Calculate total length of a coordinate sequence in meters."""
    return sum(haversine(a, b) for a, b in zip(points, points[1:]))


def simplify_rdp(points: Sequence[Coordinate], tol_m: float) -> list[Coordinate]:
    """Simplify a polyline using the Ramer-Douglas-Peucker algorithm."""
    if len(points) < 3:
        return list(points)

    kx = 111_320.0 * math.cos(math.radians(points[0].lat))
    ky = 110_540.0
    xy = [(p.lon * kx, p.lat * ky) for p in points]

    def point_to_segment_dist(p: tuple[float, float], a: tuple[float, float], b: tuple[float, float]) -> float:
        dx, dy = b[0] - a[0], b[1] - a[1]
        if dx == 0.0 and dy == 0.0:
            return math.hypot(p[0] - a[0], p[1] - a[1])
        t = max(0.0, min(1.0, ((p[0] - a[0]) * dx + (p[1] - a[1]) * dy) / (dx * dx + dy * dy)))
        return math.hypot(p[0] - (a[0] + t * dx), p[1] - (a[1] + t * dy))

    keep = [False] * len(points)
    keep[0] = keep[-1] = True
    stack = [(0, len(points) - 1)]

    while stack:
        i, j = stack.pop()
        dmax, idx = 0.0, None
        for k in range(i + 1, j):
            d = point_to_segment_dist(xy[k], xy[i], xy[j])
            if d > dmax:
                dmax, idx = d, k
        if idx is not None and dmax > tol_m:
            keep[idx] = True
            stack.extend(((i, idx), (idx, j)))

    return [p for p, k in zip(points, keep) if k]

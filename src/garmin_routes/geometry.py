"""Geographic distance and polyline simplification utilities."""
from __future__ import annotations

import math
from collections.abc import Sequence

import osmnx as ox
import shapely

from garmin_routes.models import Coordinate


def haversine(a: Coordinate, b: Coordinate) -> float:
    """Calculate great-circle distance in meters between two coordinates."""
    return float(ox.distance.great_circle(a.lat, a.lon, b.lat, b.lon))


def path_length_m(points: Sequence[Coordinate]) -> float:
    """Calculate total length of a coordinate sequence in meters."""
    return sum(haversine(a, b) for a, b in zip(points, points[1:], strict=False))


def simplify_rdp(points: Sequence[Coordinate], tol_m: float) -> list[Coordinate]:
    """Simplify a polyline using Shapely's Ramer-Douglas-Peucker implementation."""
    if len(points) < 3:
        return list(points)

    kx = 111_320.0 * math.cos(math.radians(points[0].lat))
    ky = 110_540.0
    xy = [(p.lon * kx, p.lat * ky) for p in points]
    coord_by_xy = dict(zip(xy, points, strict=False))

    simplified = shapely.simplify(
        shapely.LineString(xy),
        tolerance=tol_m,
        preserve_topology=False,
    )
    return [
        coord_by_xy.get((x, y)) or Coordinate(lat=y / ky, lon=x / kx)
        for x, y in simplified.coords
    ]

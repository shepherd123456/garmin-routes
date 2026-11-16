"""Domain models for coordinates, waypoints, and computed routes."""
from __future__ import annotations

from dataclasses import dataclass


@dataclass(frozen=True, slots=True)
class Coordinate:
    """Geographic coordinate in WGS84 decimal degrees."""

    lat: float
    lon: float


@dataclass(frozen=True, slots=True)
class Waypoint:
    """Named point of interest along a route."""

    name: str
    coord: Coordinate


@dataclass(frozen=True, slots=True)
class Route:
    """Computed GPX route with track points, waypoints, and total distance."""

    track: list[Coordinate]
    waypoints: list[Waypoint]
    length_m: float

    @property
    def length_km(self) -> float:
        """Return total route length in kilometers."""
        return self.length_m / 1000.0

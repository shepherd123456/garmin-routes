"""GPX route generator for Garmin devices using OpenStreetMap Overpass data."""
from __future__ import annotations

from new_app.cli import main
from new_app.config import DEFAULT_START, PRESETS, RouteMode
from new_app.exceptions import OverpassError, RoutePlannerError, RoutingError
from new_app.geocoding import NominatimGeocoder
from new_app.gpx import GpxExporter
from new_app.models import Coordinate, Route, Waypoint
from new_app.osm import OsmGraphLoader, OverpassClient
from new_app.routing import RoutePlanner

__all__ = [
    "Coordinate",
    "DEFAULT_START",
    "GpxExporter",
    "NominatimGeocoder",
    "OsmGraphLoader",
    "OverpassClient",
    "OverpassError",
    "PRESETS",
    "Route",
    "RouteMode",
    "RoutePlanner",
    "RoutePlannerError",
    "RoutingError",
    "Waypoint",
    "main",
]

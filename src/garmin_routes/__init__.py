"""GPX route generator for Garmin devices using OpenStreetMap Overpass data."""
from __future__ import annotations

from garmin_routes.cli import main
from garmin_routes.config import DEFAULT_START, PRESETS, LoopProfile, RouteMode
from garmin_routes.exceptions import OverpassError, RoutePlannerError, RoutingError
from garmin_routes.geocoding import GeocodingResult, NominatimGeocoder
from garmin_routes.gpx import GpxExporter
from garmin_routes.loops import LoopPlanner, LoopResult
from garmin_routes.models import Coordinate, Route, Waypoint
from garmin_routes.osm import OsmGraphLoader, OverpassClient
from garmin_routes.routing import RoutePlanner

__all__ = [
    "Coordinate",
    "DEFAULT_START",
    "GeocodingResult",
    "GpxExporter",
    "LoopPlanner",
    "LoopProfile",
    "LoopResult",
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

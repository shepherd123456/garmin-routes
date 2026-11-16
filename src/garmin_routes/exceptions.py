"""Custom exceptions for the garmin_routes package."""


class RoutePlannerError(Exception):
    """Base exception for all route planning errors."""


class OverpassError(RoutePlannerError):
    """Raised when querying the Overpass API fails."""


class RoutingError(RoutePlannerError):
    """Raised when a valid route cannot be computed."""

"""FastAPI backend for garmin-routes."""

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings

__all__ = ["Settings", "create_app"]

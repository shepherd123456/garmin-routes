"""Console entrypoint for starting the FastAPI server with uvicorn."""
from __future__ import annotations

import uvicorn

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings


def run() -> None:
    """Start the garmin-routes web server."""
    settings = Settings()
    app = create_app(settings=settings)
    uvicorn.run(app, host=settings.host, port=settings.port)

"""Console entrypoint for starting the FastAPI server with uvicorn."""
from __future__ import annotations

import sys

import uvicorn
from pydantic import ValidationError

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings


def run() -> None:
    """Start the garmin-routes web server."""
    try:
        settings = Settings()
    except ValidationError as exc:
        # Most likely public mode without a usable password: say so without a traceback.
        messages = "; ".join(str(err["msg"]).removeprefix("Value error, ") for err in exc.errors())
        print(f"Konfigurace není v pořádku: {messages}", file=sys.stderr)
        sys.exit(1)
    app = create_app(settings=settings)
    uvicorn.run(app, host=settings.host, port=settings.port)

"""Console entrypoint for starting the FastAPI server with uvicorn."""
from __future__ import annotations

import os
import sys

import uvicorn
from app_kit.web import run as run_local
from pydantic import ValidationError

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings
from garmin_routes.diagnostics import utf8_console


def run() -> None:
    """Start the garmin-routes web server."""
    # Czech progress and timing lines stay readable when the console output goes to a file.
    utf8_console()
    try:
        settings = Settings()
    except ValidationError as exc:
        # Most likely public mode without a usable password: say so without a traceback.
        messages = "; ".join(str(err["msg"]).removeprefix("Value error, ") for err in exc.errors())
        print(f"Konfigurace není v pořádku: {messages}", file=sys.stderr)
        sys.exit(1)
    if any(os.environ.get(name) for name in ("GARMIN_LLM_API_KEY", "GARMIN_ROUTES_LLM_API_KEY")):
        print(
            "GARMIN_LLM_API_KEY se už nepoužívá: AI jde přes AI bránu (..\\ai_gate, port 8000). "
            "Klíč patří do brány: cd ..\\ai_gate; uv run ai-gate serve",
            file=sys.stderr,
        )
    app = create_app(settings=settings)
    runner = app.state.job_runner
    if hasattr(runner, "warm"):
        # The real server: the worker starts now, and a country without a map is built beside
        # the first job that needs it.
        runner.auto_build = True
        runner.warm()
    if settings.public:
        uvicorn.run(app, host=settings.host, port=settings.port)
    else:
        # Refuses any host but this computer's.
        run_local(app, port=settings.port, host=settings.host, log_level="info")

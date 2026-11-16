"""Module entry point for `python -m garmin_routes`."""
from __future__ import annotations

import sys

from garmin_routes.cli import main

if __name__ == "__main__":
    sys.exit(main())

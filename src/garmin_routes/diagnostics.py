"""Diagnostic lines on the console (timings) that never break the work they describe."""

from __future__ import annotations

import sys


def say(line: str) -> None:
    """Print a diagnostic line; a console that cannot show Czech gets "?" instead of a crash.

    A Windows console redirected to a file or pipe uses cp1252, which has no "ě" or "ř": a plain
    print() of a Czech timing line would fail the run analysis it reports on.
    """
    try:
        print(line, flush=True)
    except UnicodeEncodeError:
        encoding = getattr(sys.stdout, "encoding", None) or "ascii"
        print(line.encode(encoding, errors="replace").decode(encoding), flush=True)


def utf8_console() -> None:
    """Write UTF-8 to stdout and stderr, so Czech text survives a redirected Windows console."""
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if reconfigure is not None:
            reconfigure(encoding="utf-8", errors="replace")

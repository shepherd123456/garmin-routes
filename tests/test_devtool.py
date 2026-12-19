"""The dev zip (`uv run devtool zip`) never carries runs, tracks, caches or anything with places."""

from __future__ import annotations

from pathlib import Path

import pytest
from devtool import tool

ROOT = Path(__file__).resolve().parents[1]


@pytest.fixture(autouse=True)
def _configured() -> None:
    tool.configure(ROOT)


@pytest.mark.parametrize(
    "rel",
    [
        ".env",
        "web/.env.local",
        "run.fit",
        "examples/Morning_Run.FIT",
        "routes_2026/loop_1.gpx",
        "routes/index.html",
        "cache/overpass.json",
        "logs/web.log",
        "data/learning.sqlite",
        "jobs/abc/routes.geojson",
        "map.graphml",
        "garmin_routes.bundle",
        ".venv/Lib/site.py",
        "web/node_modules/react/index.js",
    ],
)
def test_private_files_stay_out(rel: str) -> None:
    assert tool._private(rel)


@pytest.mark.parametrize(
    "rel",
    [
        ".env.example",
        "pyproject.toml",
        "uv.lock",
        "src/garmin_routes/routing/loops.py",
        "src/garmin_routes/api/routers/routes.py",
        "web/src/pages/Routes/index.tsx",
        "web/package-lock.json",
        "tests/test_grdev.py",
        "docs/REFERENCE.md",
    ],
)
def test_the_source_goes_in(rel: str) -> None:
    assert not tool._private(rel)


def test_the_zip_list_has_the_lock_files_and_no_private_data() -> None:
    files = tool.zip_files(ROOT)
    # devtool itself comes back through uv.lock (a git dependency), not as a copy.
    assert "uv.lock" in files and "pyproject.toml" in files
    # devtool v0.1.0 adds its own sources even from .venv (request to product_search, 20. 12.):
    # code of the tool, no data. Everything else must pass the private list.
    own = "/site-packages/devtool/"
    assert not [f for f in files if tool._private(f) and own not in f]
    assert not [f for f in files if f.lower().endswith((".fit", ".gpx", ".sqlite"))]


def test_restore_notes_name_this_project() -> None:
    text = tool.restore_text(ROOT, history=False)
    assert "garmin_routes" in text
    assert "uv run garmin-routes-web" in text
    assert ".env.example" in text

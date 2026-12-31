"""Tests must not depend on the developer's machine: no AI gate, no .env, no ambient settings."""

from __future__ import annotations

import pytest

from garmin_routes.api.settings import Settings

# Every test is offline: app_kit refuses any connection that leaves this computer.
pytest_plugins = ["app_kit.testing"]

AI_ENV = (
    "GARMIN_AI_GATE_URL",
    "GARMIN_ROUTES_AI_GATE_TOKEN",
    "GARMIN_AI_GATE_TOKEN",
    "GARMIN_ROUTES_AI_ALLOW_PAID",
    "GARMIN_AI_ALLOW_PAID",
    "GARMIN_ROUTES_AI_NOTES_LOCAL",
    "GARMIN_AI_NOTES_LOCAL",
)


@pytest.fixture(autouse=True)
def _no_ambient_ai_gate(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in AI_ENV:
        monkeypatch.delenv(name, raising=False)
    # An empty address switches AI off, so no test can reach a gate running on this computer.
    monkeypatch.setenv("GARMIN_ROUTES_AI_GATE_URL", "")
    monkeypatch.setitem(Settings.model_config, "env_file", None)
    # Elevation tiles would be downloaded; tests that want elevation pass a fake source.
    monkeypatch.setenv("GARMIN_ROUTES_ELEVATION", "0")
    # State borders would be asked for at Overpass; tests that want them pass a fake source.
    monkeypatch.setenv("GARMIN_ROUTES_BORDERS", "0")
    # A real CARTO key in the developer's .env must not leak into the tests.
    monkeypatch.setenv("GARMIN_ROUTES_CARTO_KEY", "")

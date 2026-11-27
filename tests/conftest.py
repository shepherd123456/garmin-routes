"""Tests must not depend on the developer's machine: no model key from the environment or .env."""

from __future__ import annotations

import pytest

from garmin_routes.api.settings import Settings

LLM_ENV = (
    "GEMINI_API_KEY",
    "GARMIN_LLM_API_KEY",
    "GARMIN_ROUTES_LLM_API_KEY",
    "GARMIN_LLM_BASE_URL",
    "GARMIN_LLM_MODEL",
)


@pytest.fixture(autouse=True)
def _no_ambient_model_key(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in LLM_ENV:
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setitem(Settings.model_config, "env_file", None)

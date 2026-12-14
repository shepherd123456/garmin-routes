"""All AI goes through the local AI gate: no provider keys, URLs or SDKs in this project."""

from __future__ import annotations

import re
from pathlib import Path

SRC = Path(__file__).resolve().parents[1] / "src" / "garmin_routes"
FORBIDDEN = re.compile(
    r"generativelanguage\.googleapis|api\.openai\.com|api\.anthropic\.com|api\.groq\.com"
    r"|openrouter\.ai|import openai|import anthropic|google\.generativeai|from google import genai"
)
ALLOWED = {SRC / "tools" / "archive.py"}  # it searches archives for leaked keys


def test_the_project_has_no_ai_provider_of_its_own() -> None:
    offenders = [
        str(path.relative_to(SRC))
        for path in SRC.rglob("*.py")
        if path not in ALLOWED and FORBIDDEN.search(path.read_text(encoding="utf-8"))
    ]
    assert offenders == []

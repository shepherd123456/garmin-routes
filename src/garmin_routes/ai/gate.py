"""The only way garmin-routes reaches a language model: the local AI gate (ai_gate).

The client itself is the shared library gate-client (maintained by ai_gate): it keeps the gate's
rules (questions stay on this computer without a token, paid models never by default, Czech error
messages). This module only names the program and keeps what is ours: the hint how to start the
gate and the spending of this program.
"""

from __future__ import annotations

from typing import Any

import gate_client
from gate_client import (
    DEFAULT_URL,
    Answer,
    BadRequest,
    GateError,
    GateFailed,
    GateUnavailable,
    NotLocalError,
    Spending,
)
from gate_client.reads import available_models, spending

CLIENT = "garmin-routes"

GATE_DOWN_MESSAGE = (
    "AI brána neběží. Spusť ji ve vedlejším okně: cd ..\\ai_gate; uv run ai-gate serve"
)

# The answer type under the name the rest of the program uses.
GateAnswer = Answer

__all__ = [
    "CLIENT",
    "DEFAULT_URL",
    "GATE_DOWN_MESSAGE",
    "BadRequest",
    "Gate",
    "GateAnswer",
    "GateError",
    "GateFailed",
    "GateUnavailable",
    "NotLocalError",
    "Spending",
    "available_models",
    "summarize_economy",
]


class Gate(gate_client.Gate):
    """gate-client's Gate asking as this program (CLIENT)."""

    def __init__(self, url: str = DEFAULT_URL, **kwargs: Any) -> None:
        super().__init__(CLIENT, url, **kwargs)


def summarize_economy(economy: dict[str, Any] | None, today: str) -> tuple[Spending, Spending]:
    """(today, all days returned) for this program from a ``/api/ai/economy`` answer."""
    return spending(economy, CLIENT, today)

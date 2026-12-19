"""Our side of the AI gate: the program's name, no paid models by default, our spending.

How the gate's answers and errors are read is gate-client's job and tested there.
"""

from __future__ import annotations

import pytest
import requests
from gate_support import FakeResponse, answer, fake_gate

from garmin_routes.ai.gate import (
    Gate,
    GateUnavailable,
    NotLocalError,
    available_models,
    summarize_economy,
)

SCHEMA = {"type": "object"}


def test_a_question_names_the_client_and_never_asks_for_paid_models_by_default() -> None:
    gate, session = fake_gate(answer({"ok": 1}, model="groq/m1"))
    result = gate.ask("sys", "usr", SCHEMA, deadline_s=40, background=False)
    assert result.data == {"ok": 1} and result.model == "groq/m1" and result.provider == "groq"
    body = session.bodies[0]
    assert body["client"] == "garmin-routes" and body["allow_paid"] is False
    assert body["deadline_s"] == 40 and body["background"] is False
    # The HTTP timeout leaves room for the gate's own deadline error.
    assert session.calls[0][2]["read_s"] > 40


def test_paid_models_only_when_switched_on() -> None:
    gate, session = fake_gate(answer({}), allow_paid=True)
    gate.ask("s", "u", SCHEMA, quality="best")
    body = session.bodies[0]
    assert body["allow_paid"] is True and body["quality"] == "best"


def test_a_dead_gate_says_how_to_start_it() -> None:
    gate, _ = fake_gate(requests.ConnectionError("down"))
    with pytest.raises(GateUnavailable) as caught:
        gate.ask("s", "u", SCHEMA)
    assert "ai-gate serve" in caught.value.message


def test_busy_models_say_when_to_try_again() -> None:
    busy = FakeResponse(
        {"detail": {"kind": "unavailable", "reason": "rate_limit", "retry_after_s": 42}}, 503
    )
    gate, _ = fake_gate(busy)
    with pytest.raises(GateUnavailable) as caught:
        gate.ask("s", "u", SCHEMA)
    assert caught.value.retry_after_s == 42 and "42 s" in caught.value.message


def test_only_this_computer_without_a_token() -> None:
    with pytest.raises(NotLocalError):
        Gate("http://192.168.1.5:8000")
    Gate("http://localhost:8000")
    Gate("https://gate.example.com", token="t")


def test_health_and_economy_never_raise() -> None:
    gate, _ = fake_gate()
    assert gate.health() is None and gate.economy() is None


def test_spending_of_this_program_today_and_this_week() -> None:
    economy = {
        "days": [
            {"day": "2026-12-14", "clients": [
                {"client": "garmin-routes", "calls": 3, "paid_calls": 1, "tokens_in": 100,
                 "tokens_out": 50, "cost_usd": 0.01},
                {"client": "mail-story", "calls": 99, "cost_usd": 5},
            ]},
            {"day": "2026-12-13", "clients": [{"client": "garmin-routes", "calls": 2}]},
        ]
    }
    today, week = summarize_economy(economy, "2026-12-14")
    assert (today.calls, today.paid_calls, today.cost_usd) == (3, 1, 0.01)
    assert week.calls == 5 and week.tokens_in == 100
    assert summarize_economy(None, "2026-12-14")[0].calls == 0


def test_available_models_skips_paused_ones() -> None:
    health = {"chain": [
        {"available": True, "paused_until": None},
        {"available": True, "paused_until": "2026-12-14T10:00:00Z"},
        {"available": False},
        # Only for quality "best": ordinary requests never reach it.
        {"available": True, "paused_until": None, "in_chain": False},
    ]}
    assert available_models(health) == 1 and available_models(None) == 0

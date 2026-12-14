"""The AI gate client: request fields, error mapping and spending (all offline)."""

from __future__ import annotations

import pytest
import requests
from gate_support import FakeResponse, answer, fake_gate

from garmin_routes.ai.gate import (
    Gate,
    GateFailed,
    GateUnavailable,
    NotLocalError,
    available_models,
    summarize_economy,
)

SCHEMA = {"type": "object"}


def test_a_question_names_the_client_and_never_asks_for_paid_models_by_default() -> None:
    gate, session = fake_gate(answer({"ok": 1}, model="groq/m1"))
    result = gate.ask("sys", "usr", SCHEMA, deadline_s=40)
    assert result.data == {"ok": 1} and result.model == "groq/m1" and result.provider == "groq"
    body = session.bodies[0]
    assert body == {
        "system": "sys",
        "user": "usr",
        "schema": SCHEMA,
        "client": "garmin-routes",
        "deadline_s": 40,
        "background": False,
    }
    # The HTTP timeout leaves room for the gate's own deadline error.
    assert session.calls[0][2]["timeout"][1] > 40


def test_paid_models_only_when_switched_on_and_options_pass_through() -> None:
    gate, session = fake_gate(answer({}), allow_paid=True)
    gate.ask("s", "u", SCHEMA, quality="best", wait_s=5000, avoid_models=["a/b"],
             prefer_other_provider=True, max_output_tokens=500, temperature=0.1)
    body = session.bodies[0]
    assert body["allow_paid"] is True and body["quality"] == "best"
    assert body["wait_s"] == 1800  # the gate's maximum
    assert body["avoid_models"] == ["a/b"] and body["prefer_other_provider"] is True
    assert body["max_output_tokens"] == 500 and body["temperature"] == 0.1


def test_busy_models_say_when_to_try_again() -> None:
    busy = FakeResponse(
        {"detail": {"kind": "unavailable", "reason": "rate_limit", "retry_after_s": 42}}, 503
    )
    gate, _ = fake_gate(busy)
    with pytest.raises(GateUnavailable) as caught:
        gate.ask("s", "u", SCHEMA)
    assert caught.value.retry_after_s == 42 and caught.value.reason == "rate_limit"
    assert "42 s" in caught.value.message


def test_retry_after_header_is_a_fallback() -> None:
    busy = FakeResponse({"detail": {"kind": "unavailable"}}, 503, headers={"Retry-After": "600"})
    gate, _ = fake_gate(busy)
    with pytest.raises(GateUnavailable) as caught:
        gate.ask("s", "u", SCHEMA)
    assert caught.value.retry_after_s == 600 and "10 min" in caught.value.message


@pytest.mark.parametrize(
    ("response", "error"),
    [
        (requests.ConnectionError("down"), GateUnavailable),
        (FakeResponse({"detail": {"kind": "timeout", "reason": "deadline"}}, 502), GateUnavailable),
        (FakeResponse({"detail": {"kind": "failed"}}, 502), GateFailed),
        (FakeResponse({"detail": {"kind": "too_large", "max_request_tokens": 9}}, 413), GateFailed),
        (FakeResponse(ValueError("html"), 500), GateFailed),
        (FakeResponse({"data": "not an object"}), GateFailed),
    ],
)
def test_errors_are_mapped(response: object, error: type[Exception]) -> None:
    gate, _ = fake_gate(response)  # type: ignore[arg-type]
    with pytest.raises(error):
        gate.ask("s", "u", SCHEMA)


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

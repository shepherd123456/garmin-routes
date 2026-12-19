"""The AI gate in tests: gate-client's FakeGate behind the small helpers the tests use.

No test ever reaches the network: every question gets the next queued reply, in order.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

import requests
from gate_client.testing import FakeGate, json_response
from gate_client.transport import ConnectFailed, ReadTimedOut, Response, TransportError

from garmin_routes.ai.gate import DEFAULT_URL, Gate

# Both complete-json and its batch start with this: one queue keeps the replies in order.
_QUESTIONS = "/api/ai/complete-json"


@dataclass
class FakeResponse:
    """What the gate answers: a JSON payload with a status."""

    payload: Any
    status_code: int = 200
    headers: dict[str, str] | None = None

    def json(self) -> Any:
        return self.payload


def answer(data: dict[str, Any], model: str = "gemini/gemini-x") -> FakeResponse:
    return FakeResponse(
        {"data": data, "model": model, "provider": model.split("/")[0], "notes": []}
    )


def batch(*answers: FakeResponse, failed: list[dict[str, Any]] | None = None) -> FakeResponse:
    """The gate's batch answer for one question with the given opinions."""
    return FakeResponse(
        {"results": [{"id": "q", "answers": [a.json() for a in answers], "failed": failed or []}]}
    )


def _reply(item: FakeResponse | Exception) -> Response | TransportError:
    if isinstance(item, requests.Timeout):
        return ReadTimedOut("read timeout")
    if isinstance(item, Exception):
        return ConnectFailed("ConnectionRefusedError")
    return json_response(item.status_code, item.payload, item.headers)


class GateSession:
    """What the program sent to the fake gate."""

    def __init__(self, fake: FakeGate) -> None:
        self.fake = fake

    @property
    def calls(self) -> list[tuple[str, str, dict[str, Any]]]:
        return [
            (s.method, f"{DEFAULT_URL}{s.path}", {"json": s.body, "read_s": s.read_s})
            for s in self.fake.requests
        ]

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [s.body for s in self.fake.requests if s.method == "POST"]


def fake_gate(
    *posts: FakeResponse | Exception,
    gets: dict[str, FakeResponse | Exception] | None = None,
    **kwargs: Any,
) -> tuple[Gate, GateSession]:
    """A Gate whose questions get `posts` in order; health and economy come from `gets` or fail."""
    fake = FakeGate()
    for item in posts:
        fake.queue(_QUESTIONS, _reply(item))
    given = gets or {}

    def read(path: str) -> dict[str, Any] | None:
        item = given.get(path)
        return item.json() if isinstance(item, FakeResponse) else None

    fake.health = read("/api/ai/health")
    fake.economy = read("/api/ai/economy")
    return Gate(DEFAULT_URL, transport=fake, **kwargs), GateSession(fake)

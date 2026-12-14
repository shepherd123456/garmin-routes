"""A fake HTTP session standing in for the AI gate: no test ever reaches the network."""

from __future__ import annotations

from typing import Any

import requests

from garmin_routes.ai.gate import Gate


class FakeResponse:
    def __init__(
        self, payload: Any, status_code: int = 200, headers: dict[str, str] | None = None
    ) -> None:
        self._payload = payload
        self.status_code = status_code
        self.headers = headers or {}

    def json(self) -> Any:
        if isinstance(self._payload, Exception):
            raise self._payload
        return self._payload


def answer(data: dict[str, Any], model: str = "gemini/gemini-x") -> FakeResponse:
    return FakeResponse(
        {"data": data, "model": model, "provider": model.split("/")[0], "notes": []}
    )


def batch(*answers: FakeResponse, failed: list[dict[str, Any]] | None = None) -> FakeResponse:
    """The gate's batch answer for one question with the given opinions."""
    return FakeResponse(
        {"results": [{"id": "q", "answers": [a.json() for a in answers], "failed": failed or []}]}
    )


class FakeGateSession:
    """Answers POSTs from a queue (a response or an exception) and GETs from a path map."""

    def __init__(
        self,
        *posts: FakeResponse | Exception,
        gets: dict[str, FakeResponse | Exception] | None = None,
    ) -> None:
        self.posts = list(posts)
        self.gets = gets or {}
        self.calls: list[tuple[str, str, dict[str, Any]]] = []

    def post(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append(("POST", url, kwargs))
        if not self.posts:
            raise AssertionError("unexpected question to the gate")
        item = self.posts.pop(0)
        if isinstance(item, Exception):
            raise item
        return item

    def get(self, url: str, **kwargs: Any) -> FakeResponse:
        self.calls.append(("GET", url, kwargs))
        for path, item in self.gets.items():
            if url.endswith(path):
                if isinstance(item, Exception):
                    raise item
                return item
        raise requests.ConnectionError("nothing here")

    @property
    def bodies(self) -> list[dict[str, Any]]:
        return [kwargs["json"] for method, _, kwargs in self.calls if method == "POST"]


def fake_gate(*posts: FakeResponse | Exception, **kwargs: Any) -> tuple[Gate, FakeGateSession]:
    gets = kwargs.pop("gets", None)
    session = FakeGateSession(*posts, gets=gets)
    return Gate("http://127.0.0.1:8000", session=session, **kwargs), session

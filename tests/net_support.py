"""A fake for the polite fetcher (garmin_routes.net): the tests never touch the network."""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import pytest
from polite_fetch import FetchError, FetchResult

from garmin_routes import net

Reply = FetchResult | Exception | Callable[[str], FetchResult]


def answer(body: bytes | str, status: int = 200) -> FetchResult:
    raw = body.encode("utf-8") if isinstance(body, str) else body
    return FetchResult(
        url="", final_url="", status=status, text=raw.decode("utf-8", "replace"), content=raw
    )


def failure(kind: str, message: str = "failed") -> FetchError:
    return FetchError(message, kind=kind)


@dataclass
class FakeFetcher:
    """Same methods as SyncFetcher. `replies` are used one per call (the last one repeats)."""

    replies: list[Reply] = field(default_factory=list)
    calls: list[tuple[str, str, dict[str, Any]]] = field(default_factory=list)

    def _next(self, method: str, url: str, kw: dict[str, Any]) -> FetchResult:
        self.calls.append((method, url, kw))
        reply = self.replies[min(len(self.calls), len(self.replies)) - 1]
        if isinstance(reply, Exception):
            raise reply
        return reply(url) if callable(reply) else reply

    def get(self, url: str, **kw: Any) -> FetchResult:
        return self._next("GET", url, kw)

    def post(self, url: str, **kw: Any) -> FetchResult:
        return self._next("POST", url, kw)

    def download(self, url: str, path: str | Path, **kw: Any) -> Any:
        result = self._next("DOWNLOAD", url, {"path": Path(path), **kw})
        Path(path).write_bytes(result.content or b"")
        on_progress = kw.get("on_progress")
        if on_progress is not None:
            on_progress(len(result.content or b""), len(result.content or b""))
        return result

    @property
    def urls(self) -> list[str]:
        return [url for _method, url, _kw in self.calls]


def install(monkeypatch: pytest.MonkeyPatch, *replies: Reply) -> FakeFetcher:
    """Both of the app's fetchers (general and Overpass) become one fake."""
    fake = FakeFetcher(list(replies))
    monkeypatch.setattr(net, "fetcher", lambda: fake)
    monkeypatch.setattr(net, "overpass_fetcher", lambda: fake)
    return fake

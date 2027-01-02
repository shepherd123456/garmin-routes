"""The fake polite fetcher behind garmin_routes.net: the tests never touch the network."""

from __future__ import annotations

import pytest
from polite_fetch import FetchError, FetchResult
from polite_fetch.testing import FakeSyncFetcher, error, reply

from garmin_routes import net


def answer(body: bytes | str, status: int = 200) -> FetchResult:
    return reply(body, status=status)


def failure(kind: str, message: str = "failed") -> FetchError:
    return error(kind, message)


def install(
    monkeypatch: pytest.MonkeyPatch, *replies: FetchResult | Exception
) -> FakeSyncFetcher:
    """Both of the app's fetchers (general and Overpass) become one fake.

    `replies` are used one per call, whatever the address; the last one repeats.
    """
    fake = FakeSyncFetcher({"*": list(replies)}, config=net.make_config())
    monkeypatch.setattr(net, "fetcher", lambda: fake)
    monkeypatch.setattr(net, "overpass_fetcher", lambda: fake)
    return fake

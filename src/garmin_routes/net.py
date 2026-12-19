"""The polite HTTP clients of the app (shared polite-fetch library).

Elevation tiles (S3), the Geofabrik extract and Overpass all go through them, so robots.txt, the
pause between requests to one host and busy hosts are the library's job, not ours.
Tests replace `fetcher` and `overpass_fetcher` with fakes that have get, post and download.
"""

from __future__ import annotations

import threading
from importlib import metadata

from polite_fetch import FetchConfig, SyncFetcher

_FALLBACK_VERSION = "0.1.0"
_lock = threading.Lock()
_fetchers: dict[str, SyncFetcher] = {}


def _version() -> str:
    try:
        return metadata.version("garmin-routes")
    except metadata.PackageNotFoundError:
        return _FALLBACK_VERSION


# Official data sources, used by their own rules and not as web pages: robots.txt does not apply
# (owner's decision of 19. 12. 2026, product_search/docs/STAHOVANI_NAVRH.md). Geofabrik disallows
# *.osm.pbf for robots but offers it for download ("download responsibly": one file, ETag).
# Overpass (Disallow: /api/) allows at most 10 000 queries and 1 GB a day (OSM wiki, Overpass API).
ROBOTS_EXEMPT_HOSTS = ["download.geofabrik.de", "overpass-api.de", "overpass.private.coffee"]


def make_config(*, http2: bool = True) -> FetchConfig:
    """Settings for the downloads of the app. No contact address or personal data in the agent."""
    return FetchConfig(
        user_agent=f"garmin-routes/{_version()}",
        per_domain_delay_s=1.0,
        # One request may legitimately last long: an Overpass query runs up to 90 s on the server.
        request_timeout_s=120.0,
        max_retries=1,
        http2=http2,
        robots_exempt_hosts=list(ROBOTS_EXEMPT_HOSTS),
    )


def _get(name: str, http2: bool) -> SyncFetcher:
    with _lock:
        if name not in _fetchers:
            _fetchers[name] = SyncFetcher(make_config(http2=http2))
        return _fetchers[name]


def fetcher() -> SyncFetcher:
    """The process-wide fetcher for tiles and map extracts, created on first use."""
    return _get("default", True)


def overpass_fetcher() -> SyncFetcher:
    """Its own instance for Overpass: HTTP/1.1 only, the servers refuse HTTP/2 clients."""
    return _get("overpass", False)

"""OpenStreetMap Overpass graph loader using OSMnx, GraphML caching, and tenacity retries."""
from __future__ import annotations

import logging
import re
from collections.abc import Sequence
from pathlib import Path

import networkx as nx
import osmnx as ox
import requests
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from garmin_routes.config import OVERPASS_ENDPOINTS, USER_AGENT
from garmin_routes.exceptions import OverpassError
from garmin_routes.models import Coordinate

logger = logging.getLogger(__name__)

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
_STATUS_CODE_RE = re.compile(r"\b(429|502|503|504)\b")


def normalize_overpass_url(endpoint: str) -> str:
    """Convert an Overpass interpreter URL into the base URL expected by osmnx.settings.overpass_url."""
    cleaned = endpoint.strip().rstrip("/")
    if cleaned.endswith("/interpreter"):
        cleaned = cleaned[: -len("/interpreter")].rstrip("/")
    return cleaned


def _is_retryable_error(exc: BaseException) -> bool:
    """Return True if an exception represents HTTP 429/502/503/504."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, requests.exceptions.HTTPError) and current.response is not None:
            if current.response.status_code in _RETRYABLE_STATUS_CODES:
                return True
        status_code = getattr(current, "status_code", None)
        if status_code in _RETRYABLE_STATUS_CODES:
            return True
        if _STATUS_CODE_RE.search(str(current)):
            return True
        current = current.__cause__ or current.__context__
    return False


class OverpassClient:
    """Downloads walkable street networks via OSMnx with retries and endpoint fallback."""

    def __init__(
        self,
        endpoints: Sequence[str] = OVERPASS_ENDPOINTS,
        user_agent: str = USER_AGENT,
        # timeout_s: float = 180.0,
        timeout_s: int = 90,
        max_attempts: int = 3,
        backoff_min_s: float = 1.0,
        backoff_max_s: float = 16.0,
    ) -> None:
        self._endpoints = tuple(endpoints)
        self._user_agent = user_agent
        self._timeout_s = timeout_s
        self._max_attempts = max_attempts
        self._backoff_min_s = backoff_min_s
        self._backoff_max_s = backoff_max_s

    def fetch_walkable_graph(self, center: Coordinate, radius_m: int) -> nx.MultiDiGraph:
        """Download a walkable OSMnx MultiDiGraph around center within radius_m meters."""
        if not self._endpoints:
            raise OverpassError("Nejsou nakonfigurovany zadne Overpass endpointy.")

        prev_url = ox.settings.overpass_url
        prev_timeout = ox.settings.requests_timeout
        prev_user_agent = ox.settings.http_user_agent
        last_exc: Exception | None = None

        try:
            # ox.settings.requests_timeout = self._timeout_s
            ox.settings.requests_timeout = int(self._timeout_s)
            ox.settings.http_user_agent = self._user_agent

            for endpoint in self._endpoints:
                ox.settings.overpass_url = normalize_overpass_url(endpoint)
                retryer = Retrying(
                    retry=retry_if_exception(_is_retryable_error),
                    wait=wait_exponential(
                        multiplier=1,
                        min=self._backoff_min_s,
                        max=self._backoff_max_s,
                    ),
                    stop=stop_after_attempt(self._max_attempts),
                    reraise=True,
                )
                try:
                    return retryer(
                        ox.graph_from_point,
                        (center.lat, center.lon),
                        dist=radius_m,
                        network_type="walk",
                    )
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    logger.warning("Overpass %s failed: %s", endpoint, exc)
        finally:
            ox.settings.overpass_url = prev_url
            ox.settings.requests_timeout = prev_timeout
            ox.settings.http_user_agent = prev_user_agent

        raise OverpassError(f"Overpass nedostupny: {last_exc}") from last_exc


class OsmGraphLoader:
    """Loads walkable OSMnx graphs with local GraphML caching."""

    def __init__(self, client: OverpassClient | None = None) -> None:
        self._client = client or OverpassClient()

    def load(
        self,
        center: Coordinate,
        radius_m: int,
        cache_path: Path | str | None = None,
    ) -> nx.MultiDiGraph:
        """Load the street graph from GraphML cache or fetch it via Overpass."""
        cache = Path(cache_path) if cache_path else None
        if cache and cache.exists():
            logger.info("Nacitam mapu z cache: %s", cache)
            return ox.load_graphml(cache)

        logger.info("Stahuji pesi sit (okruh %d m), muze trvat az minutu...", radius_m)
        graph = self._client.fetch_walkable_graph(center, radius_m)
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            ox.save_graphml(graph, filepath=cache)
        return graph

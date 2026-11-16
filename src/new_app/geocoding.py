"""Geocoding support via coordinate parsing and Nominatim."""
from __future__ import annotations

import logging
import re
import time

import requests

from new_app.config import NOMINATIM_URL, USER_AGENT
from new_app.models import Coordinate

logger = logging.getLogger(__name__)

_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class NominatimGeocoder:
    """Resolves place names or 'lat, lon' strings into WGS84 coordinates."""

    def __init__(
        self,
        session: requests.Session | None = None,
        url: str = NOMINATIM_URL,
        user_agent: str = USER_AGENT,
        country_codes: str = "cz",
        rate_limit_s: float = 1.1,
        timeout_s: float = 30.0,
    ) -> None:
        self._session = session or requests.Session()
        self._session.headers.setdefault("User-Agent", user_agent)
        self._url = url
        self._country_codes = country_codes
        self._rate_limit_s = rate_limit_s
        self._timeout_s = timeout_s
        self._last_request_ts = 0.0

    def geocode(self, query: str) -> Coordinate | None:
        """Resolve a coordinate string or place query into a Coordinate."""
        match = _COORD_RE.match(query)
        if match:
            return Coordinate(lat=float(match.group(1)), lon=float(match.group(2)))

        elapsed = time.monotonic() - self._last_request_ts
        if self._last_request_ts > 0 and elapsed < self._rate_limit_s:
            time.sleep(self._rate_limit_s - elapsed)

        try:
            self._last_request_ts = time.monotonic()
            response = self._session.get(
                self._url,
                params={
                    "q": query,
                    "format": "json",
                    "limit": 1,
                    "countrycodes": self._country_codes,
                },
                timeout=self._timeout_s,
            )
            response.raise_for_status()
            results = response.json()
            if not results:
                raise ValueError("nic nenalezeno")
            return Coordinate(lat=float(results[0]["lat"]), lon=float(results[0]["lon"]))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Nepodarilo se najit '%s': %s", query, exc)
            return None

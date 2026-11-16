"""Geocoding support via coordinate parsing and geopy Nominatim."""
from __future__ import annotations

import logging
import re
from urllib.parse import urlparse

from geopy.extra.rate_limiter import RateLimiter
from geopy.geocoders import Nominatim

from garmin_routes.config import NOMINATIM_URL, USER_AGENT
from garmin_routes.models import Coordinate

logger = logging.getLogger(__name__)

_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


class NominatimGeocoder:
    """Resolves place names or 'lat, lon' strings into WGS84 coordinates."""

    def __init__(
        self,
        url: str = NOMINATIM_URL,
        user_agent: str = USER_AGENT,
        country_codes: str = "cz",
        rate_limit_s: float = 1.1,
        timeout_s: float = 30.0,
        geolocator: Nominatim | None = None,
    ) -> None:
        parsed = urlparse(url)
        domain = parsed.netloc or "nominatim.openstreetmap.org"
        scheme = parsed.scheme or "https"
        self._country_codes = country_codes
        self._geolocator = geolocator or Nominatim(
            user_agent=user_agent,
            domain=domain,
            scheme=scheme,
            timeout=timeout_s,
        )
        self._geocode = RateLimiter(
            self._geolocator.geocode,
            min_delay_seconds=rate_limit_s,
            max_retries=2,
            error_wait_seconds=2.0,
            swallow_exceptions=False,
        )

    def geocode(self, query: str) -> Coordinate | None:
        """Resolve a coordinate string or place query into a Coordinate."""
        match = _COORD_RE.match(query)
        if match:
            return Coordinate(lat=float(match.group(1)), lon=float(match.group(2)))

        try:
            location = self._geocode(query, country_codes=self._country_codes)
            if location is None:
                raise ValueError("nic nenalezeno")
            return Coordinate(lat=float(location.latitude), lon=float(location.longitude))
        except Exception as exc:  # noqa: BLE001
            logger.warning("Nepodarilo se najit '%s': %s", query, exc)
            return None

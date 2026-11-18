"""Geocoding support via coordinate parsing and geopy Nominatim."""
from __future__ import annotations

import logging
import re
from dataclasses import dataclass
from urllib.parse import urlparse

from geopy.extra.rate_limiter import RateLimiter
from geopy.geocoders import Nominatim

from garmin_routes.config import NOMINATIM_URL, USER_AGENT
from garmin_routes.models import Coordinate

logger = logging.getLogger(__name__)

_COORD_RE = re.compile(r"^\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*$")


@dataclass(frozen=True, slots=True)
class GeocodingResult:
    """Resolved coordinate together with human-readable address and country code."""

    coord: Coordinate
    display_name: str
    country_code: str | None = None


class NominatimGeocoder:
    """Resolves place names or 'lat, lon' strings into WGS84 coordinates."""

    def __init__(
        self,
        url: str = NOMINATIM_URL,
        user_agent: str = USER_AGENT,
        country_codes: str | None = None,
        rate_limit_s: float = 1.1,
        timeout_s: float = 30.0,
        geolocator: Nominatim | None = None,
    ) -> None:
        parsed = urlparse(url)
        domain = parsed.netloc or "nominatim.openstreetmap.org"
        scheme = parsed.scheme or "https"
        self._country_codes = country_codes.strip().lower() if country_codes else None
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

    def geocode_with_details(self, query: str) -> GeocodingResult | None:
        """Resolve a coordinate string or place query into GeocodingResult."""
        match = _COORD_RE.match(query)
        if match:
            coord = Coordinate(lat=float(match.group(1)), lon=float(match.group(2)))
            return GeocodingResult(
                coord=coord,
                display_name=f"{coord.lat:.5f}, {coord.lon:.5f}",
                country_code=self._country_codes,
            )

        try:
            kwargs: dict[str, object] = {"addressdetails": True}
            if self._country_codes:
                kwargs["country_codes"] = self._country_codes
            location = self._geocode(query, **kwargs)
            if location is None:
                raise ValueError("no results found")

            raw = getattr(location, "raw", None) or {}
            address = raw.get("address") or {}
            cc = address.get("country_code")
            country_code = str(cc).strip().lower() if cc else None
            display_name = getattr(location, "address", None) or query
            return GeocodingResult(
                coord=Coordinate(lat=float(location.latitude), lon=float(location.longitude)),
                display_name=str(display_name),
                country_code=country_code,
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to geocode '%s': %s", query, exc)
            return None

    def search(self, query: str, limit: int = 5) -> list[GeocodingResult]:
        """Resolve a coordinate string or place query into up to `limit` results."""
        cleaned = query.strip()
        if not cleaned or limit <= 0:
            return []

        match = _COORD_RE.match(cleaned)
        if match:
            coord = Coordinate(lat=float(match.group(1)), lon=float(match.group(2)))
            return [
                GeocodingResult(
                    coord=coord,
                    display_name=f"{coord.lat:.5f}, {coord.lon:.5f}",
                    country_code=self._country_codes,
                )
            ]

        try:
            kwargs: dict[str, object] = {
                "addressdetails": True,
                "exactly_one": False,
                "limit": limit,
            }
            if self._country_codes:
                kwargs["country_codes"] = self._country_codes
            locations = self._geocode(cleaned, **kwargs)
            if not locations:
                return []
            if not isinstance(locations, list):
                locations = [locations]

            results: list[GeocodingResult] = []
            for location in locations[:limit]:
                raw = getattr(location, "raw", None) or {}
                address = raw.get("address") or {}
                cc = address.get("country_code")
                country_code = str(cc).strip().lower() if cc else None
                display_name = getattr(location, "address", None) or cleaned
                results.append(
                    GeocodingResult(
                        coord=Coordinate(
                            lat=float(location.latitude),
                            lon=float(location.longitude),
                        ),
                        display_name=str(display_name),
                        country_code=country_code,
                    )
                )
            return results
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to search geocode '%s': %s", query, exc)
            return []

    def geocode(self, query: str) -> Coordinate | None:
        """Resolve a coordinate string or place query into a Coordinate."""
        result = self.geocode_with_details(query)
        return result.coord if result is not None else None

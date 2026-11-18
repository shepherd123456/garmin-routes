"""Geocoding endpoint with global lock, rate limiting, and in-memory cache."""
from __future__ import annotations

import threading
import time
from typing import Annotated

from fastapi import APIRouter, Depends, Request

from garmin_routes.api.runner_protocol import GeocoderProtocol
from garmin_routes.api.schemas import GeocodeCandidate, GeocodeRequest
from garmin_routes.geocoding import NominatimGeocoder

router = APIRouter(prefix="/api", tags=["geocode"])


class GeocodeService:
    """Wraps a geocoder with a global lock, 1 req/s rate limit, and in-memory cache."""

    def __init__(
        self,
        geocoder: GeocoderProtocol | None = None,
        min_interval_s: float = 1.0,
    ) -> None:
        self._base_geocoder = geocoder
        self._min_interval_s = min_interval_s
        self._lock = threading.Lock()
        self._last_request_ts: float | None = None
        self._cache: dict[tuple[str, str], list[GeocodeCandidate]] = {}

    def search(self, query: str, country: str | None = None) -> list[GeocodeCandidate]:
        cache_key = (query.strip().lower(), (country or "").strip().lower())
        with self._lock:
            cached = self._cache.get(cache_key)
            if cached is not None:
                return list(cached)

            if self._last_request_ts is not None and self._min_interval_s > 0:
                elapsed = time.monotonic() - self._last_request_ts
                if elapsed < self._min_interval_s:
                    time.sleep(self._min_interval_s - elapsed)

            geocoder = self._resolve_geocoder(country)
            self._last_request_ts = time.monotonic()
            raw_results = geocoder.search(query, limit=5)

            candidates = [
                GeocodeCandidate(
                    label=item.display_name,
                    lat=item.coord.lat,
                    lon=item.coord.lon,
                    country_code=item.country_code,
                )
                for item in raw_results[:5]
            ]
            self._cache[cache_key] = candidates
            return list(candidates)

    def _resolve_geocoder(self, country: str | None) -> GeocoderProtocol:
        if self._base_geocoder is not None:
            return self._base_geocoder
        return NominatimGeocoder(country_codes=country)


def get_geocode_service(request: Request) -> GeocodeService:
    return request.app.state.geocode_service


@router.post(
    "/geocode",
    response_model=list[GeocodeCandidate],
    operation_id="geocode_search",
)
def geocode_search(
    payload: GeocodeRequest,
    service: Annotated[GeocodeService, Depends(get_geocode_service)],
) -> list[GeocodeCandidate]:
    """Search up to 5 place candidates via Nominatim (on explicit submit only)."""
    return service.search(query=payload.query, country=payload.country)

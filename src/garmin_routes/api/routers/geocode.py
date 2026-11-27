"""Geocoding endpoint with global lock, rate limiting, and in-memory cache."""
from __future__ import annotations

import threading
import time
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status

from garmin_routes.api.public import MSG_TOO_MANY_SEARCHES, request_ip
from garmin_routes.api.runner_protocol import GeocoderProtocol
from garmin_routes.api.schemas import GeocodeCandidate, GeocodeRequest
from garmin_routes.config import USER_AGENT
from garmin_routes.geocoding import NominatimGeocoder

router = APIRouter(prefix="/api", tags=["geocode"])

# Nominatim's usage policy: cache results (we keep them a day) and identify the app.
CACHE_TTL_S = 24 * 3600.0
CACHE_MAX_ENTRIES = 500


def geocode_user_agent(contact: str | None) -> str:
    """The base User-Agent, with the operator's contact address when one is configured."""
    if not contact:
        return USER_AGENT
    return f"garmin-routes/0.1.0 ({contact.strip()})"


class GeocodeService:
    """Wraps a geocoder with a global lock, 1 req/s rate limit, and in-memory cache."""

    def __init__(
        self,
        geocoder: GeocoderProtocol | None = None,
        min_interval_s: float = 1.0,
        user_agent: str = USER_AGENT,
        cache_ttl_s: float = CACHE_TTL_S,
    ) -> None:
        self._user_agent = user_agent
        self._cache_ttl_s = cache_ttl_s
        self._base_geocoder = geocoder
        self._min_interval_s = min_interval_s
        self._lock = threading.Lock()
        self._last_request_ts: float | None = None
        self._cache: dict[tuple[str, str], tuple[float, list[GeocodeCandidate]]] = {}

    def search(self, query: str, country: str | None = None) -> list[GeocodeCandidate]:
        cache_key = (query.strip().lower(), (country or "").strip().lower())
        with self._lock:
            now = time.monotonic()
            cached = self._cache.get(cache_key)
            if cached is not None and now - cached[0] < self._cache_ttl_s:
                return list(cached[1])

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
            self._store(cache_key, candidates)
            return list(candidates)

    def _store(self, key: tuple[str, str], candidates: list[GeocodeCandidate]) -> None:
        now = time.monotonic()
        if len(self._cache) >= CACHE_MAX_ENTRIES:
            expired = [k for k, (ts, _) in self._cache.items() if now - ts >= self._cache_ttl_s]
            for old in expired or [min(self._cache, key=lambda k: self._cache[k][0])]:
                del self._cache[old]
        self._cache[key] = (now, candidates)

    def _resolve_geocoder(self, country: str | None) -> GeocoderProtocol:
        if self._base_geocoder is not None:
            return self._base_geocoder
        return NominatimGeocoder(user_agent=self._user_agent, country_codes=country)


def get_geocode_service(request: Request) -> GeocodeService:
    return request.app.state.geocode_service


@router.post(
    "/geocode",
    response_model=list[GeocodeCandidate],
    operation_id="geocode_search",
)
def geocode_search(
    payload: GeocodeRequest,
    request: Request,
    service: Annotated[GeocodeService, Depends(get_geocode_service)],
) -> list[GeocodeCandidate]:
    """Search up to 5 place candidates via Nominatim (on explicit submit only)."""
    settings = request.app.state.settings
    if settings.public:
        limiter = request.app.state.geocode_limiter
        if not limiter.allow(request_ip(request, settings)):
            raise HTTPException(
                status_code=status.HTTP_429_TOO_MANY_REQUESTS, detail=MSG_TOO_MANY_SEARCHES
            )
    return service.search(query=payload.query, country=payload.country)

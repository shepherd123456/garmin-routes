"""Public mode: limits, client IP, rate limiting and the guards behind the tunnel setup.

Public mode (GARMIN_PUBLIC=1) is for sharing the app with a few friends through a tunnel from
one's own PC. It switches off everything that touches personal run data and keeps strangers
from queueing endless work on that PC.
"""

from __future__ import annotations

import json
import logging
import re
import threading
import time
from collections import defaultdict, deque
from contextlib import AbstractContextManager, nullcontext
from pathlib import Path

from fastapi import HTTPException, Request

from garmin_routes.api.schemas import JobCreateRequest, JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.config import GEOFABRIK_REGIONS

logger = logging.getLogger(__name__)

MAX_QUEUED_JOBS = 3
MAX_KM = 20.0
MAX_STEPS = 3
MAX_VARIANTS = 2
MAX_RADIUS_M = 12_000
GEOCODE_PER_MINUTE = 20
# A job that has said "queued" or "running" for this long died with its process.
STALE_JOB_S = 3 * 3600.0

MSG_BUSY = "Teď se počítá jiná trasa, zkus to za chvíli."
MSG_NO_TILES = "Pro tuto oblast zatím nemáme mapová data."
MSG_TOO_MANY_SEARCHES = "Příliš mnoho hledání najednou, zkus to za chvíli."
MSG_TOO_MANY_LOGINS = "Příliš mnoho pokusů o přihlášení, zkus to za chvíli."
MSG_GENERIC_ERROR = "Něco se pokazilo. Zkus to prosím znovu."

_JOB_LOCK = threading.Lock()


class SlidingWindowLimiter:
    """At most `limit` hits per `window_s` seconds for each key (in memory, thread-safe)."""

    def __init__(self, limit: int, window_s: float = 60.0) -> None:
        self._limit = limit
        self._window_s = window_s
        self._hits: dict[str, deque[float]] = defaultdict(deque)
        self._lock = threading.Lock()

    def _trim(self, key: str, now: float) -> deque[float]:
        hits = self._hits[key]
        while hits and now - hits[0] >= self._window_s:
            hits.popleft()
        if not hits:
            self._hits.pop(key, None)
            return self._hits[key]
        return hits

    def allow(self, key: str) -> bool:
        """Count one hit; False when the key is over its limit."""
        now = time.monotonic()
        with self._lock:
            hits = self._trim(key, now)
            if len(hits) >= self._limit:
                return False
            hits.append(now)
            return True

    def is_blocked(self, key: str) -> bool:
        """True when the key has used up its hits, without counting another one."""
        with self._lock:
            return len(self._trim(key, time.monotonic())) >= self._limit


def client_ip(headers: dict[str, str] | None, peer: str | None, public: bool) -> str:
    """The address of the caller.

    X-Forwarded-For is believed only in public mode, where one tunnel hop sits in front of the
    app and appends the address it saw as the last entry. Anything the caller put in front of
    that is ignored. Without a tunnel the header is just a claim by the client.
    """
    if public and headers:
        entries = [part.strip() for part in headers.get("x-forwarded-for", "").split(",")]
        entries = [part for part in entries if part]
        if entries:
            return entries[-1][:64]
    return peer or "unknown"


def request_ip(request: Request, settings: Settings) -> str:
    headers = {key.lower(): value for key, value in request.headers.items()}
    return client_ip(headers, request.client.host if request.client else None, settings.public_mode)


# ---------------------------------------------------------------- job admission


def count_active_jobs(jobs_dir: Path) -> tuple[int, int]:
    """How many jobs are running and how many are queued, by their status.json files."""
    running = queued = 0
    if not jobs_dir.is_dir():
        return 0, 0
    now = time.time()
    for entry in jobs_dir.iterdir():
        status_file = entry / "status.json"
        try:
            if now - status_file.stat().st_mtime > STALE_JOB_S:
                continue
            state = json.loads(status_file.read_text(encoding="utf-8")).get("state")
        except (OSError, ValueError):
            continue
        if state == "running":
            running += 1
        elif state == "queued":
            queued += 1
    return running, queued


def check_job_request(settings: Settings, payload: JobCreateRequest) -> None:
    """Reject a job that asks for more than public mode allows (422, 400 or 429)."""
    if payload.max_km > MAX_KM:
        raise _reject(422, f"Ve veřejném režimu je nejdelší trasa {MAX_KM:.0f} km.")
    if payload.steps > MAX_STEPS:
        raise _reject(422, f"Ve veřejném režimu jsou nejvýš {MAX_STEPS} délkové kroky.")
    if payload.variants > MAX_VARIANTS:
        raise _reject(422, f"Ve veřejném režimu jsou nejvýš {MAX_VARIANTS} varianty na krok.")
    if payload.radius_m is not None and payload.radius_m > MAX_RADIUS_M:
        raise _reject(422, f"Ve veřejném režimu je největší okruh mapy {MAX_RADIUS_M} m.")
    if not _tiles_are_built(settings, payload):
        raise _reject(400, MSG_NO_TILES)
    _running, queued = count_active_jobs(settings.jobs_dir)
    # One worker runs one job at a time; the rest wait in the queue, and the queue is short.
    if queued >= MAX_QUEUED_JOBS:
        raise _reject(429, MSG_BUSY)


def _tiles_are_built(settings: Settings, payload: JobCreateRequest) -> bool:
    """Same rule as the worker, so a job never starts a download in public mode.

    A start picked on the map or typed as coordinates has no country: like the worker, look for
    built tiles that cover the area.
    """
    country_code = payload.start.country_code
    if not country_code:
        from garmin_routes.extract import OsmTileStore
        from garmin_routes.models import Coordinate

        radius_m = payload.radius_m or int(round(0.6 * payload.max_km * 1000))
        center = Coordinate(lat=payload.start.lat, lon=payload.start.lon)
        return OsmTileStore(settings.data_dir).find_tile_dir_for_area(center, radius_m) is not None
    entry = GEOFABRIK_REGIONS.get(country_code.strip().lower())
    if entry is None:
        return False
    slug = entry[0].strip("/").replace("/", "_")
    return (settings.tiles_dir / slug / "manifest.json").is_file()


def _reject(status_code: int, detail: str) -> HTTPException:
    return HTTPException(status_code=status_code, detail=detail)


def job_admission(settings: Settings) -> AbstractContextManager[object]:
    """Holds the lock that makes "count the queue, then add to it" one step in public mode."""
    return _JOB_LOCK if settings.public_mode else nullcontext()


# ---------------------------------------------------------------- error text


_PATHLIKE = re.compile(r"[\\/]|Traceback|\.py\b")


def safe_status(settings: Settings, job_status: JobStatus) -> JobStatus:
    """In public mode an error text that could show a path is replaced by a generic one."""
    if not settings.public_mode or job_status.state != "error":
        return job_status
    unsafe = any(
        text and _PATHLIKE.search(text) for text in (job_status.message, job_status.error)
    )
    if not unsafe:
        return job_status
    return job_status.model_copy(update={"message": MSG_GENERIC_ERROR, "error": MSG_GENERIC_ERROR})


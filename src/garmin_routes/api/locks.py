"""Per-country tile-cache locks and Geofabrik region resolution helpers."""
from __future__ import annotations

import os
import re
import threading
import time
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from garmin_routes.config import GEOFABRIK_REGIONS

_REGION_PATH_RE = re.compile(r"^[a-z0-9_-]+(?:/[a-z0-9_-]+)+$")
_IN_PROCESS_GUARD = threading.Lock()
_IN_PROCESS_LOCKS: dict[str, threading.Lock] = {}


def _get_thread_lock(key: str) -> threading.Lock:
    with _IN_PROCESS_GUARD:
        lock = _IN_PROCESS_LOCKS.get(key)
        if lock is None:
            lock = threading.Lock()
            _IN_PROCESS_LOCKS[key] = lock
        return lock


def _acquire_file_lock(handle: object, blocking: bool) -> bool:
    fd = handle.fileno()  # type: ignore[attr-defined]
    if os.name == "nt":
        import msvcrt

        mode = msvcrt.LK_NBLCK
        while True:
            try:
                msvcrt.locking(fd, mode, 1)
                return True
            except OSError:
                if not blocking:
                    return False
                time.sleep(0.25)
    else:
        import fcntl

        flags = fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB)
        try:
            fcntl.flock(fd, flags)
            return True
        except BlockingIOError:
            return False


def _release_file_lock(handle: object) -> None:
    fd = handle.fileno()  # type: ignore[attr-defined]
    if os.name == "nt":
        import msvcrt

        try:
            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        except OSError:
            pass
    else:
        import fcntl

        fcntl.flock(fd, fcntl.LOCK_UN)


@contextmanager
def country_build_lock(
    tiles_dir: Path,
    country_slug: str,
    blocking: bool = True,
) -> Iterator[bool]:
    """Serialize tile-cache builds per country across threads and processes."""
    tiles_dir.mkdir(parents=True, exist_ok=True)
    lock_path = tiles_dir / f".{country_slug}.build.lock"
    thread_lock = _get_thread_lock(str(lock_path.resolve()))

    if not thread_lock.acquire(blocking=blocking):
        yield False
        return

    handle = None
    locked = False
    try:
        handle = lock_path.open("a+b")
        locked = _acquire_file_lock(handle, blocking=blocking)
        yield locked
    finally:
        if handle is not None:
            if locked:
                _release_file_lock(handle)
            handle.close()
        thread_lock.release()


def resolve_country_region(country: str) -> tuple[str, str, str]:
    """Resolve country code, region path, or slug into (slug, region_path, approx_size)."""
    cleaned = country.strip().strip("/")
    if not cleaned or ".." in cleaned:
        raise ValueError(f"Invalid country or region: {country!r}")

    lowered = cleaned.lower()
    if lowered in GEOFABRIK_REGIONS:
        region_path, approx_size = GEOFABRIK_REGIONS[lowered]
        return region_path.replace("/", "_"), region_path, approx_size

    for region_path, approx_size in GEOFABRIK_REGIONS.values():
        if region_path.replace("/", "_") == lowered:
            return lowered, region_path, approx_size

    if _REGION_PATH_RE.fullmatch(lowered):
        return lowered.replace("/", "_"), lowered, "unknown size"

    raise ValueError(
        f"Unsupported country or Geofabrik region {country!r}. "
        f"Supported codes: {', '.join(sorted(GEOFABRIK_REGIONS))}"
    )

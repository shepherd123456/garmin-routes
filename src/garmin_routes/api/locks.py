"""Per-country tile-cache lock and Geofabrik region resolution helpers."""
from __future__ import annotations

import re
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

from app_kit import jsonfile

from garmin_routes.config import GEOFABRIK_REGIONS

_REGION_PATH_RE = re.compile(r"^[a-z0-9_-]+(?:/[a-z0-9_-]+)+$")
# A build may take tens of minutes; a blocked caller waits for the one before it.
_BUILD_WAIT_S = 4 * 3600.0


@contextmanager
def country_build_lock(
    tiles_dir: Path,
    country_slug: str,
    blocking: bool = True,
) -> Iterator[bool]:
    """Serialize tile-cache builds per country across threads and processes.

    Yields True when held; with `blocking=False` yields False if someone else builds.
    """
    with jsonfile.locked(
        tiles_dir / f"{country_slug}.build", wait_s=_BUILD_WAIT_S if blocking else None
    ) as held:
        yield held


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

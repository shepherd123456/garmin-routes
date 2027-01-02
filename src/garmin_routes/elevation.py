"""Ascent and descent of a route from free SRTM elevation tiles (1 x 1 degree, HGT format).

Tiles come from the open terrain tiles on AWS (Mapzen "skadi", no key) and are cached on disk.
Elevation is a nicety: when a tile cannot be had, the route simply has no ascent.
"""

from __future__ import annotations

import gzip
import logging
import math
import os
import threading
import time
from collections import OrderedDict
from collections.abc import Callable, Sequence
from pathlib import Path

import numpy as np

from garmin_routes import net

logger = logging.getLogger(__name__)

TILE_URL = "https://elevation-tiles-prod.s3.amazonaws.com/skadi/{ns}/{name}.hgt.gz"
RETRY_AFTER_FAILURE_S = 600.0  # a failed tile is not asked for again within ten minutes
MEMORY_TILES = 4
VOID = -32768
SAMPLE_STEP_M = 25.0
SMOOTH_SAMPLES = 5  # ~100 m moving average: SRTM noise would otherwise add fake climbing
CLIMB_THRESHOLD_M = 3.0  # hysteresis: smaller ups and downs are noise, not hills
ENV_SWITCH = "GARMIN_ROUTES_ELEVATION"

Fetch = Callable[[str], bytes]


def enabled() -> bool:
    """Elevation is on unless GARMIN_ROUTES_ELEVATION=0 (the tests switch it off)."""
    return os.environ.get(ENV_SWITCH, "1").strip().lower() not in ("0", "false", "no", "off")


def tile_name(lat: float, lon: float) -> str:
    """The HGT tile holding a point, e.g. N49E017 (named after its south-west corner)."""
    la, lo = math.floor(lat), math.floor(lon)
    return f"{'N' if la >= 0 else 'S'}{abs(la):02d}{'E' if lo >= 0 else 'W'}{abs(lo):03d}"


def _download(name: str) -> bytes:
    url = TILE_URL.format(ns=name[:3], name=name)
    response = net.fetcher().get(url)
    if not response.ok or response.content is None:
        raise OSError(f"HTTP {response.status} for elevation tile {name}")
    return response.content


class ElevationSource:
    """Elevation in metres at any point, from cached HGT tiles."""

    def __init__(self, cache_dir: Path, fetch: Fetch | None = None) -> None:
        self._dir = cache_dir / "elevation"
        self._fetch = fetch or _download
        self._tiles: OrderedDict[str, np.ndarray | None] = OrderedDict()
        self._failed: dict[str, float] = {}
        self._lock = threading.Lock()

    def _load(self, name: str) -> np.ndarray | None:
        path = self._dir / f"{name}.hgt.gz"
        if not path.is_file():
            if time.monotonic() - self._failed.get(name, -math.inf) < RETRY_AFTER_FAILURE_S:
                return None
            try:
                data = self._fetch(name)
            except Exception as exc:  # noqa: BLE001 - no elevation is better than no route
                logger.warning("Elevation tile %s not available: %s", name, exc)
                self._failed[name] = time.monotonic()
                return None
            self._dir.mkdir(parents=True, exist_ok=True)
            tmp = path.with_suffix(".tmp")
            tmp.write_bytes(data)
            tmp.replace(path)
        try:
            raw = gzip.decompress(path.read_bytes())
        except (OSError, EOFError) as exc:
            logger.warning("Elevation tile %s is damaged, removing it: %s", name, exc)
            path.unlink(missing_ok=True)
            return None
        side = math.isqrt(len(raw) // 2)
        if side * side * 2 != len(raw) or side < 2:
            logger.warning("Elevation tile %s has an unexpected size", name)
            return None
        grid = np.frombuffer(raw, dtype=">i2").reshape(side, side).astype(np.float32)
        grid[grid == VOID] = np.nan
        return grid

    def _tile(self, name: str) -> np.ndarray | None:
        with self._lock:
            if name in self._tiles:
                self._tiles.move_to_end(name)
                return self._tiles[name]
            grid = self._load(name)
            if grid is not None or name not in self._failed:
                self._tiles[name] = grid
                while len(self._tiles) > MEMORY_TILES:
                    self._tiles.popitem(last=False)
            return grid

    def at(self, lat: float, lon: float) -> float | None:
        """Bilinear elevation at a point, or None without data."""
        grid = self._tile(tile_name(lat, lon))
        if grid is None:
            return None
        side = grid.shape[0] - 1
        # Rows run from the north edge down, columns from the west edge east.
        row = (math.floor(lat) + 1 - lat) * side
        col = (lon - math.floor(lon)) * side
        r0, c0 = min(int(row), side - 1), min(int(col), side - 1)
        fr, fc = row - r0, col - c0
        cell = grid[r0 : r0 + 2, c0 : c0 + 2]
        value = (
            cell[0, 0] * (1 - fr) * (1 - fc)
            + cell[0, 1] * (1 - fr) * fc
            + cell[1, 0] * fr * (1 - fc)
            + cell[1, 1] * fr * fc
        )
        return None if math.isnan(value) else float(value)


def _segment_m(a: tuple[float, float], b: tuple[float, float]) -> float:
    """Length in metres of a short segment between two (lon, lat) points."""
    kx = 111_320.0 * math.cos(math.radians((a[1] + b[1]) / 2))
    return math.hypot((b[0] - a[0]) * kx, (b[1] - a[1]) * 110_540.0)


def line_length_m(coords: Sequence[tuple[float, float]]) -> float:
    """Length of a (lon, lat) line in the measure of resample()."""
    return sum(_segment_m(a, b) for a, b in zip(coords, coords[1:], strict=False))


def resample(coords: Sequence[tuple[float, float]], step_m: float = SAMPLE_STEP_M) -> list[
    tuple[float, float]
]:
    """Points (lon, lat) every step_m metres along a line, both ends included."""
    if len(coords) < 2:
        return list(coords)
    out = [coords[0]]
    carry = 0.0
    for (lon0, lat0), (lon1, lat1) in zip(coords, coords[1:], strict=False):
        seg = _segment_m((lon0, lat0), (lon1, lat1))
        pos = step_m - carry
        while pos <= seg:
            f = pos / seg
            out.append((lon0 + (lon1 - lon0) * f, lat0 + (lat1 - lat0) * f))
            pos += step_m
        carry = (carry + seg) % step_m if seg > 0 else carry
    if out[-1] != coords[-1]:
        out.append(coords[-1])
    return out


def smoothed(heights: Sequence[float]) -> np.ndarray:
    """Heights without the noise of SRTM: a moving average of SMOOTH_SAMPLES."""
    values = np.asarray(heights, dtype=float)
    if values.size == 0:
        return values
    window = min(SMOOTH_SAMPLES, values.size)
    kernel = np.ones(window) / window
    padded = np.pad(values, (window // 2, window - 1 - window // 2), mode="edge")
    return np.convolve(padded, kernel, mode="valid")


def climb(heights: Sequence[float]) -> tuple[float, float]:
    """Total ascent and descent in metres, smoothed and with a small hysteresis."""
    smooth = smoothed(heights)
    if smooth.size < 2:
        return 0.0, 0.0
    ascent = descent = 0.0
    anchor = smooth[0]
    for value in smooth[1:]:
        if value - anchor >= CLIMB_THRESHOLD_M:
            ascent += value - anchor
            anchor = value
        elif anchor - value >= CLIMB_THRESHOLD_M:
            descent += anchor - value
            anchor = value
    return ascent, descent


def route_heights(
    source: ElevationSource, coords: Sequence[tuple[float, float]]
) -> list[float] | None:
    """Raw heights of the resample() points of a (lon, lat) line; None when a tile is missing."""
    heights = []
    for lon, lat in resample(coords):
        value = source.at(lat, lon)
        if value is None:
            return None
        heights.append(value)
    return heights


def route_climb(
    source: ElevationSource, coords: Sequence[tuple[float, float]]
) -> tuple[float, float] | None:
    """(ascent_m, descent_m) of a line of (lon, lat), or None when a tile is missing."""
    heights = route_heights(source, coords)
    return None if heights is None else climb(heights)

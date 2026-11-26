"""Read GPX and FIT activities into a cleaned, speed-annotated Trace."""

from __future__ import annotations

import io
import math
from datetime import UTC, datetime
from pathlib import Path

import fitdecode
import gpxpy
import numpy as np

from garmin_routes.learning.models import AnalysisError, Trace

MAX_FILE_BYTES = 20 * 1024 * 1024
MAX_ACCURACY_M = 30.0  # FIT gps_accuracy above this is dropped
MAX_HDOP = 5.0  # GPX horizontal dilution above this is dropped
MAX_SPEED_MS = 12.0  # faster hops between points are GPS teleports
MAX_GAP_S = 30.0  # a longer silence is a recording pause, not a stop
SMOOTH_WINDOW_S = 5.0
_SEMICIRCLE = 180.0 / 2**31
_LAT_M = 110_540.0
_LON_M = 111_320.0

RawPoint = tuple[float, float, float]  # (epoch seconds, lat, lon)


def _is_fit(data: bytes) -> bool:
    return len(data) >= 12 and data[8:12] == b".FIT"


def _is_gpx(data: bytes) -> bool:
    return b"<gpx" in data[:2048].lower()


def _read_gpx(data: bytes) -> list[RawPoint]:
    try:
        gpx = gpxpy.parse(io.BytesIO(data))
    except Exception as exc:  # gpxpy raises several exception types
        raise AnalysisError("Soubor GPX se nepodařilo přečíst.") from exc
    points: list[RawPoint] = []
    for track in gpx.tracks:
        for segment in track.segments:
            for pt in segment.points:
                if pt.time is None:
                    continue
                if pt.horizontal_dilution is not None and pt.horizontal_dilution > MAX_HDOP:
                    continue
                stamp = pt.time if pt.time.tzinfo else pt.time.replace(tzinfo=UTC)
                points.append((stamp.timestamp(), float(pt.latitude), float(pt.longitude)))
    return points


def _read_fit(data: bytes) -> list[RawPoint]:
    points: list[RawPoint] = []
    try:
        with fitdecode.FitReader(io.BytesIO(data)) as reader:
            for frame in reader:
                if not isinstance(frame, fitdecode.FitDataMessage) or frame.name != "record":
                    continue
                if not (frame.has_field("position_lat") and frame.has_field("position_long")):
                    continue
                lat_raw = frame.get_value("position_lat")
                lon_raw = frame.get_value("position_long")
                stamp = frame.get_value("timestamp") if frame.has_field("timestamp") else None
                if lat_raw is None or lon_raw is None or stamp is None:
                    continue
                if frame.has_field("gps_accuracy"):
                    accuracy = frame.get_value("gps_accuracy")
                    if accuracy is not None and accuracy > MAX_ACCURACY_M:
                        continue
                stamp = stamp if stamp.tzinfo else stamp.replace(tzinfo=UTC)
                points.append((stamp.timestamp(), lat_raw * _SEMICIRCLE, lon_raw * _SEMICIRCLE))
    except fitdecode.FitError as exc:
        raise AnalysisError("Soubor FIT se nepodařilo přečíst.") from exc
    return points


def read_points(data: bytes, filename: str = "") -> list[RawPoint]:
    """Parse an activity file (detected by content, then by extension) into raw points."""
    if len(data) > MAX_FILE_BYTES:
        raise AnalysisError("Soubor je větší než 20 MB, takový záznam nepřijímám.")
    suffix = Path(filename).suffix.lower()
    if _is_fit(data) or (suffix == ".fit" and not _is_gpx(data)):
        points = _read_fit(data)
    elif _is_gpx(data) or suffix == ".gpx":
        points = _read_gpx(data)
    else:
        raise AnalysisError("Nepoznávám formát záznamu, nahraj soubor GPX nebo FIT.")
    if len(points) < 10:
        raise AnalysisError("V záznamu je málo bodů s polohou a časem.")
    return points


def _window_average(t: np.ndarray, values: np.ndarray, window_s: float) -> np.ndarray:
    """Mean of values within +/- window/2 seconds of every sample."""
    half = window_s / 2.0
    lo = np.searchsorted(t, t - half, side="left")
    hi = np.searchsorted(t, t + half, side="right") - 1
    cumulative = np.concatenate(([0.0], np.cumsum(values)))
    return (cumulative[hi + 1] - cumulative[lo]) / (hi - lo + 1)


def _smooth_speed(
    t: np.ndarray, xs: np.ndarray, ys: np.ndarray, gap_before: np.ndarray, window_s: float
) -> np.ndarray:
    """Speed from the displacement of window-averaged positions over +/- window/2 seconds.

    Averaging first keeps GPS jitter at a standstill from looking like walking, which a plain
    sum of step lengths would do.
    """
    half = window_s / 2.0
    lo = np.searchsorted(t, t - half, side="left")
    hi = np.searchsorted(t, t + half, side="right") - 1
    span = t[hi] - t[lo]
    displacement = np.hypot(xs[hi] - xs[lo], ys[hi] - ys[lo])
    speed = np.divide(displacement, span, out=np.zeros_like(displacement), where=span > 0)
    gaps_cum = np.concatenate(([0], np.cumsum(gap_before)))
    in_gap = (gaps_cum[hi + 1] - gaps_cum[lo + 1]) > 0
    speed[in_gap] = np.nan
    return speed


def build_trace(raw: list[RawPoint], source: str = "") -> Trace:
    """Clean raw points (order, duplicates, teleports) and compute distance and speed."""
    ordered = sorted(raw)
    lat0 = sum(p[1] for p in ordered) / len(ordered)
    kx = _LON_M * max(0.01, math.cos(math.radians(lat0)))
    kept: list[RawPoint] = []
    for pt in ordered:
        if kept:
            dt = pt[0] - kept[-1][0]
            if dt <= 0:
                continue
            dx, dy = (pt[2] - kept[-1][2]) * kx, (pt[1] - kept[-1][1]) * _LAT_M
            if dt <= MAX_GAP_S and math.hypot(dx, dy) / dt > MAX_SPEED_MS:
                continue
        kept.append(pt)
    if len(kept) < 10:
        raise AnalysisError("V záznamu je málo použitelných bodů (špatný signál GPS?).")
    arr = np.array(kept, dtype=np.float64)
    t = arr[:, 0] - arr[0, 0]
    lat, lon = arr[:, 1], arr[:, 2]
    x, y = (lon - lon[0]) * kx, (lat - lat[0]) * _LAT_M
    # Window-averaged positions: GPS jitter would otherwise inflate distance and speed.
    xs = _window_average(t, x, SMOOTH_WINDOW_S)
    ys = _window_average(t, y, SMOOTH_WINDOW_S)
    step = np.hypot(np.diff(xs), np.diff(ys))
    dist = np.concatenate(([0.0], np.cumsum(step)))
    gap_before = np.concatenate(([False], np.diff(t) > MAX_GAP_S))
    speed = _smooth_speed(t, xs, ys, gap_before, SMOOTH_WINDOW_S)
    start = datetime.fromtimestamp(float(arr[0, 0]), tz=UTC)
    return Trace(t, lat, lon, x, y, dist, speed, gap_before, start, source)


def load_trace(data: bytes, filename: str = "") -> Trace:
    """Read, clean and annotate an activity file."""
    return build_trace(read_points(data, filename), source=filename)

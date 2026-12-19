"""Ascent from SRTM tiles: offline, with synthetic tiles instead of downloads."""

from __future__ import annotations

import gzip
from pathlib import Path

import net_support
import numpy as np
import pytest
from polite_fetch import FetchError

from garmin_routes.elevation import (
    ElevationSource,
    climb,
    enabled,
    resample,
    route_climb,
    tile_name,
)

SIDE = 121  # a coarse tile is enough; real ones have 3601 or 1201 samples a side


def _tile(heights: np.ndarray) -> bytes:
    return gzip.compress(heights.astype(">i2").tobytes())


def _ramp_tile() -> bytes:
    """Height grows by 1 m per column eastwards (columns ~ 0.0083 degree apart)."""
    return _tile(np.tile(np.arange(SIDE, dtype=np.int16) + 200, (SIDE, 1)))


def test_tile_names_follow_the_south_west_corner() -> None:
    assert tile_name(49.58, 17.25) == "N49E017"
    assert tile_name(-0.5, -0.5) == "S01W001"
    assert tile_name(40.0, -74.2) == "N40W075"


def test_heights_are_interpolated_and_tiles_downloaded_once(tmp_path: Path) -> None:
    asked: list[str] = []

    def fetch(name: str) -> bytes:
        asked.append(name)
        return _ramp_tile()

    source = ElevationSource(tmp_path, fetch=fetch)
    assert source.at(49.5, 17.0) == pytest.approx(200.0)
    assert source.at(49.5, 17.5) == pytest.approx(260.0)
    assert source.at(49.2, 17.25) == pytest.approx(230.0)
    assert asked == ["N49E017"]
    assert (tmp_path / "elevation" / "N49E017.hgt.gz").is_file()
    # A new source (another job) reads the cached file instead of downloading again.
    assert ElevationSource(tmp_path, fetch=fetch).at(49.5, 17.5) == pytest.approx(260.0)
    assert asked == ["N49E017"]


def test_voids_and_failed_downloads_give_no_height(tmp_path: Path) -> None:
    holes = np.full((SIDE, SIDE), -32768, dtype=np.int16)
    assert ElevationSource(tmp_path, fetch=lambda _n: _tile(holes)).at(49.5, 17.5) is None

    def broken(_name: str) -> bytes:
        raise OSError("offline")

    source = ElevationSource(tmp_path / "other", fetch=broken)
    assert source.at(49.5, 17.5) is None
    assert route_climb(source, [(17.1, 49.5), (17.2, 49.5)]) is None


def test_climb_ignores_noise_and_counts_real_hills() -> None:
    flat_noise = [200 + (1.5 if i % 2 else -1.5) for i in range(200)]
    assert climb(flat_noise) == (0.0, 0.0)
    hill = list(np.linspace(200, 260, 50)) + list(np.linspace(260, 200, 50))
    ascent, descent = climb(hill)
    assert 50 <= ascent <= 60 and 50 <= descent <= 60


def test_resample_keeps_the_ends_and_the_step() -> None:
    line = [(17.0, 49.5), (17.01, 49.5)]  # ~724 m east
    points = resample(line, 100.0)
    assert points[0] == line[0] and points[-1] == line[-1]
    assert len(points) == 9  # 0, 100, ... 700 m and the end


def test_a_loop_up_and_back_climbs_as_much_as_it_descends(tmp_path: Path) -> None:
    source = ElevationSource(tmp_path, fetch=lambda _n: _ramp_tile())
    there_and_back = [(17.1, 49.5), (17.4, 49.5), (17.1, 49.5)]
    ascent, descent = route_climb(source, there_and_back) or (0, 0)
    # 36 m up and down; smoothing shaves a little off the turning point
    assert 30 <= ascent <= 36 and ascent == pytest.approx(descent, abs=1)


def test_switch(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("GARMIN_ROUTES_ELEVATION", "0")
    assert enabled() is False
    monkeypatch.setenv("GARMIN_ROUTES_ELEVATION", "1")
    assert enabled() is True


def test_a_tile_is_fetched_through_the_polite_fetcher_once_and_cached(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = net_support.install(monkeypatch, net_support.answer(_ramp_tile()))
    assert ElevationSource(tmp_path).at(49.5, 17.5) == pytest.approx(260.0)
    # Another source (another job) and a second point: the tile comes from the disk.
    assert ElevationSource(tmp_path).at(49.5, 17.0) == pytest.approx(200.0)
    assert fake.urls == [
        "https://elevation-tiles-prod.s3.amazonaws.com/skadi/N49/N49E017.hgt.gz"
    ]


def test_a_refused_or_failed_tile_download_means_no_height(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    net_support.install(monkeypatch, net_support.answer("nope", status=404))
    assert ElevationSource(tmp_path).at(49.5, 17.5) is None
    net_support.install(monkeypatch, FetchError("robots", kind="robots"))
    assert ElevationSource(tmp_path / "other").at(49.5, 17.5) is None

"""The Geofabrik extract comes through the polite fetcher; the file on disk is the cache."""

from __future__ import annotations

from pathlib import Path

import net_support
import pytest

from garmin_routes.extract import GeofabrikDownloader


def test_the_extract_is_downloaded_once_with_progress(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    fake = net_support.install(monkeypatch, net_support.answer(b"pbf-bytes"))
    seen: list[tuple[str, float, str]] = []
    downloader = GeofabrikDownloader(data_dir=tmp_path, base_url="https://maps.invalid")
    path = downloader.ensure_extract(
        "europe/czech-republic", progress_cb=lambda *args: seen.append(args)
    )
    assert path.read_bytes() == b"pbf-bytes"
    assert fake.urls == ["https://maps.invalid/europe/czech-republic-latest.osm.pbf"]
    assert any(frac == 1.0 for _stage, frac, _msg in seen)
    assert any(": 100 %" in msg for _stage, _frac, msg in seen)
    downloader.ensure_extract("europe/czech-republic")  # cached: no second download
    assert len(fake.calls) == 1


def test_a_refused_download_gives_a_czech_reason(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    net_support.install(monkeypatch, net_support.failure("robots"))
    downloader = GeofabrikDownloader(data_dir=tmp_path, base_url="https://maps.invalid")
    with pytest.raises(RuntimeError, match="robots.txt"):
        downloader.ensure_extract("europe/czech-republic")

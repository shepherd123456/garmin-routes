"""A country's extract is deleted once its tiles are built, and the map stays valid without it."""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Callable
from pathlib import Path
from typing import Any

import osmium
import pytest
from osmium.osm.mutable import Node, Way
from polite_fetch.testing import FakeSyncFetcher, reply

from garmin_routes import extract as extract_module
from garmin_routes import net
from garmin_routes.api.locks import build_lock_free, country_build_lock
from garmin_routes.api.worker import execute_data_build
from garmin_routes.extract import (
    GeofabrikDownloader,
    LoopMapLoader,
    OsmTileStore,
    discard_built_extract,
)
from garmin_routes.models import Coordinate

SLUG = "europe_slovakia"
REGION = "europe/slovakia"
DATE = "Thu, 31 Dec 2026 21:20:00 GMT"
START = Coordinate(10.1, 20.1)  # an invented place


class Server(FakeSyncFetcher):
    """Geofabrik with one tiny country; keeps the record polite-fetch writes beside a download."""

    def download(self, url: str, path: str | Path, **kw: Any) -> Any:
        result = super().download(url, path, **kw)
        record = {"url": url, "last_modified": result.last_modified, "size": result.size}
        Path(f"{path}.meta.json").write_text(json.dumps(record), encoding="utf-8")
        return result


@pytest.fixture(scope="module")
def pbf(tmp_path_factory: pytest.TempPathFactory) -> bytes:
    path = tmp_path_factory.mktemp("pbf") / "tiny.osm.pbf"
    writer = osmium.SimpleWriter(str(path))
    corners = [(20.1, 10.1), (20.101, 10.1), (20.101, 10.101), (20.1, 10.101)]
    for idx, corner in enumerate(corners, start=1):
        writer.add_node(Node(id=idx, location=corner))
    writer.add_way(Way(id=1, nodes=[1, 2, 3, 4, 1], tags={"highway": "path"}))
    writer.close()
    return path.read_bytes()


@pytest.fixture
def server(monkeypatch: pytest.MonkeyPatch, pbf: bytes) -> Server:
    fake = Server(
        {"https://download.geofabrik.de/*": reply(pbf, headers={"Last-Modified": DATE})},
        fail_unknown=True,
    )
    monkeypatch.setattr(net, "fetcher", lambda: fake)
    monkeypatch.setattr(net, "overpass_fetcher", lambda: fake)
    return fake


def _extract(data_dir: Path) -> Path:
    return data_dir / f"{SLUG}-latest.osm.pbf"


def _build(data_dir: Path) -> None:
    execute_data_build(SLUG, REGION, "1 MB", data_dir=data_dir, tiles_dir=data_dir / "tiles")
    status = json.loads((data_dir / "tiles" / f"{SLUG}.status.json").read_text(encoding="utf-8"))
    assert status["state"] == "ready", status


def _load(data_dir: Path, **kw: Any) -> int:
    loader = LoopMapLoader(data_dir=data_dir, cache_dir=data_dir / "cache")
    graph, _ = loader.load(START, 500, source="auto", country_code="sk", **kw)
    return graph.number_of_edges()


def test_a_finished_build_leaves_the_tiles_and_a_record_of_the_extract(
    tmp_path: Path, server: Server, pbf: bytes
) -> None:
    _build(tmp_path)
    assert list(tmp_path.glob("*.osm.pbf*")) == [], "neither the extract nor its download record"
    tile_dir = tmp_path / "tiles" / SLUG
    manifest = json.loads((tile_dir / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["pbf_size"] == len(pbf)
    assert manifest["pbf_sha256"] == hashlib.sha256(pbf).hexdigest()
    assert manifest["pbf_date"] == DATE

    store = OsmTileStore(data_dir=tmp_path)
    assert store.is_valid(_extract(tmp_path), tile_dir), "a deleted extract is not a stale map"
    assert _load(tmp_path) > 0
    assert len(server.calls) == 1, "an ordinary job downloads nothing again"

    _build(tmp_path)  # the owner asks for a refresh: that does download
    assert len(server.calls) == 2 and not _extract(tmp_path).exists()


def test_a_map_built_before_with_its_extract_stays_valid_and_untouched(
    tmp_path: Path, server: Server
) -> None:
    extract = GeofabrikDownloader(data_dir=tmp_path).ensure_extract(REGION)
    store = OsmTileStore(data_dir=tmp_path)
    tile_dir = store.tile_dir_for_slug(SLUG)
    store.build(extract, tile_dir)
    manifest_path = tile_dir / "manifest.json"
    old = json.loads(manifest_path.read_text(encoding="utf-8"))
    del old["pbf_sha256"], old["pbf_date"]  # as the versions before wrote it
    manifest_path.write_text(json.dumps(old), encoding="utf-8")
    before = manifest_path.stat().st_mtime_ns

    assert store.is_valid(extract, tile_dir)
    assert _load(tmp_path) > 0
    assert discard_built_extract(extract, tile_dir) is False, "no checksum kept, nothing deleted"
    assert extract.exists() and manifest_path.stat().st_mtime_ns == before
    assert len(server.calls) == 1
    extract.unlink()  # somebody makes room by hand
    assert store.is_valid(extract, tile_dir) and _load(tmp_path) > 0
    assert len(server.calls) == 1


def test_a_newer_extract_still_makes_the_tiles_stale(tmp_path: Path, server: Server) -> None:
    _build(tmp_path)
    store = OsmTileStore(data_dir=tmp_path)
    _extract(tmp_path).write_bytes(b"another day")
    assert not store.is_valid(_extract(tmp_path), store.tile_dir_for_slug(SLUG))


def test_a_file_the_app_did_not_download_is_never_deleted(
    tmp_path: Path, server: Server, pbf: bytes
) -> None:
    # Copied into the data folder by hand: used by the job, and it stays.
    _extract(tmp_path).write_bytes(pbf)
    assert _load(tmp_path) > 0
    assert _extract(tmp_path).read_bytes() == pbf and server.calls == []
    # A record left from an earlier download of another file does not make it ours.
    record = Path(f"{_extract(tmp_path)}.meta.json")
    tile_dir = tmp_path / "tiles" / SLUG
    for url, size in (
        ("https://download.geofabrik.de/europe/slovakia-latest.osm.pbf", len(pbf) + 1),
        ("https://download.geofabrik.de/europe/poland-latest.osm.pbf", len(pbf)),
    ):
        record.write_text(json.dumps({"url": url, "size": size}), encoding="utf-8")
        assert discard_built_extract(_extract(tmp_path), tile_dir) is False
    assert _extract(tmp_path).exists()

    own = tmp_path / "own" / "region.osm.pbf"
    own.parent.mkdir()
    own.write_bytes(pbf)
    assert _load(tmp_path, osm_file=own) > 0
    assert own.exists()
    own.unlink()
    with pytest.raises(FileNotFoundError):  # its tiles exist, but the named file has to be there
        _load(tmp_path, osm_file=own)


def test_a_job_that_builds_the_tiles_itself_deletes_the_extract_too(
    tmp_path: Path, server: Server
) -> None:
    assert _load(tmp_path) > 0
    assert not _extract(tmp_path).exists()
    assert _load(tmp_path) > 0 and len(server.calls) == 1


def test_a_failed_build_keeps_the_extract_for_the_next_try(
    tmp_path: Path, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    def broken(*_args: Any, **_kw: Any) -> None:
        raise RuntimeError("disk full")

    monkeypatch.setattr(OsmTileStore, "build", broken)
    execute_data_build(SLUG, REGION, "1 MB", data_dir=tmp_path, tiles_dir=tmp_path / "tiles")
    assert _extract(tmp_path).exists()


def _in_a_thread(work: Callable[[], Any]) -> tuple[threading.Thread, list[Any]]:
    """Run work beside the test: the lock is the same between threads and processes."""
    results: list[Any] = []

    def run() -> None:
        try:
            results.append(work())
        except Exception as exc:  # noqa: BLE001 - handed to the test
            results.append(exc)

    thread = threading.Thread(target=run, daemon=True)
    thread.start()
    return thread, results


def test_a_load_without_a_lock_of_its_own_holds_the_countrys_lock(
    tmp_path: Path, server: Server, monkeypatch: pytest.MonkeyPatch
) -> None:
    # garmin-loops takes no lock; from the download to the deletion the loader does.
    free: list[bool] = []

    def watched(name: str, real: Callable[..., Any]) -> Callable[..., Any]:
        def call(*args: Any, **kw: Any) -> Any:
            thread, seen = _in_a_thread(lambda: build_lock_free(tmp_path / "tiles", SLUG))
            thread.join(30)
            free.extend(seen)
            return real(*args, **kw)

        return call

    for owner, name in (
        (GeofabrikDownloader, "ensure_extract"),
        (OsmTileStore, "build"),
        (extract_module, "discard_built_extract"),
    ):
        monkeypatch.setattr(owner, name, watched(name, getattr(owner, name)))
    assert _load(tmp_path) > 0
    assert free == [False, False, False]
    assert build_lock_free(tmp_path / "tiles", SLUG)


def test_a_load_waits_for_the_build_of_another_process_and_uses_its_tiles(
    tmp_path: Path, server: Server
) -> None:
    waiting = threading.Event()

    def progress(_phase: str, _share: float, message: str) -> None:
        if "jiný běh" in message:
            waiting.set()

    with country_build_lock(tmp_path / "tiles", SLUG):
        thread, results = _in_a_thread(lambda: _load(tmp_path, progress_cb=progress))
        assert waiting.wait(30)
        assert server.calls == [] and results == []
        _build(tmp_path)  # holds the lock already: no deadlock
    thread.join(60)
    assert results and isinstance(results[0], int) and results[0] > 0
    assert len(server.calls) == 1, "the other build's tiles, no second download"


def test_a_downloaded_extract_named_by_hand_is_not_read_while_it_may_be_deleted(
    tmp_path: Path, server: Server
) -> None:
    extract = GeofabrikDownloader(data_dir=tmp_path).ensure_extract(REGION)
    waiting = threading.Event()
    with country_build_lock(tmp_path / "tiles", SLUG):
        thread, results = _in_a_thread(
            lambda: _load(tmp_path, osm_file=extract, progress_cb=lambda *_: waiting.set())
        )
        assert waiting.wait(30)
        extract.unlink()
    thread.join(60)
    assert isinstance(results[0], FileNotFoundError), "a plain answer, not a broken read"

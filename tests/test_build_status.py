"""A map build that was killed must not look as if it still ran (two processes, one status file)."""

from __future__ import annotations

import os
import subprocess
import sys
import time
from concurrent.futures import Future
from concurrent.futures.process import BrokenProcessPool
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient

from garmin_routes.api import worker
from garmin_routes.api.app import create_app
from garmin_routes.api.locks import build_lock_free, country_build_lock
from garmin_routes.api.runner import ProcessJobRunner
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import (
    BUILD_INTERRUPTED,
    UPDATE_INTERRUPTED,
    write_tile_status,
)

SLUG = "europe_slovakia"

# Another process with the lock and the status file of a build (locks.py, storage.py), written with
# the library alone: importing the app would take the child a minute on a busy computer.
_BUILDER = """
import sys, time
from app_kit import jsonfile
with jsonfile.locked(sys.argv[1] + ".build"):
    jsonfile.write(sys.argv[1] + ".status.json", {"state": "building", "message": "stavím"})
    print("building", flush=True)
    time.sleep(600)
"""


class Builder:
    """Accepts builds and never runs them; `queued` are the ones it says it has."""

    def __init__(self) -> None:
        self.queued: set[str] = set()
        self.started: list[str] = []

    def submit(self, *_args: Any) -> None:  # pragma: no cover - never called here
        raise AssertionError

    def submit_analysis(self, *_args: Any) -> None:  # pragma: no cover - never called here
        raise AssertionError

    def is_building(self, country: str) -> bool:
        return country in self.queued

    def submit_data_build(self, country: str, _region_path: str, _approx_size: str) -> bool:
        self.started.append(country)
        return True


def _client(tmp_path: Path) -> tuple[TestClient, Builder, Path]:
    settings = Settings(data_dir=tmp_path)
    builder = Builder()
    app = create_app(
        settings=settings, job_runner=builder, data_builder=builder, analysis_runner=builder
    )
    settings.tiles_dir.mkdir(parents=True)
    return TestClient(app), builder, settings.tiles_dir


def _status(client: TestClient) -> dict[str, Any]:
    countries = client.get("/api/data/status").json()["countries"]
    assert [c["country"] for c in countries] == [SLUG], "one country, no lock files among them"
    return countries[0]


def test_a_build_killed_in_another_process_is_shown_as_interrupted(tmp_path: Path) -> None:
    client, builder, tiles = _client(tmp_path)
    child = subprocess.Popen(  # noqa: S603
        [sys.executable, "-c", _BUILDER, str(tiles / SLUG)], stdout=subprocess.PIPE, text=True
    )
    try:
        assert child.stdout is not None
        assert child.stdout.readline().strip() == "building"
        running = _status(client)
        assert (running["state"], running["message"]) == ("building", "stavím")
        refused = client.post("/api/data/build", json={"country": "sk"}).json()
        assert refused["started"] is False and builder.started == []
    finally:
        child.kill()
        child.wait()
        if child.stdout is not None:
            child.stdout.close()
    # On Windows the venv's python.exe is a launcher: the real process ends a moment after it.
    for _ in range(200):
        if build_lock_free(tiles, SLUG):
            break
        time.sleep(0.05)

    dead = _status(client)
    assert (dead["state"], dead["message"]) == ("error", BUILD_INTERRUPTED)
    again = client.post("/api/data/build", json={"country": "sk"}).json()
    assert again["started"] is True and builder.started == [SLUG]


def test_a_queued_build_of_this_server_is_not_interrupted(tmp_path: Path) -> None:
    client, builder, tiles = _client(tmp_path)
    write_tile_status(tiles, SLUG, "building", "čeká")
    builder.queued.add(SLUG)  # nobody holds the lock yet, the worker process is still starting
    assert _status(client)["state"] == "building"
    builder.queued.clear()
    assert _status(client)["state"] == "error"


def test_an_interrupted_update_keeps_the_map_that_was_there(tmp_path: Path) -> None:
    client, _builder, tiles = _client(tmp_path)
    (tiles / SLUG).mkdir()
    manifest = tiles / SLUG / "manifest.json"
    manifest.write_text("{}", encoding="utf-8")
    write_tile_status(tiles, SLUG, "building", "stahuji")
    written = (tiles / f"{SLUG}.status.json").stat().st_mtime_ns

    os.utime(manifest, ns=(written - 10**9, written - 10**9))
    old_map = _status(client)
    assert (old_map["state"], old_map["message"]) == ("ready", UPDATE_INTERRUPTED)

    # The manifest is the last thing a build writes: killed after it, the map is complete.
    os.utime(manifest, ns=(written + 10**9, written + 10**9))
    finished = _status(client)
    assert (finished["state"], finished["message"]) == ("ready", None)


def test_a_build_that_ends_while_the_status_is_read_is_not_called_interrupted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, _builder, tiles = _client(tmp_path)
    write_tile_status(tiles, SLUG, "building", "skoro")

    def ends_now(tiles_dir: Path, slug: str) -> bool:
        write_tile_status(tiles_dir, slug, "ready", "hotovo")
        return True

    monkeypatch.setattr("garmin_routes.api.routers.data.build_lock_free", ends_now)
    assert _status(client)["state"] == "ready"


def test_a_prebuild_holds_the_lock_the_server_looks_at(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from garmin_routes.tools import prebuild

    client, _builder, _tiles = _client(tmp_path)
    monkeypatch.setenv("GARMIN_ROUTES_DATA_DIR", str(tmp_path))
    seen: list[dict[str, Any]] = []

    class Downloader:
        def __init__(self, **_kw: Any) -> None: ...

        def ensure_extract(self, *_args: Any, **_kw: Any) -> Path:
            seen.append(_status(client))  # asked from the server's thread, in the middle of it
            raise KeyboardInterrupt

    monkeypatch.setattr(worker, "GeofabrikDownloader", Downloader)
    with pytest.raises(KeyboardInterrupt):
        prebuild.main(["sk"])
    assert seen[0]["state"] == "building"
    assert _status(client)["state"] == "error"


def test_a_prebuild_says_which_country_failed_and_goes_on(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    from garmin_routes.tools import prebuild

    monkeypatch.setenv("GARMIN_ROUTES_DATA_DIR", str(tmp_path))
    asked: list[str] = []

    def build(slug: str, *_args: Any, **_kw: Any) -> bool:
        asked.append(slug)
        return slug != "europe_slovakia"

    monkeypatch.setattr(prebuild, "execute_data_build", build)
    # A map in an old tile format is no map: it is built again, not skipped.
    old = tmp_path / "tiles" / "europe_poland"
    old.mkdir(parents=True)
    (old / "manifest.json").write_text('{"version": 1}', encoding="utf-8")
    assert prebuild.main(["sk", "pl"]) == 1
    assert asked == ["europe_slovakia", "europe_poland"]
    printed = capsys.readouterr()
    text = printed.out + printed.err
    assert "europe/slovakia: stavba selhala" in text
    assert "europe/poland: hotovo" in text


class _Pool:
    """A process pool whose worker was killed: the running task and every later one fail."""

    def __init__(self) -> None:
        self.broken = False
        self.futures: list[Future[Any]] = []

    def submit(self, *_args: Any) -> Future[Any]:
        if self.broken:
            raise BrokenProcessPool("dead")
        self.futures.append(Future())
        return self.futures[-1]

    def shutdown(self, **_kw: Any) -> None: ...


def test_a_killed_build_worker_gets_a_czech_reason_and_a_new_pool(tmp_path: Path) -> None:
    pools: list[_Pool] = []

    def factory() -> Any:
        pools.append(_Pool())
        return pools[-1]

    settings = Settings(data_dir=tmp_path)
    runner = ProcessJobRunner(settings, executor_factory=factory)
    client = TestClient(create_app(settings=settings, job_runner=runner))
    assert runner.submit_data_build(SLUG, "europe/slovakia", "1 MB") is True
    pools[0].broken = True
    pools[0].futures[0].set_exception(BrokenProcessPool("terminated abruptly"))
    dead = _status(client)
    assert (dead["state"], dead["message"]) == ("error", BUILD_INTERRUPTED)
    assert runner.submit_data_build(SLUG, "europe/slovakia", "1 MB") is True
    assert len(pools) == 2 and len(pools[1].futures) == 1


def test_a_build_lock_held_by_this_server_counts_as_building(tmp_path: Path) -> None:
    client, _builder, tiles = _client(tmp_path)
    write_tile_status(tiles, SLUG, "building", "stavím")
    with country_build_lock(tiles, SLUG):
        assert _status(client)["state"] == "building"

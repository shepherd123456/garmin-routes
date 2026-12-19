"""Offline tests for the garmin-tools maintenance CLI."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from garmin_routes.tools.cli import main


def _make_fake_project(base: Path) -> Path:
    proj = base / "proj"
    proj.mkdir()
    (proj / "pyproject.toml").write_text(
        '[project]\nname = "garmin-routes"\nversion = "0.1.0"\n',
        encoding="utf-8",
    )
    (proj / "uv.lock").write_text("version = 1\n", encoding="utf-8")
    (proj / "README.md").write_text("# garmin-routes\n", encoding="utf-8")
    (proj / "SPEC.md").write_text("spec\n", encoding="utf-8")
    (proj / ".gitignore").write_text(".venv/\n", encoding="utf-8")
    (proj / ".python-version").write_text("3.12\n", encoding="utf-8")
    key_name = "GOOGLE_API" + "_KEY"
    (proj / ".env").write_text(f"{key_name}=secret_in_env\n", encoding="utf-8")
    (proj / "generate.log").write_text("log line\n", encoding="utf-8")
    (proj / "graph.graphml").write_text("<graphml/>\n", encoding="utf-8")
    (proj / "package-lock.json").write_text("{}\n", encoding="utf-8")

    (proj / "src" / "garmin_routes").mkdir(parents=True)
    (proj / "src" / "garmin_routes" / "__init__.py").write_text("", encoding="utf-8")
    (proj / "src" / "garmin_routes" / "__pycache__").mkdir()
    (proj / "src" / "garmin_routes" / "__pycache__" / "mod.pyc").write_bytes(b"\x00\x01")
    (proj / ".pytest_cache").mkdir()
    (proj / ".pytest_cache" / "README.md").write_text("cache", encoding="utf-8")
    (proj / "cache").mkdir()
    (proj / "cache" / "graph.pkl").write_bytes(b"123")

    (proj / ".venv" / "Lib").mkdir(parents=True)
    (proj / ".venv" / "Lib" / "pkg.py").write_text("x = 1\n", encoding="utf-8")
    (proj / ".venv" / "Lib" / "__pycache__").mkdir()
    (proj / ".venv" / "Lib" / "__pycache__" / "pkg.pyc").write_bytes(b"\x00")

    (proj / "routes_x").mkdir()
    (proj / "routes_x" / "loop.gpx").write_text("<gpx/>", encoding="utf-8")
    (proj / "root_route.gpx").write_text("<gpx/>", encoding="utf-8")

    (proj / "web" / "src").mkdir(parents=True)
    (proj / "web" / "src" / "App.tsx").write_text("export {}\n", encoding="utf-8")
    (proj / "web" / "public").mkdir()
    (proj / "web" / "public" / "icon.svg").write_text("<svg/>\n", encoding="utf-8")
    (proj / "web" / "dist").mkdir()
    (proj / "web" / "dist" / "index.html").write_text("<html/>\n", encoding="utf-8")
    (proj / "web" / "node_modules" / "pkg").mkdir(parents=True)
    (proj / "web" / "node_modules" / "pkg" / "index.js").write_text("x", encoding="utf-8")
    (proj / "web" / "package.json").write_text('{"name":"web"}\n', encoding="utf-8")
    (proj / "web" / "package-lock.json").write_text('{"lockfileVersion":3}\n', encoding="utf-8")
    (proj / "web" / "tsconfig.tsbuildinfo").write_text("{}", encoding="utf-8")
    (proj / "web" / "vite.log").write_text("vite log", encoding="utf-8")
    return proj


def test_clean_dry_run_deletes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    monkeypatch.chdir(proj)
    runner = CliRunner()

    result = runner.invoke(main, ["clean", "--outputs", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert (proj / "generate.log").exists()
    assert (proj / "web" / "node_modules").exists()
    assert (proj / "src" / "garmin_routes" / "__pycache__").exists()
    assert (proj / "routes_x").exists()


def test_clean_without_flags_leaves_caches_to_devtool(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    monkeypatch.chdir(proj)
    runner = CliRunner()

    result = runner.invoke(main, ["clean", "--yes"])
    assert result.exit_code == 0, result.output
    assert "devtool clean" in result.output
    for kept in (
        proj / "src" / "garmin_routes" / "__pycache__",
        proj / ".pytest_cache",
        proj / "cache",
        proj / "generate.log",
        proj / "web" / "node_modules",
        proj / "web" / "dist",
        proj / ".env",
        proj / "routes_x",
    ):
        assert kept.exists(), kept


def test_clean_outputs_and_data_with_two_confirmations(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    fake_data = tmp_path / "app_data"
    fake_cache = tmp_path / "app_cache"
    fake_data.mkdir()
    fake_cache.mkdir()
    (fake_data / "czech.osm.pbf").write_bytes(b"pbfdata")
    (fake_data / "tiles").mkdir()
    (fake_data / "tiles" / "t.parquet").write_bytes(b"parquet")
    (fake_cache / "tile.parquet").write_bytes(b"parquet")
    # The runner's own data lives next to the maps and must survive.
    (fake_data / "learning.sqlite").write_bytes(b"db")
    (fake_data / "runs" / "r1").mkdir(parents=True)
    (fake_data / "jobs" / "j1").mkdir(parents=True)

    monkeypatch.setattr("platformdirs.user_data_dir", lambda *a, **kw: str(fake_data))
    monkeypatch.setattr("platformdirs.user_cache_dir", lambda *a, **kw: str(fake_cache))
    monkeypatch.chdir(proj)
    runner = CliRunner()

    declined = runner.invoke(main, ["clean", "--outputs", "--data"], input="y\nn\n")
    assert declined.exit_code == 0
    assert "950 MB" in declined.output
    assert fake_data.exists()
    assert (proj / "routes_x").exists()

    accepted = runner.invoke(main, ["clean", "--outputs", "--data"], input="y\ny\n")
    assert accepted.exit_code == 0, accepted.output
    assert not (fake_data / "czech.osm.pbf").exists()
    assert not (fake_data / "tiles").exists()
    assert not fake_cache.exists()
    assert (fake_data / "learning.sqlite").read_bytes() == b"db"
    assert (fake_data / "runs" / "r1").is_dir()
    assert (fake_data / "jobs" / "j1").is_dir()
    assert not (proj / "routes_x").exists()
    assert not (proj / "root_route.gpx").exists()


def test_running_outside_project_fails_clearly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    empty_dir = tmp_path / "outside"
    empty_dir.mkdir()
    monkeypatch.chdir(empty_dir)
    runner = CliRunner()

    result = runner.invoke(main, ["clean", "--dry-run"])
    assert result.exit_code != 0
    assert "garmin-routes" in result.output
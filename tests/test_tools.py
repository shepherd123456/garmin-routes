"""Offline tests for the garmin-tools maintenance CLI."""

from __future__ import annotations

import zipfile
from datetime import date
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


def test_zip_excludes_caches_and_includes_dist_and_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    for personal in ("Morning_Run.FIT", "learning.sqlite", "plan.geojson", "logs/web.txt"):
        (proj / personal).parent.mkdir(parents=True, exist_ok=True)
        (proj / personal).write_bytes(b"personal")
    monkeypatch.chdir(proj)
    runner = CliRunner()

    result = runner.invoke(main, ["zip"])
    assert result.exit_code == 0, result.output
    assert "Po rozbalení: uv sync, potom uv run garmin-routes-web." in result.output

    expected_zip = tmp_path / f"garmin_routes-{date.today():%Y%m%d}.zip"
    assert expected_zip.is_file()
    assert not any(proj.glob("*.zip"))

    with zipfile.ZipFile(expected_zip) as zf:
        names = set(zf.namelist())

    assert "garmin_routes/src/garmin_routes/__init__.py" in names
    assert "garmin_routes/web/src/App.tsx" in names
    assert "garmin_routes/web/dist/index.html" in names
    assert "garmin_routes/web/package-lock.json" in names
    assert "garmin_routes/pyproject.toml" in names

    assert not any(".venv" in n for n in names)
    assert not any("node_modules" in n for n in names)
    assert not any(".env" in n for n in names)
    assert not any("__pycache__" in n for n in names)
    assert not any(".pytest_cache" in n for n in names)
    assert not any("routes_x" in n for n in names)
    assert not any(n.endswith(".log") for n in names)
    assert not any(n.endswith(".gpx") for n in names)
    assert not any(n.endswith(".tsbuildinfo") for n in names)
    assert not any(n.lower().endswith((".fit", ".sqlite", ".geojson")) for n in names)
    assert not any("/logs/" in n for n in names)
    assert "garmin_routes/package-lock.json" not in names


def test_zip_aborts_on_secret_in_included_file(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    fake_secret = "AIza" + "B" * 35
    (proj / "src" / "garmin_routes" / "leak.py").write_text(
        f'KEY = "{fake_secret}"\n',
        encoding="utf-8",
    )
    monkeypatch.chdir(proj)
    runner = CliRunner()

    result = runner.invoke(main, ["clean", "--zip"])
    assert result.exit_code != 0
    assert "src/garmin_routes/leak.py" in result.output
    assert fake_secret not in result.output
    assert not (tmp_path / f"garmin_routes-{date.today():%Y%m%d}.zip").exists()


def test_zip_rejects_output_inside_project(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    monkeypatch.chdir(proj)
    runner = CliRunner()

    result = runner.invoke(main, ["zip", "--output", str(proj / "out.zip")])
    assert result.exit_code != 0
    assert not (proj / "out.zip").exists()


def test_clean_dry_run_deletes_nothing(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    monkeypatch.chdir(proj)
    runner = CliRunner()

    result = runner.invoke(main, ["clean", "--dry-run"])
    assert result.exit_code == 0, result.output
    assert (proj / "generate.log").exists()
    assert (proj / "web" / "node_modules").exists()
    assert (proj / "src" / "garmin_routes" / "__pycache__").exists()


def test_clean_yes_removes_caches_never_venv_or_sources(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    proj = _make_fake_project(tmp_path)
    monkeypatch.chdir(proj)
    runner = CliRunner()

    result = runner.invoke(main, ["clean", "--yes"])
    assert result.exit_code == 0, result.output
    assert "smaž .venv ručně nebo ho uvolni po ukončení" in result.output

    assert not (proj / "src" / "garmin_routes" / "__pycache__").exists()
    assert not (proj / ".pytest_cache").exists()
    assert not (proj / "cache").exists()
    assert not (proj / "generate.log").exists()
    assert not (proj / "graph.graphml").exists()
    assert not (proj / "package-lock.json").exists()
    assert not (proj / "web" / "node_modules").exists()
    assert not (proj / "web" / "dist").exists()
    assert not (proj / "web" / "vite.log").exists()
    assert not (proj / "web" / "tsconfig.tsbuildinfo").exists()

    assert (proj / ".venv" / "Lib" / "pkg.py").exists()
    assert (proj / ".venv" / "Lib" / "__pycache__").exists()
    assert (proj / ".env").exists()
    assert (proj / "src" / "garmin_routes" / "__init__.py").exists()
    assert (proj / "web" / "src" / "App.tsx").exists()
    assert (proj / "web" / "package.json").exists()
    assert (proj / "web" / "package-lock.json").exists()
    assert (proj / "routes_x").exists()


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
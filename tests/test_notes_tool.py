"""The notes tool reads answers and own notes without ever changing the database."""

from __future__ import annotations

import sqlite3
from pathlib import Path

import pytest
from learning_support import lonlat

from garmin_routes.learning.models import Event
from garmin_routes.learning.store import LearningStore
from garmin_routes.tools.notes import fetch_places, format_table, main, open_readonly, write_csv


def _db(tmp_path: Path) -> Path:
    path = tmp_path / "learning.sqlite"
    store = LearningStore(path)
    run_id = store.create_run("run.fit", None, run_id="run1")
    lon, lat = lonlat(0, 1)
    store.save_analysis(
        run_id,
        started_at="2026-11-01T08:00:00",
        metrics={},
        events=[
            Event(kind="stop", lat=lat, lon=lon, t_s=60.0, magnitude=40.0, u=1, v=2),
            Event(kind="stop", lat=lat, lon=lon, t_s=120.0, magnitude=12.0, u=2, v=3),
        ],
        edge_stats=[],
        plan_geojson=None,
        actual_geojson={},
        matched_geojson={},
    )
    first, second = (e["id"] for e in store.get_run("run1")["events"])
    store.update_event("run1", first, label="level_crossing", permanence="occasional")
    store.update_event("run1", second, label="ignore", note="Zavazoval jsem boty")
    return path


def test_places_show_answers_notes_and_a_map_link(tmp_path: Path) -> None:
    places = fetch_places(open_readonly(_db(tmp_path)))
    assert [p["label"] for p in places] == ["železniční přejezd", "ignorovat"]
    assert places[0]["seconds"] == 40 and places[0]["permanence"] == "occasional"
    assert places[1]["note"] == "Zavazoval jsem boty"
    assert places[0]["where"].startswith("https://www.openstreetmap.org/?mlat=")
    text = format_table(places)
    assert "poznámka: Zavazoval jsem boty" in text and "železniční přejezd (occasional)" in text


def test_only_notes_keeps_places_with_own_words(tmp_path: Path) -> None:
    places = fetch_places(open_readonly(_db(tmp_path)), only_notes=True)
    assert [p["note"] for p in places] == ["Zavazoval jsem boty"]


def test_the_database_is_opened_read_only(tmp_path: Path) -> None:
    conn = open_readonly(_db(tmp_path))
    with pytest.raises(sqlite3.OperationalError):
        conn.execute("DELETE FROM events")


def test_csv_and_cli(tmp_path: Path, capsys: pytest.CaptureFixture[str]) -> None:
    db = _db(tmp_path)
    out = tmp_path / "mista.csv"
    assert main(["--db", str(db), "--csv", str(out)]) == 0
    assert "Zavazoval jsem boty" in out.read_text(encoding="utf-8-sig")
    assert main(["--db", str(tmp_path / "missing.sqlite")]) == 1
    assert "neexistuje" in capsys.readouterr().err
    write_csv([], tmp_path / "empty.csv")

"""The acceptance criteria in docs/ACCEPTANCE.md are guarded: each names a test that must exist."""

from __future__ import annotations

import re
from pathlib import Path

from fastapi.testclient import TestClient
from test_learned_api import _client, _learned_store

from garmin_routes.learning.report import build_report

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "ACCEPTANCE.md"
ROW = re.compile(r"^\| (AC-\d+) \| .+ \| (\S+?)::(.+?) \|$", re.MULTILINE)


def _criteria() -> list[tuple[str, str, str]]:
    return ROW.findall(DOC.read_text(encoding="utf-8"))


def _exists(path: str, name: str) -> bool:
    source = (ROOT / path).read_text(encoding="utf-8")
    if path.endswith(".py"):
        return re.search(rf"^(async )?def {re.escape(name)}\(", source, re.MULTILINE) is not None
    return f'it("{name}"' in source


def test_every_criterion_names_a_test_that_exists() -> None:
    rows = _criteria()
    assert len(rows) >= 15
    ids = [row[0] for row in rows]
    assert len(ids) == len(set(ids)), "duplicate criterion id"
    missing = [f"{cid}: {path}::{name}" for cid, path, name in rows if not _exists(path, name)]
    assert not missing, f"criteria without a test: {missing}"


def test_the_report_grows_from_nothing_to_reliable(tmp_path: Path) -> None:
    from garmin_routes.learning.store import LearningStore

    empty = build_report(LearningStore(tmp_path / "empty.sqlite"))
    assert empty.level == "none" and empty.runs == 0 and "nahraj" in empty.next_step.lower()

    store = _learned_store(tmp_path)
    report = build_report(store)
    assert report.level == "early" and report.runs == 1
    assert any("semafory" in line and "1 místo" in line for line in report.avoid)
    assert any("nepříjemným povrchem" in line for line in report.avoid)
    assert report.prefer == []

    for index in (2, 3):  # two more finished runs make the model reliable
        store.create_run(f"run{index}.fit", None, run_id=f"run{index}", state="done")
    assert build_report(store).level == "good"

    client = _client(tmp_path)
    body = client.get("/api/learned/report").json()
    assert body["level"] == "good" and body["runs"] == 3 and body["avoid"]


def test_switched_off_items_leave_the_report(tmp_path: Path) -> None:
    store = _learned_store(tmp_path)
    client: TestClient = _client(tmp_path)
    assert client.patch("/api/learned/stop:2", json={"enabled": False}).status_code == 200
    report = build_report(store)
    assert report.switched_off == 1
    assert all("semafory" not in line for line in report.avoid)
    assert client.get("/api/learned/report").json()["switched_off"] == 1


def test_stars_for_a_run_show_in_the_report(tmp_path: Path) -> None:
    from garmin_routes.learning.store import LearningStore

    store = LearningStore(tmp_path / "learning.sqlite")
    for index, stars in ((1, 5), (2, 4), (3, 1), (4, 3)):
        store.create_run(f"run{index}.fit", None, run_id=f"run{index}", state="done")
        store.set_rating(f"run{index}", stars)
    report = build_report(store)
    assert "hvězdiček" in report.headline
    assert any("4 nebo 5" in line and "2 běhy" in line for line in report.prefer)
    assert any("1 nebo 2" in line and "1 běh" in line for line in report.avoid)


def test_the_acceptance_tool_reads_every_row_of_the_table() -> None:
    from garmin_routes.tools.acceptance import parse_criteria

    rows = parse_criteria(DOC.read_text(encoding="utf-8"))
    assert [row[0] for row in rows] == [row[0] for row in _criteria()]
    assert all(row[1] and row[2] and row[3] for row in rows)

"""Places the runner marks on the map of a run (liked, unpleasant): store, model and API."""

from __future__ import annotations

from pathlib import Path

import pytest
from learning_support import fit_bytes, lonlat, nid, walk
from test_learning import LOOP, _analyse, _client, _confirm, _make_job, _saved_run, _upload

from garmin_routes.learning.model import (
    LIKED_MULTIPLIER,
    UNPLEASANT_MAX,
    build_learned_model,
    canonical_edge,
)
from garmin_routes.learning.store import EventNotFoundError, LearningStore, MarkError

# Ten metres beside the middle of the edge (0, 2) - (0, 3), which the loop runs along.
NEAR_LON, NEAR_LAT = lonlat(0.1, 2.5)
EDGE = canonical_edge(nid(0, 2), nid(0, 3))


def _marks(store: LearningStore, run_id: str) -> list[dict]:
    return [e for e in store.get_run(run_id)["events"] if e["kind"] == "mark"]


def test_a_mark_snaps_to_the_run_and_teaches_the_planner(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning.sqlite")
    run_id = _saved_run(store)
    assert store.get_run(run_id)["can_mark"] is True
    assert "edges" not in store.get_run(run_id)["matched"]["properties"]

    store.add_mark(run_id, NEAR_LAT, NEAR_LON, "liked")
    (mark,) = _marks(store, run_id)
    assert canonical_edge(mark["u"], mark["v"]) == EDGE
    assert (mark["label"], mark["confirmed"], mark["permanence"]) == ("liked", True, "permanent")
    assert mark["lat"] == pytest.approx(lonlat(0, 2.5)[1], abs=1e-6)  # on the street itself
    assert mark["t_s"] > 0  # roughly when the runner was there, for the order of the list

    liked = build_learned_model(store).edges[EDGE].multiplier
    assert liked == pytest.approx(LIKED_MULTIPLIER)

    store.update_event(run_id, mark["id"], label="unpleasant")
    assert build_learned_model(store).edges[EDGE].multiplier == pytest.approx(UNPLEASANT_MAX)


def test_a_mark_far_from_the_run_or_on_an_old_analysis_is_refused(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning.sqlite")
    run_id = _saved_run(store)
    far_lon, far_lat = lonlat(3, 3)  # the middle of the square: 300 m from the loop
    with pytest.raises(MarkError, match="blíž"):
        store.add_mark(run_id, far_lat, far_lon, "liked")
    with pytest.raises(ValueError):
        store.add_mark(run_id, NEAR_LAT, NEAR_LON, "ignore")

    old = _analyse(LOOP)
    old_run = store.create_run("old.fit", None)
    matched = dict(old.matched_geojson, properties={})  # analysed before marks existed
    store.save_analysis(
        old_run,
        started_at=old.started_at,
        metrics=old.metrics,
        events=old.events,
        edge_stats=old.edge_stats,
        plan_geojson=None,
        actual_geojson=old.actual_geojson,
        matched_geojson=matched,
    )
    assert store.get_run(old_run)["can_mark"] is False
    with pytest.raises(MarkError, match="Přepočítej"):
        store.add_mark(old_run, NEAR_LAT, NEAR_LON, "liked")


def test_only_marks_can_be_deleted(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning.sqlite")
    run_id = _saved_run(store)
    detected = store.get_run(run_id)["events"][0]
    with pytest.raises(EventNotFoundError):
        store.delete_mark(run_id, detected["id"])
    mark_id = store.add_mark(run_id, NEAR_LAT, NEAR_LON, "unpleasant")
    store.delete_mark(run_id, mark_id)
    assert _marks(store, run_id) == []


def test_a_reanalysis_keeps_the_marks_as_the_runners_own(tmp_path: Path) -> None:
    store = LearningStore(tmp_path / "learning.sqlite")
    run_id = _saved_run(store)
    store.add_mark(run_id, NEAR_LAT, NEAR_LON, "liked")
    again = _analyse(LOOP)
    store.save_analysis(
        run_id,
        started_at=again.started_at,
        metrics=again.metrics,
        events=again.events,
        edge_stats=again.edge_stats,
        plan_geojson=again.plan_geojson,
        actual_geojson=again.actual_geojson,
        matched_geojson=again.matched_geojson,
    )
    (mark,) = _marks(store, run_id)
    assert mark["label"] == "liked"
    assert "kept_from_earlier" not in mark["extra"]


def test_mark_endpoints(tmp_path: Path) -> None:
    _make_job(tmp_path)
    client, _runner = _client(tmp_path)
    run_id = _upload(client, fit_bytes(walk(LOOP))).json()["run_id"]
    _confirm(client, run_id, "job1-nature-1")
    assert client.get(f"/api/runs/{run_id}").json()["can_mark"] is True

    body = {"lat": NEAR_LAT, "lon": NEAR_LON, "label": "liked"}
    created = client.post(f"/api/runs/{run_id}/marks", json=body)
    assert created.status_code == 201
    (mark,) = [e for e in created.json()["events"] if e["kind"] == "mark"]

    far_lon, far_lat = lonlat(3, 3)
    far = client.post(f"/api/runs/{run_id}/marks", json={**body, "lat": far_lat, "lon": far_lon})
    assert far.status_code == 409 and "blíž" in far.json()["detail"]
    assert client.post(f"/api/runs/{run_id}/marks", json={**body, "label": "x"}).status_code == 422
    assert client.post("/api/runs/ghost123/marks", json=body).status_code == 404

    deleted = client.delete(f"/api/runs/{run_id}/marks/{mark['id']}")
    assert deleted.status_code == 200
    assert not [e for e in deleted.json()["events"] if e["kind"] == "mark"]
    assert client.delete(f"/api/runs/{run_id}/marks/{mark['id']}").status_code == 404


def test_a_console_without_czech_never_breaks_the_work(monkeypatch: pytest.MonkeyPatch) -> None:
    import io

    from garmin_routes.diagnostics import say

    raw = io.BytesIO()
    console = io.TextIOWrapper(raw, encoding="cp1252")
    monkeypatch.setattr("sys.stdout", console)
    say("Analýza běhu: přiřazení k mapě 3.1 s")
    console.flush()
    assert raw.getvalue().decode("cp1252").startswith("Analýza b?hu")

"""The runner's terrain wish (flat or hilly loops): planner ranking, job, API and AI checks."""

from __future__ import annotations

from collections.abc import Sequence
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from test_learn_planner import START, two_squares

from garmin_routes.ai.review import route_checks, runner_wishes
from garmin_routes.api.app import create_app
from garmin_routes.api.schemas import JobCreateRequest, StartPoint
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import read_status
from garmin_routes.api.worker import execute_job
from garmin_routes.config import LoopProfile
from garmin_routes.exceptions import RoutingError
from garmin_routes.loops import TERRAIN_MISSED_HINT, LoopPlanner, LoopResult
from garmin_routes.models import Coordinate, Route, Waypoint

# Square A lies north of the start, square B south: make the north the hilly side.
HILL_ASCENT_M = 40.0
FLAT_ASCENT_M = 2.0


def _north_is_hilly(track: Sequence[Coordinate]) -> float:
    return HILL_ASCENT_M if max(pt.lat for pt in track) > START.lat + 1e-6 else FLAT_ASCENT_M


def _loops(terrain: str, climb_of: Any = _north_is_hilly, **kwargs: Any) -> list[LoopResult]:
    return LoopPlanner(two_squares()).build_loops(
        start=START,
        targets_km=[0.4],
        profiles=[LoopProfile.MIXED],
        variants=1,
        tolerance=0.2,
        terrain=terrain,
        climb_of=climb_of,
        **kwargs,
    )


def _went_north(results: list[LoopResult]) -> bool:
    assert len(results) == 1
    return max(pt.lat for pt in results[0].route.track) > START.lat + 1e-6


def test_the_planner_picks_the_flat_or_the_hilly_loop_as_wished() -> None:
    assert _went_north(_loops("hilly")) is True
    assert _went_north(_loops("flat")) is False


def test_without_elevation_the_wish_is_skipped_and_said() -> None:
    messages: list[str] = []
    baseline = _loops("any")
    results = _loops(
        "flat", climb_of=lambda _track: None, progress_cb=lambda _p, _f, m: messages.append(m)
    )
    assert _went_north(results) == _went_north(baseline)
    assert TERRAIN_MISSED_HINT in messages


def test_a_failing_climb_never_fails_the_planning() -> None:
    def broken(_track: Sequence[Coordinate]) -> float:
        raise OSError("tile is damaged")

    assert len(_loops("hilly", climb_of=broken)) == 1


def test_an_unknown_terrain_is_refused() -> None:
    with pytest.raises(RoutingError):
        _loops("mountains")


# ------------------------------------------------------------------------- job


class _RecordingPlanner:
    calls: list[dict[str, Any]] = []

    def __init__(self, _graph: Any) -> None:
        pass

    def build_loops(self, start: Coordinate, **kwargs: Any) -> list[LoopResult]:
        type(self).calls.append(kwargs)
        route = Route(
            track=[start, Coordinate(lat=start.lat + 0.01, lon=start.lon), start],
            waypoints=[Waypoint("Start/Finish", start)],
            length_m=2_000.0,
        )
        return [
            LoopResult(
                file_name="mixed_2km_1.gpx",
                profile=LoopProfile.MIXED,
                target_km=2.0,
                variant_index=1,
                route=route,
                length_km=2.0,
                green_share_pct=10.0,
                unpaved_share_pct=0.0,
                max_distance_from_start_km=1.0,
                overlap_pct=0.0,
                node_ids=(1, 2, 1),
            )
        ]


class _Loader:
    def __init__(self, _data_dir: Path) -> None:
        pass

    def load(self, **_kwargs: Any) -> tuple[Any, None]:
        import networkx as nx

        return nx.MultiDiGraph(crs="epsg:4326"), None


def _run_job(tmp_path: Path, terrain: str) -> dict[str, Any]:
    _RecordingPlanner.calls = []
    job_dir = tmp_path / "jobs" / terrain
    request = JobCreateRequest(
        start=StartPoint(lat=49.59, lon=17.25, label="Start"),
        min_km=3.0,
        max_km=4.0,
        steps=1,
        profiles=["mixed"],
        variants=1,
        terrain=terrain,
    )
    execute_job(
        job_id=terrain,
        request=request,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=_Loader,
        planner_factory=_RecordingPlanner,
        elevation_factory=lambda _cache: None,
    )
    assert read_status(job_dir).state == "done"
    return _RecordingPlanner.calls[0]


def test_the_job_hands_the_wish_and_a_climb_measure_to_the_planner(tmp_path: Path) -> None:
    kwargs = _run_job(tmp_path, "hilly")
    assert kwargs["terrain"] == "hilly"
    # No elevation source here: the measure says "unknown", so the planner skips the wish.
    assert kwargs["climb_of"]([START, START]) is None


def test_no_wish_leaves_the_planner_call_as_it_was(tmp_path: Path) -> None:
    kwargs = _run_job(tmp_path, "any")
    assert "terrain" not in kwargs and "climb_of" not in kwargs


def test_the_api_takes_only_known_terrains(tmp_path: Path) -> None:
    class NoopRunner:
        def submit(self, *args: object) -> None: ...

    settings = Settings(data_dir=tmp_path)
    client = TestClient(create_app(settings=settings, job_runner=NoopRunner()))
    body = {"start": {"lat": 49.59, "lon": 17.25, "label": "Start"}, "terrain": "hilly"}
    assert client.post("/api/jobs", json=body).status_code == 202
    body["terrain"] = "mountains"
    assert client.post("/api/jobs", json=body).status_code == 422


# ------------------------------------------------------------------- AI review


def _props(ascent_m: float) -> dict[str, Any]:
    return {"id": "a", "profile": "mixed", "length_km": 10.0, "ascent_m": ascent_m}


def test_the_review_checks_the_climb_against_the_wish() -> None:
    flat = {"min_km": 8, "max_km": 12, "terrain": "flat"}
    hilly = {"min_km": 8, "max_km": 12, "terrain": "hilly"}
    assert "climbs 20 m per km although the runner wants a flat loop" in route_checks(
        _props(200), flat
    )
    assert "nearly flat (4 m per km) although the runner wants hills" in route_checks(
        _props(40), hilly
    )
    assert not [c for c in route_checks(_props(40), flat) if "per km" in c]
    no_wish = route_checks(_props(200), {"min_km": 8, "max_km": 12})
    assert not [c for c in no_wish if "per km" in c]
    assert runner_wishes(hilly)["terrain"] == "hilly"
    assert runner_wishes({})["terrain"] == "any"


def test_a_climbing_con_the_checks_did_not_confirm_is_dropped() -> None:
    from garmin_routes.ai.review import keep_supported

    con = "Trasa je dost kopcovitá, hodně stoupá."
    assert keep_supported([], [con], set()) == ([], [])
    assert keep_supported([], [con], {"climb"}) == ([], [con])

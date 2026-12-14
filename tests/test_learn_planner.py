"""Offline tests for the planner learning from earlier runs (model maths and routing)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import pytest
from learning_support import lonlat

from garmin_routes.api.schemas import JobCreateRequest, StartPoint
from garmin_routes.api.storage import read_routes_geojson, read_status
from garmin_routes.api.worker import execute_job
from garmin_routes.config import LoopProfile
from garmin_routes.learning.model import (
    LIKED_MULTIPLIER,
    MULTIPLIER_MAX,
    MULTIPLIER_MIN,
    OCCASIONAL_WEIGHT,
    RATING_WEIGHT,
    STOP_SECOND_COST_M,
    UNPLEASANT_MAX,
    Anchor,
    LearnedEdge,
    LearnedModel,
    LearnedNode,
    build_learned_model,
)
from garmin_routes.learning.models import EdgeStat, Event
from garmin_routes.learning.store import LearningStore
from garmin_routes.loops import LoopPlanner, LoopResult, learning_used_hint
from garmin_routes.models import Coordinate, Route, Waypoint

# Two squares of four 100 m edges that share only the start node, so both loops are 400 m
# long and equally good: the planner picks between them on learned costs alone.
SQUARE_A = {1: (0, 0), 2: (0, 1), 3: (1, 1), 4: (1, 0)}
SQUARE_B = {1: (0, 0), 5: (0, -1), 6: (-1, -1), 7: (-1, 0)}
START = Coordinate(lat=lonlat(0, 0)[1], lon=lonlat(0, 0)[0])
RUN_DAY = datetime(2026, 11, 1, 8, 0, 0, tzinfo=UTC)


def two_squares(only_a: bool = False) -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    nodes = dict(SQUARE_A) if only_a else {**SQUARE_A, **SQUARE_B}
    for node_id, (i, j) in nodes.items():
        lon, lat = lonlat(i, j)
        graph.add_node(node_id, x=lon, y=lat)
    cycles = [[1, 2, 3, 4, 1]] if only_a else [[1, 2, 3, 4, 1], [1, 5, 6, 7, 1]]
    for cycle in cycles:
        for a, b in zip(cycle, cycle[1:], strict=False):
            for u, v in ((a, b), (b, a)):
                graph.add_edge(
                    u,
                    v,
                    length=100.0,
                    highway="residential",
                    surface="asphalt",
                    way_id=1000 + min(u, v) * 10 + max(u, v),
                )
    return graph


def _loops(graph: nx.MultiDiGraph, learned: LearnedModel | None = None) -> list[LoopResult]:
    return LoopPlanner(graph).build_loops(
        start=START,
        targets_km=[0.4],
        profiles=[LoopProfile.MIXED],
        variants=1,
        tolerance=0.2,
        learned=learned,
    )


def _nodes_of(results: list[LoopResult]) -> set[int]:
    return {node for res in results for node in res.node_ids}


# ---------------------------------------------------------------- learned model


def _store(tmp_path: Path, runs: list[tuple[list[Event], list[EdgeStat]]]) -> LearningStore:
    """A learning database with one finished run per (events, edge_stats) pair."""
    store = LearningStore(tmp_path / "learning.sqlite")
    for idx, (events, stats) in enumerate(runs, start=1):
        run_id = store.create_run(f"run{idx}.fit", None, run_id=f"run{idx}")
        store.save_analysis(
            run_id,
            started_at=RUN_DAY.isoformat(),
            metrics={},
            events=events,
            edge_stats=stats,
            plan_geojson=None,
            actual_geojson={},
            matched_geojson={},
        )
    return store


def _stop(magnitude: float = 30.0, u: int = 1, v: int = 2) -> Event:
    lon, lat = lonlat(0, 1)
    return Event(kind="stop", lat=lat, lon=lon, t_s=60.0, magnitude=magnitude, u=u, v=v)


def _pass(u: int = 1, v: int = 2) -> EdgeStat:
    return EdgeStat(
        u=u, v=v, way_id=1012, length_m=100.0, time_s=36.0, median_speed=2.8, n_points=36
    )


def _ref(store: LearningStore, run_id: str = "run1") -> datetime:
    """The moment a run was stored, so decay in the tests starts from exactly zero."""
    return datetime.fromisoformat(store.get_run(run_id)["created_at"])


def _label(store: LearningStore, run_id: str, label: str, permanence: str | None = None) -> None:
    for event in store.get_run(run_id)["events"]:
        store.update_event(run_id, event["id"], label=label, permanence=permanence)


def test_a_confirmed_stop_becomes_an_expected_waiting_cost(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light")
    model = build_learned_model(store, now=_ref(store))
    assert model.nodes[2].stop_s == 30.0  # stopped every recorded pass, user-confirmed
    assert model.nodes[2].cost_m == 30.0 * STOP_SECOND_COST_M
    assert model.items == 1
    assert not model.is_empty


def test_a_stop_in_one_of_four_passes_costs_a_quarter(tmp_path: Path) -> None:
    runs: list[tuple[list[Event], list[EdgeStat]]] = [([_stop(40.0)], [_pass()])]
    runs += [([], [_pass()]) for _ in range(3)]  # three more runs passed without stopping
    store = _store(tmp_path, runs)
    _label(store, "run1", "traffic_light")
    model = build_learned_model(store, now=_ref(store))
    assert model.nodes[2].stop_s == 10.0  # 40 s expected on a quarter of the passes


def test_items_decay_with_a_ninety_day_half_life(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light")
    fresh = build_learned_model(store, now=_ref(store)).nodes[2].stop_s
    half = build_learned_model(store, now=_ref(store) + timedelta(days=90)).nodes[2].stop_s
    quarter = build_learned_model(store, now=_ref(store) + timedelta(days=180)).nodes[2].stop_s
    assert fresh == 30.0
    assert half == fresh / 2
    assert quarter == fresh / 4


def test_auto_detected_items_count_at_most_thirty_percent(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])  # never confirmed by the user
    model = build_learned_model(store, now=_ref(store))
    assert 0.0 < model.nodes[2].stop_s <= 30.0 * 0.3


def test_ignored_items_change_nothing(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "ignore")
    model = build_learned_model(store, now=_ref(store))
    assert model.is_empty
    assert model.items == 0
    # And a route planned with that model is the one planned without any learning.
    graph = two_squares()
    assert _nodes_of(_loops(graph, model)) == _nodes_of(_loops(graph))


def test_permanently_blocked_removes_the_edge_but_occasionally_blocked_only_costs(
    tmp_path: Path,
) -> None:
    lon, lat = lonlat(0, 1)
    blocked = Event(
        kind="skipped_segment", lat=lat, lon=lon, t_s=10.0, magnitude=100.0, u=1, v=2, way_id=1012
    )
    store = _store(tmp_path, [([blocked], [])])
    _label(store, "run1", "blocked", "permanent")
    permanent = build_learned_model(store, now=_ref(store))
    assert permanent.edges[(1, 2)].blocked is True

    _label(store, "run1", "blocked", "occasional")
    occasional = build_learned_model(store, now=_ref(store))
    assert occasional.edges[(1, 2)].blocked is False
    assert occasional.edges[(1, 2)].multiplier > 1.0


def test_multipliers_stay_within_the_clamp(tmp_path: Path) -> None:
    lon, lat = lonlat(0, 1)
    unpleasant = Event(
        kind="detour", lat=lat, lon=lon, t_s=10.0, magnitude=200.0, u=1, v=2, way_id=1012
    )
    slow = Event(
        kind="slow_segment",
        lat=lat,
        lon=lon,
        t_s=20.0,
        magnitude=40.0,
        u=1,
        v=2,
        way_id=1012,
        extra={"length_m": 100.0, "time_lost_s": 30.0},
    )
    store = _store(tmp_path, [([unpleasant, slow], [_pass()])])
    store.update_event("run1", store.get_run("run1")["events"][0]["id"], label="unpleasant")
    model = build_learned_model(store, now=_ref(store))
    assert model.edges[(1, 2)].multiplier == MULTIPLIER_MAX  # two penalties, clamped

    liked = _store(tmp_path / "liked", [([unpleasant], [_pass()])])
    _label(liked, "run1", "liked")
    entry = build_learned_model(liked, now=_ref(liked)).edges[(1, 2)]
    assert MULTIPLIER_MIN <= entry.multiplier < 1.0
    assert round(entry.multiplier, 2) == 0.85


def test_a_confusing_junction_only_creates_a_hint(tmp_path: Path) -> None:
    lon, lat = lonlat(0, 1)
    event = Event(
        kind="detour", lat=lat, lon=lon, t_s=10.0, magnitude=120.0, u=1, v=2, way_id=1012
    )
    store = _store(tmp_path, [([event], [_pass()])])
    _label(store, "run1", "confusing_junction")
    model = build_learned_model(store, now=_ref(store))
    assert model.hints == {(1, 2): "junction"}
    assert model.is_empty  # a hint costs nothing


def test_a_broken_learning_database_is_ignored(tmp_path: Path) -> None:
    class _Broken:
        def learned_events(self) -> list[dict[str, Any]]:
            raise sqlite_error()

    def sqlite_error() -> Exception:
        return RuntimeError("database is locked")

    assert build_learned_model(_Broken()).is_empty  # type: ignore[arg-type]


# ---------------------------------------------------------------- routing


def test_a_learned_stop_is_avoided_when_an_equal_alternative_exists() -> None:
    graph = two_squares()
    plain = _nodes_of(_loops(graph))
    assert 6 in plain  # without learning the planner happens to use the second square

    learned = LearnedModel(nodes={6: LearnedNode(stop_s=30.0, items=2)}, items=2)
    avoided = _loops(graph, learned)
    assert 6 not in _nodes_of(avoided)
    assert set(_nodes_of(avoided)) == set(SQUARE_A)
    assert avoided[0].length_km == 0.4  # the alternative is just as long
    assert avoided[0].expected_stop_s == 0.0 and avoided[0].learned_items_used == 0


def test_a_blocked_edge_is_never_used() -> None:
    learned = LearnedModel(edges={(5, 6): LearnedEdge(blocked=True, items=1)}, items=1)
    results = _loops(two_squares(), learned)
    assert results
    for res in results:
        pairs = set(zip(res.node_ids, res.node_ids[1:], strict=False))
        assert (5, 6) not in pairs and (6, 5) not in pairs


def test_an_unavoidable_stop_is_reported_in_the_metrics() -> None:
    learned = LearnedModel(nodes={3: LearnedNode(stop_s=30.0, items=2)}, items=2)
    results = _loops(two_squares(only_a=True), learned)
    assert results[0].expected_stop_s == 30.0
    assert results[0].learned_items_used == 2
    assert learning_used_hint(2) == "Trasy berou v potaz 2 poznatky z dřívějších běhů."


def test_switching_learning_off_gives_the_old_result() -> None:
    graph = two_squares()
    learned = LearnedModel(nodes={6: LearnedNode(stop_s=30.0, items=2)}, items=2)
    with_learning = _loops(graph, learned)
    without = _loops(graph, None)
    assert _nodes_of(with_learning) != _nodes_of(without)
    assert _nodes_of(without) == _nodes_of(_loops(graph))  # unchanged by the learned model
    assert all(res.expected_stop_s == 0.0 for res in without)
    assert all(res.learned_items_used == 0 for res in without)


def test_an_item_is_matched_by_coordinates_after_a_rebuild() -> None:
    """The map was rebuilt and node 6 is now node 999, but it is still the same place."""
    lon, lat = lonlat(-1, -1)  # where node 6 sits
    learned = LearnedModel(
        nodes={999: LearnedNode(stop_s=30.0, items=2)},
        node_anchors=[Anchor(lat=lat, lon=lon, node=999)],
        items=2,
    )
    assert 6 not in _nodes_of(_loops(two_squares(), learned))


def test_a_stop_far_from_every_node_is_not_matched() -> None:
    learned = LearnedModel(
        nodes={999: LearnedNode(stop_s=30.0, items=2)},
        node_anchors=[Anchor(lat=lonlat(5, 5)[1], lon=lonlat(5, 5)[0], node=999)],
        items=2,
    )
    graph = two_squares()
    assert _nodes_of(_loops(graph, learned)) == _nodes_of(_loops(graph))


# ---------------------------------------------------------------- worker and request


class _OneNodeLoader:
    def load(self, center: Coordinate, **_kwargs: Any) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        graph = nx.MultiDiGraph(crs="epsg:4326")
        graph.add_node(1, x=center.lon, y=center.lat)
        return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")


def _recording_planner(calls: list[dict[str, Any]]) -> Any:
    class _Planner:
        def __init__(self, _graph: nx.MultiDiGraph) -> None:
            pass

        def build_loops(self, start: Coordinate, **kwargs: Any) -> list[LoopResult]:
            calls.append(kwargs)
            route = Route(
                track=[start, Coordinate(lat=start.lat + 0.01, lon=start.lon), start],
                waypoints=[Waypoint("Start/Finish", start)],
                length_m=10_100.0,
            )
            return [
                LoopResult(
                    file_name="x.gpx",
                    profile=kwargs["profiles"][0],
                    target_km=10.0,
                    variant_index=1,
                    route=route,
                    length_km=10.1,
                    green_share_pct=50.0,
                    unpaved_share_pct=20.0,
                    max_distance_from_start_km=3.0,
                    overlap_pct=5.0,
                    expected_stop_s=45.0,
                    learned_items_used=3,
                )
            ]

    return _Planner


def _request(**extra: Any) -> JobCreateRequest:
    return JobCreateRequest(
        start=StartPoint(lat=START.lat, lon=START.lon, label="Olomouc", country_code="cz"),
        min_km=10.0,
        max_km=10.0,
        steps=1,
        profiles=["nature"],
        variants=1,
        **extra,
    )


def test_the_request_uses_learning_by_default() -> None:
    assert _request().use_learning is True
    assert _request(use_learning=False).use_learning is False


def test_worker_passes_the_learned_model_and_exports_the_metrics(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light")

    calls: list[dict[str, Any]] = []
    job_dir = tmp_path / "jobs" / "j1"
    execute_job(
        job_id="j1",
        request=_request(),
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner(calls),
    )
    assert read_status(job_dir).state == "done"
    learned = calls[0]["learned"]
    assert learned.nodes[2].stop_s == pytest.approx(30.0, rel=1e-4)

    props = read_routes_geojson(job_dir).features[1].properties
    assert props.expected_stop_s == 45.0
    assert props.learned_items_used == 3
    gpx_text = (job_dir / "gpx" / "j1-nature-1.gpx").read_text(encoding="utf-8")
    assert "Expected stops: 45 s" in gpx_text
    assert "Learned items: 3" in gpx_text


def test_worker_skips_learning_when_switched_off_or_unavailable(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light")

    off: list[dict[str, Any]] = []
    execute_job(
        job_id="j2",
        request=_request(use_learning=False),
        job_dir=tmp_path / "jobs" / "j2",
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner(off),
    )
    assert "learned" not in off[0]

    empty: list[dict[str, Any]] = []
    execute_job(
        job_id="j3",
        request=_request(),
        job_dir=tmp_path / "fresh" / "jobs" / "j3",
        data_dir=tmp_path / "fresh",  # no learning database here at all
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner(empty),
    )
    assert "learned" not in empty[0]


def test_an_occasional_stop_counts_less_than_a_permanent_one(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light", "permanent")
    permanent = build_learned_model(store, now=_ref(store)).nodes[2].stop_s
    _label(store, "run1", "traffic_light", "occasional")
    occasional = build_learned_model(store, now=_ref(store)).nodes[2].stop_s
    assert 0.0 < occasional < permanent
    assert occasional == pytest.approx(permanent * OCCASIONAL_WEIGHT)


def test_an_event_note_is_kept_with_the_event_and_can_be_cleared(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    event_id = store.get_run("run1")["events"][0]["id"]
    store.update_event("run1", event_id, label="ignore", note="  Zavazoval jsem si boty  ")
    event = store.get_run("run1")["events"][0]
    assert event["extra"]["note"] == "Zavazoval jsem si boty"
    assert event["label"] == "ignore" and event["confirmed"] is True
    store.update_event("run1", event_id, note="")
    assert "note" not in store.get_run("run1")["events"][0]["extra"]


# ---------------------------------------------------------------- stars for a whole run


def test_stars_nudge_the_edges_of_a_run_weakly(tmp_path: Path) -> None:
    store = _store(tmp_path, [([], [_pass(1, 2), _pass(2, 3)])])
    assert build_learned_model(store, now=_ref(store)).is_empty  # no stars, nothing learned

    store.set_rating("run1", 5)
    liked = build_learned_model(store, now=_ref(store))
    best = 1 - (1 - LIKED_MULTIPLIER) * RATING_WEIGHT
    assert liked.edges[(1, 2)].multiplier == pytest.approx(best)
    assert liked.edges[(2, 3)].multiplier == liked.edges[(1, 2)].multiplier
    assert liked.rated_edges == 2 and liked.items == 0  # stars are not learned places

    store.set_rating("run1", 1)
    disliked = build_learned_model(store, now=_ref(store))
    worst = 1 + (UNPLEASANT_MAX - 1) * RATING_WEIGHT
    assert disliked.edges[(1, 2)].multiplier == pytest.approx(worst)
    assert disliked.edges[(1, 2)].blocked is False  # stars never close an edge

    store.set_rating("run1", 3)
    assert build_learned_model(store, now=_ref(store)).is_empty  # three stars are neutral
    store.set_rating("run1", None)
    assert store.get_run("run1")["rating"] is None
    with pytest.raises(ValueError, match="hvězdiček"):
        store.set_rating("run1", 6)


def test_stars_of_several_runs_are_averaged_and_fade(tmp_path: Path) -> None:
    store = _store(tmp_path, [([], [_pass()]), ([], [_pass()])])
    store.set_rating("run1", 5)
    store.set_rating("run2", 1)
    assert (1, 2) not in build_learned_model(store, now=_ref(store)).edges  # they cancel out

    store.set_rating("run2", 5)
    fresh = build_learned_model(store, now=_ref(store)).edges[(1, 2)].multiplier
    aged = build_learned_model(store, now=_ref(store) + timedelta(days=90))
    later = aged.edges[(1, 2)].multiplier
    assert fresh < later < 1.0


def test_a_confirmed_answer_wins_over_stars(tmp_path: Path) -> None:
    lon, lat = lonlat(0, 1)
    slow = Event(kind="slow_segment", lat=lat, lon=lon, t_s=10.0, magnitude=50.0, u=1, v=2)
    store = _store(tmp_path, [([slow], [_pass()])])
    _label(store, "run1", "unpleasant")
    before = build_learned_model(store, now=_ref(store)).edges[(1, 2)].multiplier
    store.set_rating("run1", 5)
    assert build_learned_model(store, now=_ref(store)).edges[(1, 2)].multiplier == before

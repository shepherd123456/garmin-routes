"""Offline tests for the hint waypoints in the exported GPX."""

from __future__ import annotations

import math
import re
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
from click.testing import CliRunner
from learning_support import lonlat
from test_learn_planner import _label, _pass, _request, _stop, _store

from garmin_routes.api.storage import read_status
from garmin_routes.api.worker import execute_job
from garmin_routes.hints import (
    MAX_NAME_LEN,
    build_hint_waypoints,
    route_with_hints,
    safe_name,
    turn_direction,
)
from garmin_routes.learning.model import Anchor, LearnedModel, LearnedNode
from garmin_routes.loops import LoopResult
from garmin_routes.loops_cli import main as loops_main
from garmin_routes.models import Coordinate, Route, Waypoint

# Grid positions (row, column) of a path that runs east, turns left (north), then right (east):
#   5 6
#   4      node 4 = (1, 2), node 5 = (1, 3)
# 1 2 3    nodes 1..3 = (0, 0), (0, 1), (0, 2)
LEFT_PATH = {1: (0, 0), 2: (0, 1), 3: (0, 2), 4: (1, 2), 5: (1, 3), 6: (1, 4)}
# East, then right (south).
RIGHT_PATH = {1: (0, 0), 2: (0, 1), 3: (0, 2), 4: (-1, 2), 5: (-1, 3)}


def _graph(nodes: dict[int, tuple[int, int]]) -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    for node_id, (i, j) in nodes.items():
        lon, lat = lonlat(i, j)
        graph.add_node(node_id, x=lon, y=lat)
    return graph


def _coords(graph: nx.MultiDiGraph, ids: list[int]) -> list[Coordinate]:
    return [Coordinate(lat=graph.nodes[n]["y"], lon=graph.nodes[n]["x"]) for n in ids]


def _model(**kwargs: Any) -> LearnedModel:
    return LearnedModel(**kwargs)


# ---------------------------------------------------------------- directions and names


def test_the_turn_direction_uses_a_thirty_degree_threshold() -> None:
    left = _coords(_graph(LEFT_PATH), [1, 2, 3, 4, 5])
    assert turn_direction(left, 2) == "Vlevo"
    assert turn_direction(left, 1) == "Rovne"
    right = _coords(_graph(RIGHT_PATH), [1, 2, 3, 4, 5])
    assert turn_direction(right, 2) == "Vpravo"

    # A bend of 20 degrees is still "straight on", one of 40 degrees is a turn.
    lon0, lat0 = lonlat(0, 0)
    deg_per_m_lon = (lonlat(0, 1)[0] - lon0) / 100.0
    deg_per_m_lat = (lonlat(1, 0)[1] - lat0) / 100.0

    def bent(degrees: float) -> list[Coordinate]:
        east, north = math.cos(math.radians(degrees)), math.sin(math.radians(degrees))
        metres = [(0.0, 0.0), (100.0, 0.0), (100.0 + 100.0 * east, 100.0 * north)]
        return [
            Coordinate(lat=lat0 + y * deg_per_m_lat, lon=lon0 + x * deg_per_m_lon)
            for x, y in metres
        ]

    assert turn_direction(bent(20.0), 1) == "Rovne"
    assert turn_direction(bent(40.0), 1) == "Vlevo"
    assert turn_direction(bent(-40.0), 1) == "Vpravo"


def test_no_direction_at_the_ends_of_a_path() -> None:
    coords = _coords(_graph(LEFT_PATH), [1, 2, 3])
    assert turn_direction(coords, 0) is None
    assert turn_direction(coords, 2) is None


def test_names_are_ascii_short_and_free_of_special_characters() -> None:
    assert safe_name("Rovně") == "Rovne"
    assert safe_name("Semafor ~25 s") == "Semafor ~25 s"
    assert safe_name("Přejezd (železniční) <&>") == "Prejezd zeleznicni"
    long = safe_name("Velmi dlouhý název odbočky u rybníka")
    assert len(long) <= MAX_NAME_LEN
    assert long == long.rstrip()


# ---------------------------------------------------------------- building the hints


def test_a_confusing_junction_gets_the_direction_to_take() -> None:
    graph = _graph(LEFT_PATH)
    # The runner got lost where the edge 3-4 starts, i.e. at node 3.
    waypoints = build_hint_waypoints(graph, [1, 2, 3, 4, 5, 6], _model(hints={(3, 4): "junction"}))
    assert [w.name for w in waypoints] == ["Vlevo"]
    assert waypoints[0].coord == _coords(graph, [3])[0]

    waypoints = build_hint_waypoints(graph, [1, 2, 3, 4, 5, 6], _model(hints={(2, 3): "junction"}))
    assert [w.name for w in waypoints] == ["Rovne"]

    right = build_hint_waypoints(
        _graph(RIGHT_PATH), [1, 2, 3, 4, 5], _model(hints={(3, 4): "junction"})
    )
    assert [w.name for w in right] == ["Vpravo"]


def test_a_junction_is_found_whichever_way_the_edge_was_run() -> None:
    graph = _graph(LEFT_PATH)
    waypoints = build_hint_waypoints(graph, [1, 2, 3, 4, 5, 6], _model(hints={(3, 4): "junction"}))
    assert waypoints, "hints are stored with the smaller node id first"
    reversed_key = build_hint_waypoints(
        graph, [1, 2, 3, 4, 5, 6], _model(hints={(4, 3): "junction"})
    )
    assert reversed_key == []  # (4, 3) is not a canonical key, so it never occurs in a model


def test_a_learned_wait_of_fifteen_seconds_or_more_gets_a_waypoint() -> None:
    graph = _graph(LEFT_PATH)
    ids = [1, 2, 3, 4, 5, 6]
    model = _model(nodes={3: LearnedNode(stop_s=25.4, items=2), 4: LearnedNode(stop_s=14.9)})
    names = [w.name for w in build_hint_waypoints(graph, ids, model)]
    assert names == ["Semafor ~25 s"]

    crossing = _model(nodes={4: LearnedNode(stop_s=30.0, label="level_crossing")})
    assert [w.name for w in build_hint_waypoints(graph, ids, crossing)] == ["Prejezd ~30 s"]


def test_a_turn_and_a_wait_at_one_node_make_two_short_waypoints() -> None:
    graph = _graph(LEFT_PATH)
    model = _model(hints={(3, 4): "junction"}, nodes={3: LearnedNode(stop_s=25.0)})
    names = [w.name for w in build_hint_waypoints(graph, [1, 2, 3, 4, 5, 6], model)]
    assert names == ["Vlevo", "Semafor ~25 s"]
    assert all(len(name) <= MAX_NAME_LEN for name in names)


def test_the_start_and_the_finish_get_no_hint() -> None:
    graph = _graph({1: (0, 0), 2: (0, 1), 3: (1, 1), 4: (1, 0)})
    # The first edge starts at the start node and node 1 is also the finish.
    model = _model(hints={(1, 2): "junction"}, nodes={1: LearnedNode(stop_s=40.0)})
    assert build_hint_waypoints(graph, [1, 2, 3, 4, 1], model) == []

    # Mid-route the edge back to the start still starts at node 4, where the runner decides.
    inside = _model(hints={(1, 4): "junction"})
    assert [w.name for w in build_hint_waypoints(graph, [1, 2, 3, 4, 1], inside)] == ["Vlevo"]


def test_a_route_through_a_known_place_twice_gets_a_hint_each_time() -> None:
    graph = _graph(LEFT_PATH)
    model = _model(nodes={3: LearnedNode(stop_s=20.0)})
    waypoints = build_hint_waypoints(graph, [1, 2, 3, 4, 3, 2, 1, 2, 3, 4], model)
    # Same name at the same place is listed once; a watch would only show a pile of dots.
    assert [w.name for w in waypoints] == ["Semafor ~20 s"]


def test_an_item_is_found_by_coordinates_after_a_map_rebuild() -> None:
    graph = _graph(LEFT_PATH)
    lon, lat = lonlat(0, 2.05)  # about 5 m from node 3
    model = _model(
        nodes={999: LearnedNode(stop_s=33.0)},
        node_anchors=[Anchor(lat, lon, node=999)],
        hints={(998, 997): "junction"},
        hint_anchors=[Anchor(lat, lon, edge=(997, 998))],
    )
    names = [w.name for w in build_hint_waypoints(graph, [1, 2, 3, 4, 5, 6], model)]
    assert names == ["Vlevo", "Semafor ~33 s"]

    far_lon, far_lat = lonlat(3, 8)
    far = _model(
        nodes={999: LearnedNode(stop_s=33.0)}, node_anchors=[Anchor(far_lat, far_lon, node=999)]
    )
    assert build_hint_waypoints(graph, [1, 2, 3, 4, 5, 6], far) == []


def test_nothing_is_added_without_a_model_or_for_unknown_nodes() -> None:
    graph = _graph(LEFT_PATH)
    assert build_hint_waypoints(graph, [1, 2, 3, 4], None) == []
    assert build_hint_waypoints(graph, [], _model(nodes={3: LearnedNode(stop_s=20.0)})) == []
    assert build_hint_waypoints(graph, [90, 91, 92], _model(nodes={91: LearnedNode(30.0)})) == []


def test_route_with_hints_keeps_the_existing_waypoints() -> None:
    graph = _graph(LEFT_PATH)
    start = Coordinate(lat=graph.nodes[1]["y"], lon=graph.nodes[1]["x"])
    route = Route(track=[start], waypoints=[Waypoint("Start/Finish", start)], length_m=1.0)
    model = _model(nodes={3: LearnedNode(stop_s=20.0)})

    result = route_with_hints(route, [1, 2, 3, 4], graph, model)
    assert [w.name for w in result.waypoints] == ["Start/Finish", "Semafor ~20 s"]
    assert route_with_hints(route, [1, 2, 3, 4], graph, None) is route
    assert route_with_hints(route, [], graph, model) is route


def test_a_failure_while_building_hints_keeps_the_plain_route() -> None:
    class _BrokenModel(LearnedModel):
        def node_entry(self, node_id: int) -> Any:
            raise RuntimeError("boom")

    graph = _graph(LEFT_PATH)
    start = Coordinate(lat=0.0, lon=0.0)
    route = Route(track=[start], waypoints=[], length_m=1.0)
    assert route_with_hints(route, [1, 2, 3, 4], graph, _BrokenModel()) is route


# ---------------------------------------------------------------- worker and CLI


class _PathLoader:
    def load(self, center: Coordinate, **_kwargs: Any) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        graph = _graph({1: (0, 0), 2: (0, 1), 3: (1, 1), 4: (1, 0)})
        return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")


def _path_planner(calls: list[dict[str, Any]]) -> Any:
    class _Planner:
        def __init__(self, graph: nx.MultiDiGraph) -> None:
            self._graph = graph

        def build_loops(self, start: Coordinate, **kwargs: Any) -> list[LoopResult]:
            calls.append(kwargs)
            ids = (1, 2, 3, 4, 1)
            route = Route(
                track=_coords(self._graph, list(ids)),
                waypoints=[Waypoint("Start/Finish", start)],
                length_m=400.0,
            )
            return [
                LoopResult(
                    file_name="x.gpx",
                    profile=kwargs["profiles"][0],
                    target_km=0.4,
                    variant_index=1,
                    route=route,
                    length_km=0.4,
                    green_share_pct=50.0,
                    unpaved_share_pct=20.0,
                    max_distance_from_start_km=0.1,
                    overlap_pct=0.0,
                    node_ids=ids,
                )
            ]

    return _Planner


def _wpt_names(gpx_path: Path) -> list[str]:
    text = gpx_path.read_text(encoding="utf-8")
    return re.findall(r"<wpt[^>]*>\s*<name>([^<]*)</name>", text)


def _run_job(tmp_path: Path, job_id: str, calls: list[dict[str, Any]], **extra: Any) -> Path:
    job_dir = tmp_path / "jobs" / job_id
    execute_job(
        job_id=job_id,
        request=_request(**extra),
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _PathLoader(),
        planner_factory=_path_planner(calls),
    )
    assert read_status(job_dir).state == "done"
    return job_dir / "gpx" / f"{job_id}-nature-1.gpx"


def test_the_request_has_hints_on_by_default() -> None:
    assert _request().hints is True
    assert _request(hints=False).hints is False


def test_the_worker_writes_hint_waypoints_into_the_gpx(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light")

    calls: list[dict[str, Any]] = []
    gpx = _run_job(tmp_path, "j1", calls)
    assert _wpt_names(gpx) == ["Start/Finish", "Semafor ~30 s"]
    assert "learned" in calls[0]


def test_hints_can_be_switched_off(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light")

    calls: list[dict[str, Any]] = []
    gpx = _run_job(tmp_path, "j2", calls, hints=False)
    assert _wpt_names(gpx) == ["Start/Finish"]


def test_hints_do_not_depend_on_the_planner_using_what_was_learned(tmp_path: Path) -> None:
    store = _store(tmp_path, [([_stop(30.0)], [_pass()])])
    _label(store, "run1", "traffic_light")

    calls: list[dict[str, Any]] = []
    gpx = _run_job(tmp_path, "j3", calls, use_learning=False)
    assert "learned" not in calls[0]
    assert "Semafor ~30 s" in _wpt_names(gpx)


def test_without_anything_learned_the_gpx_is_unchanged(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    gpx = _run_job(tmp_path / "fresh", "j4", calls)
    assert _wpt_names(gpx) == ["Start/Finish"]


def test_the_cli_offers_the_hints_option() -> None:
    result = CliRunner().invoke(loops_main, ["--help"])
    assert result.exit_code == 0
    assert "--hints" in result.output
    assert "--no-hints" in result.output

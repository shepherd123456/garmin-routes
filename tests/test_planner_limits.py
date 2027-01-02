"""Where a loop may start, which loops are judged and how long they say they are (made-up map)."""

from __future__ import annotations

import itertools
import random

import networkx as nx
import pytest
import shapely
from learning_support import lonlat, make_grid, nid

from garmin_routes.borders import BorderLine, BorderLines, apply_borders
from garmin_routes.config import LoopProfile
from garmin_routes.exceptions import RoutingError
from garmin_routes.geometry import haversine, path_length_m
from garmin_routes.loops import LoopPlanner, LoopResult, _thin_track
from garmin_routes.models import Coordinate
from garmin_routes.osm import enrich_graph_attributes
from garmin_routes.route_check import SMALL_LOOP, check_route


def _at(row: float, col: float) -> Coordinate:
    lon, lat = lonlat(row, col)
    return Coordinate(lat=lat, lon=lon)


def _town(graph: nx.MultiDiGraph, size: int, row: int, col: int, first_id: int) -> None:
    """Add a grid of streets of its own, joined to nothing else."""
    town = make_grid(size)
    for node in town:
        lon, lat = lonlat(row + node // 100, col + node % 100)
        graph.add_node(first_id + node, x=lon, y=lat)
    for u, v, data in town.edges(data=True):
        graph.add_edge(first_id + u, first_id + v, **data)


def _village_and_town(gap: int) -> nx.MultiDiGraph:
    """A village of 4 x 4 streets (ids below 1000) and a town `gap` blocks east of it."""
    graph = nx.MultiDiGraph(crs="epsg:4326")
    _town(graph, 4, 0, 0, 0)
    _town(graph, 15, 0, 3 + gap, 10_000)
    enrich_graph_attributes(graph)
    return graph


def _loops(graph: nx.MultiDiGraph, start: Coordinate, km: list[float]) -> list[LoopResult]:
    profiles = (LoopProfile.NATURE, LoopProfile.MIXED, LoopProfile.FAR)
    return LoopPlanner(graph).build_loops(start, km, profiles, tolerance=0.1)


# ---------------------------------------------------------------- the start


def test_a_loop_starts_where_the_runner_is_not_in_the_largest_town() -> None:
    loops = _loops(_village_and_town(10), _at(1, 1), [1.0, 3.0])
    assert loops and {loop.node_ids[0] for loop in loops} == {nid(1, 1)}


def test_streets_too_few_for_a_loop_give_way_to_a_network_near_by() -> None:
    graph = _village_and_town(2)  # the town begins 200 m from the village
    start = _at(1, 3)
    loops = _loops(graph, start, [3.0])
    assert loops and all(loop.node_ids[0] >= 10_000 for loop in loops)
    assert all(haversine(start, loop.route.track[0]) < 300 for loop in loops)


@pytest.mark.parametrize("away", [5, 400])  # 500 m, and further than the planner looks at all
def test_a_start_far_from_every_street_is_refused_in_czech(away: int) -> None:
    graph = make_grid(12)
    enrich_graph_attributes(graph)
    with pytest.raises(RoutingError, match="Zvol"):
        _loops(graph, _at(5, -away), [2.0])


def test_a_start_by_a_border_stays_on_its_side_of_it() -> None:
    """Abroad is nearer and larger; home has a few streets 200 m away and a town further on."""
    graph = nx.MultiDiGraph(crs="epsg:4326")
    _town(graph, 15, 10, 0, 10_000)  # abroad, 100 m from the start
    _town(graph, 4, 4, 5, 0)  # home
    enrich_graph_attributes(graph)
    line = shapely.LineString([lonlat(9.5, -30), lonlat(9.5, 45)])
    graph = apply_borders(graph, BorderLines([BorderLine(line, frozenset({"SK", "UA"}))]), "sk")
    loops = _loops(graph, _at(9, 6), [1.0])
    assert loops and all(max(loop.node_ids) < 1000 for loop in loops)


def _wide_grid(size: int, block: int) -> nx.MultiDiGraph:
    """Streets with a junction only every `block` hundred metres."""
    graph = nx.MultiDiGraph(crs="epsg:4326")
    for i, j in itertools.product(range(size), repeat=2):
        lon, lat = lonlat(i * block, j * block)
        graph.add_node(nid(i, j), x=lon, y=lat)
    for i, j in itertools.product(range(size), repeat=2):
        for a, b in ((i + 1, j), (i, j + 1)):
            if a < size and b < size:
                ends = (nid(i, j), nid(a, b))
                metres = haversine(_at(i * block, j * block), _at(a * block, b * block))
                for u, v in (ends, ends[::-1]):
                    graph.add_edge(u, v, length=metres, highway="residential")
    enrich_graph_attributes(graph)
    return graph


def _far_start(graph: nx.MultiDiGraph, start: Coordinate, km: list[float]):
    planner = LoopPlanner(graph)
    profiles = (LoopProfile.MIXED, LoopProfile.FAR)
    return planner.build_loops(start, km, profiles, tolerance=0.1), planner.notes


def test_a_start_on_a_long_street_is_at_the_street_and_told_where_the_loop_starts() -> None:
    start = _at(21, 24.5)  # on a street, 350 m from both its junctions
    loops, notes = _far_start(_wide_grid(8, 7), start, [6.0])
    away = {round(haversine(start, loop.route.track[0])) for loop in loops}
    assert len(away) == 1 and 300 < away.copy().pop() < 400
    assert len(notes) == 1 and f"{away.pop()} m od zvoleného startu" in notes[0]
    with pytest.raises(RoutingError, match="Start je 3[45]. m od nejbližší cesty"):
        _far_start(_wide_grid(8, 7), _at(24.5, 24.5), [6.0])  # the middle of a block


def test_a_start_at_a_junction_has_nothing_to_tell() -> None:
    loops, notes = _far_start(_wide_grid(8, 7), _at(21, 21), [6.0])
    assert loops and notes == []


def test_the_street_the_start_is_on_beats_a_nearer_junction_of_another_network() -> None:
    graph = _wide_grid(8, 7)
    _town(graph, 12, 22, 24, 10_000)  # its corner is 110 m from the start
    enrich_graph_attributes(graph)
    loops, _ = _far_start(graph, _at(21, 24.5), [6.0])
    assert loops and all(max(loop.node_ids) < 10_000 for loop in loops)


@pytest.mark.parametrize("crumb", [(7.5, 8), (0, -7)])  # at home, 150 m and 1.6 km away
def test_scraps_of_path_never_take_the_start_from_the_network_at_the_border(crumb) -> None:
    graph = make_grid(20)
    _town(graph, 2, *crumb, 10_000)
    enrich_graph_attributes(graph)
    line = shapely.LineString([lonlat(9.6, -40), lonlat(9.6, 45)])
    graph = apply_borders(graph, BorderLines([BorderLine(line, frozenset({"SK", "CZ"}))]), "cz")
    loops = _loops(graph, _at(9.55, 7), [3.0])  # the nearest junction of all is abroad
    assert loops and {loop.node_ids[0] for loop in loops} == {nid(9, 7)}


def test_long_loops_get_the_town_when_the_park_holds_only_short_ones() -> None:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    _town(graph, 7, 0, 0, 0)
    _town(graph, 25, 0, 8, 10_000)
    enrich_graph_attributes(graph)
    loops = _loops(graph, _at(3, 6), [2.0, 7.0])
    assert {loop.target_km for loop in loops} == {2.0, 7.0}
    for loop in loops:
        assert (loop.node_ids[0] >= 10_000) == (loop.target_km == 7.0)
    assert len({loop.file_name for loop in loops}) == len(loops)


# ---------------------------------------------------------------- small loops


def test_small_loops_are_counted_in_every_loop_a_wide_tolerance_lets_in() -> None:
    rng = random.Random(3)  # a third of the blocks miss a side: dead ends and detours
    graph = make_grid(14)
    for u, v in [(u, v) for u, v in graph.edges() if u < v]:
        if rng.random() < 0.33:
            graph.remove_edges_from([(u, v), (v, u)])
    enrich_graph_attributes(graph)
    planner = LoopPlanner(graph)
    loops = planner.build_loops(
        _at(7, 7), [3.0, 4.0, 5.0], (LoopProfile.NATURE, LoopProfile.MIXED),
        tolerance=0.5, straightness=0,
    )  # fmt: skip
    assert any(abs(loop.length_km / loop.target_km - 1.0) > 0.15 for loop in loops)
    for loop in loops:
        found = check_route(graph, loop.node_ids)
        assert loop.small_loops == sum(v.count for v in found if v.code == SMALL_LOOP)


# ---------------------------------------------------------------- length and track


def test_a_thinned_track_stays_as_long_as_the_loop() -> None:
    # A winding path of 30 km, 8 m to the left and to the right of its line every 12 m.
    winding = [_at(0.08 * (-1) ** i, 0.12 * i) for i in range(1500)]
    fine = [
        Coordinate(a.lat + (b.lat - a.lat) * k / 5, a.lon + (b.lon - a.lon) * k / 5)
        for a, b in itertools.pairwise(winding)
        for k in range(5)
    ]
    thin = _thin_track(fine, 3500)
    assert len(thin) <= 1501  # the points on straight pieces are all that can go
    assert path_length_m(thin) == pytest.approx(path_length_m(fine), rel=0.005)
    # Fewer points would cut the bends off: the length matters more.
    assert path_length_m(_thin_track(fine, 100)) == pytest.approx(path_length_m(fine), rel=0.005)
    assert _thin_track(fine[:3000], 3500) == fine[:3000]


@pytest.mark.parametrize("km", [[0.0], [3.0, -1.0]])
def test_a_loop_of_no_length_is_refused(km: list[float]) -> None:
    graph = make_grid(6)
    enrich_graph_attributes(graph)
    with pytest.raises(RoutingError, match="větší než nula"):
        _loops(graph, _at(2, 2), km)

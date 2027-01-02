"""Loops over a state border: anywhere inside Schengen, else only at a crossing point for walkers.

The map is a made-up grid of streets 100 m apart; the border runs between two of its rows.
"""

from __future__ import annotations

import json
import os
import random
from pathlib import Path
from typing import Any

import geopandas as gpd
import net_support
import networkx as nx
import pytest
import shapely
from learning_support import lonlat, make_grid, nid

from garmin_routes import borders as borders_module
from garmin_routes import loops as loops_module
from garmin_routes import osm, rules
from garmin_routes.api.schemas import JobCreateRequest, StartPoint
from garmin_routes.api.storage import read_routes_geojson, read_status
from garmin_routes.api.worker import execute_job
from garmin_routes.borders import (
    BORDERS_UNKNOWN,
    BorderControl,
    BorderLine,
    BorderLines,
    BorderSource,
    apply_borders,
    borders_query,
    find_abroad,
    missing_crossing_warnings,
    parse_borders,
    start_node,
)
from garmin_routes.config import LoopProfile
from garmin_routes.exceptions import OverpassError, RoutingError
from garmin_routes.geometry import haversine
from garmin_routes.loops import LoopPlanner, LoopResult
from garmin_routes.models import Coordinate, Waypoint
from garmin_routes.osm import enrich_graph_attributes
from garmin_routes.route_check import BORDER_CROSSING, check_route, hard_violations
from garmin_routes.routing import RoutePlanner

N = 21
BORDER_ROW = 12.5  # home: rows 0-12, abroad: rows 13-20
START_ROW, START_COL = 7, 10


def _coord(i: float, j: float) -> Coordinate:
    lon, lat = lonlat(i, j)
    return Coordinate(lat=lat, lon=lon)


START = _coord(START_ROW, START_COL)


def _line(*countries: str, row: float = BORDER_ROW) -> BorderLine:
    return BorderLine(
        shapely.LineString([lonlat(row, -5), lonlat(row, N + 5)]), frozenset(countries)
    )


def _control(col: float, row: float = BORDER_ROW, **tags: str) -> BorderControl:
    defaults = {"barrier": "border_control", "foot": "yes"}
    return BorderControl(shapely.Point(lonlat(row, col)), {**defaults, **tags})


def _grid() -> nx.MultiDiGraph:
    graph = make_grid(N)
    enrich_graph_attributes(graph)
    return graph


def _loops(graph: nx.MultiDiGraph, *profiles: LoopProfile, **kwargs: Any) -> list[LoopResult]:
    options = {"targets_km": [3.0], "variants": 2, "tolerance": 0.1, **kwargs}
    return LoopPlanner(graph).build_loops(
        start=START, profiles=profiles or tuple(LoopProfile), **options
    )


def _rows(loop: LoopResult) -> list[int]:
    return [node // 100 for node in loop.node_ids]


def _columns_crossed(loop: LoopResult) -> set[int]:
    return {
        a % 100
        for a, b in zip(loop.node_ids, loop.node_ids[1:], strict=False)
        if (a // 100 > BORDER_ROW) != (b // 100 > BORDER_ROW)
    }


# ---------------------------------------------------------------- rules


@pytest.mark.parametrize(
    ("countries", "internal"),
    [
        ({"SK", "HU"}, True),
        ({"CZ", "CH"}, True),
        ({"SK", "UA"}, False),
        ({"FR", "GB"}, False),
        ({"SK"}, False),  # the other side is not known
        (set(), False),
    ],
)
def test_internal_borders_have_schengen_on_both_sides(countries: set, internal: bool) -> None:
    assert rules.is_internal_border(countries) is internal


@pytest.mark.parametrize(
    ("tags", "is_open"),
    [
        ({}, False),  # most such points are for vehicles only
        ({"foot": "designated"}, True),
        ({"foot": "yes", "access": "no"}, True),
        ({"foot": "no"}, False),
        ({"access": "private"}, False),
        ({"barrier": "gate"}, False),
    ],
)
def test_a_crossing_point_lets_walkers_through_only_when_its_tags_say_so(
    tags: dict, is_open: bool
) -> None:
    assert rules.border_control_open({"barrier": "border_control", **tags}) is is_open


# ---------------------------------------------------------------- internal border


def test_far_offers_a_loop_over_an_internal_border() -> None:
    graph = apply_borders(_grid(), BorderLines([_line("SK", "HU")]), "sk")
    loops = _loops(graph, LoopProfile.FAR)
    over = [loop for loop in loops if loop.crosses_border]
    assert over and all(loop.crosses_border == "HU" for loop in over)
    for loop in loops:
        assert (max(_rows(loop)) > BORDER_ROW) == (loop.crosses_border is not None)
        assert loop.node_ids[0] == loop.node_ids[-1] == nid(START_ROW, START_COL)
        assert abs(loop.length_km / 3.0 - 1.0) <= 0.1


def test_the_loop_over_the_border_is_offered_even_when_others_reach_further() -> None:
    # Only one variant, and a long straight road the other way that beats it on reach.
    graph = _grid()
    lon, lat = lonlat(START_ROW - 16, START_COL)
    graph.add_node(9999, x=lon, y=lat)
    for u, v in ((nid(0, START_COL), 9999), (9999, nid(0, START_COL))):
        graph.add_edge(u, v, length=900.0, highway="residential", surface="asphalt")
    enrich_graph_attributes(graph)
    graph = apply_borders(graph, BorderLines([_line("SK", "HU")]), "sk")
    (loop,) = _loops(graph, LoopProfile.FAR, variants=1)
    assert loop.crosses_border == "HU"


def test_a_paved_way_over_the_border_wins_over_a_field_path() -> None:
    graph = _grid()
    for col in range(N):
        if col != 14:
            for u, v in ((nid(12, col), nid(13, col)), (nid(13, col), nid(12, col))):
                for data in graph.get_edge_data(u, v).values():
                    data.update(highway="path", surface="dirt")
    enrich_graph_attributes(graph)
    graph = apply_borders(graph, BorderLines([_line("SK", "HU")]), "sk")
    loops = _loops(graph, LoopProfile.FAR, variants=1)
    assert [_columns_crossed(loop) for loop in loops] == [{14}]


def test_a_small_patch_abroad_still_gives_a_loop_of_the_wanted_length() -> None:
    # Only one row of streets behind the border: turning back there makes 1.2 km, not 3.
    graph = _grid()
    graph.remove_nodes_from([n for n in list(graph) if n // 100 > 13 or n // 100 == 13
                             and n % 100 not in (9, 10, 11)])  # fmt: skip
    graph = apply_borders(graph, BorderLines([_line("SK", "HU")]), "sk")
    loops = _loops(graph, LoopProfile.FAR)
    assert any(loop.crosses_border == "HU" for loop in loops)


def test_an_unknown_home_country_leaves_the_neighbour_unnamed() -> None:
    graph = apply_borders(_grid(), BorderLines([_line("SK", "HU")]))
    assert {x.crosses_border for x in _loops(graph, LoopProfile.FAR)} >= {"?"}


def test_running_along_a_border_street_is_not_abroad() -> None:
    # The border is drawn along row 13: a loop that only touches it stays at home.
    graph = apply_borders(_grid(), BorderLines([_line("SK", "HU", row=13)]), "sk")
    for loop in _loops(graph):
        assert (loop.crosses_border is not None) == (max(_rows(loop)) > 13)


# ---------------------------------------------------------------- which side of the line


def _piece(points: list[tuple[float, float]], *countries: str) -> BorderLine:
    return BorderLine(shapely.LineString([lonlat(*p) for p in points]), frozenset(countries))


def _abroad(graph: nx.MultiDiGraph, borders: BorderLines, start: int) -> dict[int, str]:
    """The nodes well behind a border, seen from the start node, with their country."""
    graph = apply_borders(graph, borders, "sk").copy()
    nodes = list(graph)
    at = graph.nodes[start]
    found = find_abroad(graph, nodes, nodes.index(start), Coordinate(lat=at["y"], lon=at["x"]))
    return {} if found is None else {n: c for n, c in zip(nodes, found.country, strict=True) if c}


def test_a_street_the_border_weaves_over_is_at_home() -> None:
    """The line runs along the last street, now 5 m on one side of it and now on the other."""
    graph = _grid()
    graph.remove_nodes_from([n for n in list(graph) if n // 100 > 12])
    weaving = [(12 + (0.05 if c % 2 else -0.05), c + 0.3) for c in range(-3, N + 3)]
    borders = BorderLines([_piece(weaving, "SK", "HU")])
    assert sum("border" in d for *_, d in apply_borders(graph, borders, "sk").edges(data=True)) > N
    assert _abroad(graph, borders, nid(START_ROW, START_COL)) == {}
    loops = _loops(apply_borders(graph, borders, "sk"), LoopProfile.FAR)
    assert loops and all(loop.crosses_border is None for loop in loops)


def test_a_corner_of_home_reached_only_through_abroad_is_at_home() -> None:
    """Abroad dips down to row 6.5 between two parts of home, which meet only through it."""
    graph = _grid()
    dip = [(30, 5.5), (6.5, 5.5), (6.5, 14.5), (30, 14.5)]
    graph.remove_edges_from([(u, v) for u, v in graph.edges() if {u // 100, v // 100} == {6, 7}])
    found = _abroad(graph, BorderLines([_piece(dip, "SK", "HU")]), nid(9, 1))
    inside = {nid(i, j) for i in range(7, N) for j in range(6, 15)}
    assert found == dict.fromkeys(inside, "HU")


def test_a_way_that_gets_abroad_between_two_ends_at_home_crosses_the_border() -> None:
    graph = _grid()
    graph.remove_nodes_from([n for n in list(graph) if n // 100 > 12])
    u, v = nid(12, 9), nid(12, 11)
    bulge = [(12, 9), (15, 10), (12, 11)]
    for a, b, rows in ((u, v, bulge), (v, u, bulge[::-1])):
        graph.add_edge(
            a, b, length=640.0, highway="residential", surface="asphalt",
            geometry=shapely.LineString([lonlat(*p) for p in rows]),
        )  # fmt: skip
    enrich_graph_attributes(graph)
    graph = apply_borders(graph, BorderLines([_line("SK", "HU")]), "sk")
    assert _abroad(graph, graph.graph["borders"], nid(START_ROW, START_COL)) == {}
    planner = LoopPlanner(graph)
    planner.build_loops(start=START, targets_km=[1.0], profiles=(LoopProfile.FAR,))
    pg = planner._prepare_profile_graph(LoopProfile.FAR)
    a, b = planner._node_to_idx[u], planner._node_to_idx[v]
    assert planner._border_crossed(pg, [a, b], [pg.edge_idx_map[(a, b)]]) == ("HU", True)
    c = planner._node_to_idx[nid(12, 10)]
    assert planner._border_crossed(pg, [a, c], [pg.edge_idx_map[(a, c)]]) == (None, False)


def test_the_country_of_a_place_is_told_from_the_borders_on_the_way_to_it() -> None:
    # SK below row 10; above it HU to the left of column 10 and AT to the right.
    joint = (10, 10)
    borders = BorderLines(
        [
            _piece([(10, -9), joint], "SK", "HU"),
            _piece([joint, (10, 29)], "SK", "AT"),
            _piece([joint, (30, 10)], "HU", "AT"),
        ]
    )

    def at(row: float, col: float, home: str | None = "SK", origin: tuple = (5, 5)) -> str:
        return borders.country_at(lonlat(*origin), lonlat(row, col), home)

    assert [at(9, 3), at(12, 3), at(12, 15), at(9, 18)] == ["", "HU", "AT", ""]
    assert at(15, 15) == "AT"  # the straight line runs right through the joint
    assert at(20, 19, origin=(12, 3), home="HU") == "AT"
    assert at(9, 18, origin=(12, 3), home="HU") == "SK"
    assert at(12, 3, home=None) == at(12, 3, home="PL") == "?"  # only the sides are known
    assert at(9, 3, home=None) == ""
    # A corner of the line that is only touched is not crossed.
    tip = BorderLines([_piece([(30, 2), (8, 8), (30, 14)], "SK", "HU")])
    assert tip.country_at(lonlat(8, 2), lonlat(8, 14), "SK") == ""
    sea = BorderLines([_piece([(10, -9), (10, 29)], "SK")])
    assert sea.country_at(lonlat(5, 5), lonlat(12, 5), "SK") == "?"


# ---------------------------------------------------------------- external border


def test_an_external_border_is_never_crossed_away_from_a_crossing_point() -> None:
    plain = _grid()
    edges = plain.number_of_edges()
    graph = apply_borders(plain, BorderLines([_line("SK", "UA")]), "sk")
    assert plain.number_of_edges() == edges, "the loaded map is shared, it must not change"
    assert "borders" not in plain.graph
    loops = _loops(graph)
    assert {loop.profile for loop in loops} == set(LoopProfile)
    assert all(max(_rows(loop)) < BORDER_ROW and not loop.crosses_border for loop in loops)


def test_an_external_border_is_crossed_only_at_a_crossing_point_for_walkers() -> None:
    borders = BorderLines([_line("SK", "UA")], [_control(11), _control(6, foot="no")])
    graph = apply_borders(_grid(), borders, "sk")
    assert graph.has_edge(nid(12, 11), nid(13, 11))
    assert not any(graph.has_edge(nid(12, c), nid(13, c)) for c in range(N) if c != 11)
    loops = _loops(graph)
    far = [loop for loop in loops if loop.profile == LoopProfile.FAR]
    assert any(loop.crosses_border == "UA" for loop in far)
    assert all(_columns_crossed(loop) <= {11} for loop in loops)


def test_the_line_itself_must_be_crossed_at_the_crossing_point() -> None:
    """A path that only starts beside the crossing point and crosses elsewhere stays closed."""
    borders = BorderLines([_line("SK", "UA")], [_control(11, row=12)])
    beside = shapely.LineString([lonlat(12, 11), lonlat(12, 16), lonlat(13, 16)])
    straight = shapely.LineString([lonlat(12, 11), lonlat(13, 11)])
    assert borders.forbidden([beside, straight]) == [True, False]


def test_the_start_never_moves_over_the_border() -> None:
    """The nearest street is behind the line, both sides are joined by a crossing point."""
    borders = BorderLines([_line("SK", "UA", row=12.6)], [_control(2, row=12.6)])
    planner = LoopPlanner(apply_borders(_grid(), borders, "sk"))
    start = _coord(12.55, 10)
    planner._prepare_for_area(start, None, 0.0, False)
    assert planner._node_ids[planner._nearest_node_idx(start)] == nid(13, 10)
    assert planner._node_ids[planner._start_idx(start)] == nid(12, 10)
    with pytest.raises(RoutingError):
        start_node(planner._graph, start, [nid(13, 10)])


# ---------------------------------------------------------------- garmin-routes (waypoints)


def _near_the_line(*countries: str) -> nx.MultiDiGraph:
    """The start below is 10 m from home's side of the line; the nearest junction is abroad."""
    return apply_borders(_grid(), BorderLines([_line(*countries, row=12.8)]), "sk")


NEAR_THE_LINE = _coord(12.7, 10)


def test_a_route_through_places_never_starts_or_goes_behind_an_external_border() -> None:
    graph = _near_the_line("SK", "UA")
    places = [Waypoint("abroad", _coord(18, 12)), Waypoint("home", _coord(5, 12))]
    route = RoutePlanner(graph).build_route(NEAR_THE_LINE, places)
    assert [w.name for w in route.waypoints[1:]] == ["home"]
    assert route.length_m > 1000
    assert max(p.lat for p in route.track) < _coord(12.8, 0).lat
    with pytest.raises(RoutingError, match="nevede povolená cesta"):
        RoutePlanner(graph).build_route(NEAR_THE_LINE, places[:1])


def test_a_route_through_places_may_cross_an_internal_border() -> None:
    graph = _near_the_line("SK", "CZ")
    route = RoutePlanner(graph).build_route(NEAR_THE_LINE, [Waypoint("x", _coord(18, 12))])
    assert route.track[0].lat < _coord(12.8, 0).lat < max(p.lat for p in route.track)


def test_a_route_that_breaks_a_hard_rule_is_refused() -> None:
    """Crossings left in the map, as if apply_borders had missed them."""
    graph = _grid()
    graph.graph["borders"] = BorderLines([_line("SK", "UA")])
    with pytest.raises(RoutingError, match=BORDER_CROSSING):
        RoutePlanner(graph).build_route(START, [Waypoint("x", _coord(18, 12))])


def test_an_old_border_cache_is_asked_again_but_kept_when_that_fails(tmp_path: Path) -> None:
    source = BorderSource(tmp_path, fetch=lambda _q: _answer("SK", "HU"))
    source.load(START, 3000)
    (path,) = tmp_path.glob("*_borders.json")
    long_ago = path.stat().st_mtime - 40 * 86_400
    os.utime(path, (long_ago, long_ago))

    def down(_query: str) -> dict:
        raise OverpassError("down")

    kept = BorderSource(tmp_path, fetch=down).load(START, 3000)
    assert kept is not None and kept.lines[0].countries == {"SK", "HU"}
    BorderSource._failed.clear()
    asked = BorderSource(tmp_path, fetch=lambda _q: _answer("SK", "UA")).load(START, 3000)
    assert asked is not None and asked.lines[0].countries == {"SK", "UA"}


def test_the_only_path_over_an_internal_border_is_run_there_and_back() -> None:
    graph = _grid()
    for c in range(N):
        if c != 10:
            for a, b in ((nid(12, c), nid(13, c)), (nid(13, c), nid(12, c))):
                if graph.has_edge(a, b):
                    graph.remove_edge(a, b)
    loops = _loops(
        apply_borders(graph, BorderLines([_line("SK", "HU")]), "sk"), LoopProfile.FAR
    )
    assert any(loop.crosses_border == "HU" for loop in loops)


def test_a_bigger_town_across_a_closed_border_never_takes_the_start() -> None:
    borders = BorderLines([_line("SK", "UA", row=7.5)])  # home is the smaller part
    loops = _loops(apply_borders(_grid(), borders, "sk"), targets_km=[1.6], tolerance=0.2)
    assert loops and all(max(_rows(loop)) <= 7 for loop in loops)


def test_the_checker_flags_a_crossing_the_planner_should_not_have_made() -> None:
    graph = _grid()
    down_and_back = [nid(12, 5), nid(13, 5), nid(13, 6), nid(12, 6), nid(12, 5)]
    assert not hard_violations(check_route(graph, down_and_back))
    graph.graph["borders"] = BorderLines([_line("SK", "UA")])
    (found,) = hard_violations(check_route(graph, down_and_back))
    assert (found.code, found.count, found.length_m) == (BORDER_CROSSING, 2, 200.0)
    graph.graph["borders"] = BorderLines([_line("SK", "UA")], [_control(5.5)])
    assert hard_violations(check_route(graph, down_and_back)) == []  # 50 m from both streets
    graph.graph["borders"] = BorderLines([_line("SK", "HU")])
    assert hard_violations(check_route(graph, down_and_back)) == []


def test_without_a_border_the_graph_is_left_alone() -> None:
    graph = _grid()
    assert apply_borders(graph, BorderLines(), "sk") is graph
    assert all(loop.crosses_border is None for loop in _loops(graph))


# ---------------------------------------------------------------- less work, the same routes


def test_taking_crossings_out_leaves_the_shared_map_alone() -> None:
    plain = _grid()
    before = {(u, v, k): dict(d) for u, v, k, d in plain.edges(keys=True, data=True)}
    borders = BorderLines([_line("SK", "UA")], [_control(11)])
    graph = apply_borders(plain, borders, "sk")
    after = {(u, v, k): d for u, v, k, d in plain.edges(keys=True, data=True)}
    assert after == before and "borders" not in plain.graph

    over = {e for e in before if (e[0] // 100 > BORDER_ROW) != (e[1] // 100 > BORDER_ROW)}
    gate = {(nid(12, 11), nid(13, 11), 0), (nid(13, 11), nid(12, 11), 0)}
    expected = {e: d | ({"border": "SK-UA"} if e in gate else {}) for e, d in before.items()
                if e not in over - gate}  # fmt: skip
    assert {(u, v, k): d for u, v, k, d in graph.edges(keys=True, data=True)} == expected
    # Both directions of the adjacency agree, also in a real copy.
    assert {(u, v) for u, v in graph.in_edges()} == {e[:2] for e in expected}
    assert set(graph.copy().edges(keys=True)) == set(expected)


@pytest.mark.parametrize("land_behind", ["wide", "one row", "one street over"])
def test_skipping_hopeless_turning_points_changes_no_route(
    land_behind: str, monkeypatch: pytest.MonkeyPatch
) -> None:
    graph = _grid()
    rng = random.Random(4)  # winding paths and quick streets: the cheapest way is not the shortest
    for u, v, data in graph.edges(data=True):
        if u < v:
            change = {"length": rng.uniform(100, 190), "highway": rng.choice(["path", "primary"])}
            data.update(change)
            graph[v][u][0].update(change)
    if land_behind == "one row":
        graph.remove_nodes_from([n for n in list(graph) if n // 100 > 13])
    if land_behind == "one street over":
        graph.remove_edges_from(
            [(u, v) for u, v in graph.edges() if {u // 100, v // 100} == {12, 13} and u % 100 != 10]
        )
    graph = apply_borders(graph, BorderLines([_line("SK", "HU")]), "sk")
    evaluate, calls = LoopPlanner._evaluate_leg_sequence, [0]

    def counted(*args: Any, **kwargs: Any) -> Any:
        calls[0] += 1
        return evaluate(*args, **kwargs)

    monkeypatch.setattr(LoopPlanner, "_evaluate_leg_sequence", counted)
    quick = _loops(graph, LoopProfile.FAR)
    used, calls[0] = calls[0], 0
    monkeypatch.setattr(loops_module, "_longer", lambda *_: False)
    assert _loops(graph, LoopProfile.FAR) == quick
    assert any(loop.crosses_border for loop in quick) and used < calls[0]


# ---------------------------------------------------------------- what the runner is told


def test_the_reasons_for_no_loop_over_the_border() -> None:
    def said(borders: BorderLines, reach_m: float = 1500.0, **kwargs: Any) -> list[str]:
        graph = apply_borders(_grid(), borders, "sk")
        return missing_crossing_warnings(graph, START, reach_m, **kwargs)

    assert said(BorderLines([_line("SK", "UA")])) == [
        "Hranice s Ukrajinou je vnější hranicí Schengenu, překročit ji lze jen na hraničním "
        "přechodu; žádný pěší není v dosahu této délky."
    ]
    (reachable,) = said(BorderLines([_line("SK", "HU")]))
    assert "s Maďarskem" in reachable and "nevyšel" in reachable
    (no_map,) = said(BorderLines([_line("SK", "HU")]), both_sides=False)
    assert "nepodařilo stáhnout" in no_map
    assert said(BorderLines([_line("SK", "UA")]), reach_m=300.0) == []  # too far to matter
    assert said(BorderLines([_line("HU", "UA")])) == []  # not a border of the home country

    river = _grid()
    river.remove_edges_from(
        [(u, v) for u, v in river.edges() if (u // 100 > BORDER_ROW) != (v // 100 > BORDER_ROW)]
    )
    river = apply_borders(river, BorderLines([_line("SK", "HU")]), "sk")
    (no_way,) = missing_crossing_warnings(river, START, 1500.0)
    assert "žádná schůdná cesta" in no_way and "s Maďarskem" in no_way


# ---------------------------------------------------------------- the source


def _answer(*countries: str, controls: list[dict] | None = None) -> dict[str, Any]:
    """A canned Overpass answer: the border of BORDER_ROW as way 5, shared by the countries."""
    (lon1, lat1), (lon2, lat2) = lonlat(BORDER_ROW, -5), lonlat(BORDER_ROW, N + 5)
    elements: list[dict[str, Any]] = []
    for i, code in enumerate(countries):
        elements.append({"type": "relation", "id": 100 + i, "tags": {"ISO3166-1:alpha2": code}})
        elements.append({"type": "way", "id": 5})
    if countries:
        geometry = [{"lat": lat1, "lon": lon1}, {"lat": lat2, "lon": lon2}]
        elements.append({"type": "way", "id": 5, "geometry": geometry})
    return {"version": 0.6, "elements": elements + (controls or [])}


def test_borders_are_read_from_an_overpass_answer() -> None:
    lon, lat = lonlat(BORDER_ROW, 3)
    tags = {"barrier": "border_control", "foot": "yes"}
    booth = {
        "type": "way",
        "id": 8,
        "tags": tags,
        "geometry": [{"lat": lat, "lon": lon}, {"lat": lat, "lon": lon + 0.0001}],
    }
    data = _answer("SK", "UA", controls=[
        {"type": "node", "id": 7, "lat": lat, "lon": lon, "tags": tags}, booth
    ])  # fmt: skip
    data["elements"].insert(2, {"type": "relation", "id": 99, "tags": {"name": "no code"}})
    data["elements"].insert(3, {"type": "way", "id": 6})
    data["elements"].append({"type": "way", "id": 6, "geometry": booth["geometry"]})
    found = parse_borders(data)
    assert [line.countries for line in found.lines] == [frozenset({"SK", "UA"}), frozenset()]
    assert [c.geom.geom_type for c in found.controls] == ["Point", "LineString"]
    assert not any(line.internal for line in found.lines)
    assert found.crossable(_coord(BORDER_ROW, 3), 500) and not found.crossable(START, 100)

    query = borders_query(START, 5000)
    assert '["admin_level"="2"]' in query and "border_control" in query and "around:5000" in query


def test_the_borders_are_fetched_once_and_so_is_their_absence(tmp_path: Path) -> None:
    for name, answer, count in (("a", _answer("SK", "HU"), 1), ("b", _answer(), 0)):
        asked: list[str] = []

        def fetch(query: str, answer: dict = answer, asked: list = asked) -> dict:
            asked.append(query)
            return answer

        first = BorderSource(tmp_path / name, fetch=fetch).load(START, 2000)
        again = BorderSource(tmp_path / name, fetch=fetch).load(START, 2000)
        assert first is not None and again is not None and len(asked) == 1
        assert len(again.lines) == count
        assert again.to_json() == first.to_json()
        BorderSource(tmp_path / name, fetch=fetch).load(START, 3000)
        assert len(asked) == 2, "another radius is another question"


def test_a_failed_query_is_unknown_not_no_border(tmp_path: Path) -> None:
    asked: list[str] = []

    def fetch(query: str) -> dict:
        asked.append(query)
        raise OverpassError("down")

    source = BorderSource(tmp_path, fetch=fetch)
    assert source.load(START, 2000) is None
    assert source.load(START, 2000) is None and len(asked) == 1  # not asked again right away
    assert list(tmp_path.iterdir()) == []


def test_the_query_goes_through_the_shared_overpass_client(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    timed_out = json.dumps({"elements": [], "remark": "runtime error: Query timed out"})
    good = json.dumps(_answer("SK", "HU"))
    fake = net_support.install(
        monkeypatch, net_support.answer(timed_out), net_support.answer(good)
    )
    client = osm.OverpassClient(
        endpoints=("https://first.invalid/api/interpreter", "https://second.invalid/api")
    )
    assert len(parse_borders(client.query_json("q")).lines) == 1
    assert len(fake.urls) == 2, "an error inside a good answer means the next server"
    found = BorderSource(tmp_path).load(START, 2000)
    assert found is not None and len(found.lines) == 1


def test_borders_can_be_switched_off(monkeypatch: pytest.MonkeyPatch) -> None:
    assert not borders_module.enabled()  # tests/conftest.py
    monkeypatch.setenv("GARMIN_ROUTES_BORDERS", "1")
    assert borders_module.enabled()


# ---------------------------------------------------------------- a whole job


class _Loader:
    """A loader whose country map ends at the border and whose Overpass map does not."""

    def __init__(
        self, tiles: bool = True, overpass_down: bool = False, countries: tuple[str, ...] = ("SK",)
    ) -> None:
        self.countries = countries if tiles else ()
        self.overpass_down = overpass_down
        self.sources: list[str] = []

    def tiles_ready(self, country_code: str | None) -> bool:
        return (country_code or "").upper() in self.countries

    def load(self, center: Coordinate, radius_m: int, source: str = "auto", **options: Any) -> Any:
        self.sources.append(source)
        graph = _grid()
        if source == "overpass" and self.overpass_down:
            raise OverpassError("down")
        whole = options.get("neighbours") and len(self.countries) > 1
        if source != "overpass" and not whole:
            graph.remove_nodes_from([n for n in list(graph) if n // 100 > BORDER_ROW])
        return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")


def _run_job(
    tmp_path: Path,
    loader: _Loader,
    answer: dict | None,
    country: str | None = "sk",
    error: str = "",
    start: Coordinate = START,
) -> Any:
    def fetch(_query: str) -> dict:
        if answer is None:
            raise OverpassError("down")
        return answer

    job_dir = tmp_path / "jobs" / "job1"
    execute_job(
        job_id="job1",
        request=JobCreateRequest(
            start=StartPoint(lat=start.lat, lon=start.lon, label="Start", country_code=country),
            min_km=3.0,
            max_km=3.0,
            steps=1,
            profiles=["far"],
            variants=2,
            tolerance=0.1,
            use_learning=False,
        ),
        job_dir=job_dir,
        data_dir=tmp_path,
        cache_dir=tmp_path / "cache",
        loader_factory=lambda _dir: loader,
        border_factory=lambda cache: BorderSource(cache, fetch=fetch),
    )
    if error:
        assert read_status(job_dir).state == "error" and error in read_status(job_dir).error
        return None, None
    assert read_status(job_dir).state == "done", read_status(job_dir).error
    geojson = read_routes_geojson(job_dir)
    return geojson, {f.properties.crosses_border for f in geojson.features[1:]}


def test_a_job_near_an_internal_border_takes_the_map_of_both_sides(tmp_path: Path) -> None:
    loader = _Loader()
    geojson, countries = _run_job(tmp_path, loader, _answer("SK", "HU"))
    assert loader.sources == ["overpass"]
    assert "HU" in countries and geojson.warnings == []


def test_a_job_near_a_border_downloads_nothing_when_both_countries_are_ready(
    tmp_path: Path,
) -> None:
    loader = _Loader(countries=("SK", "HU"), overpass_down=True)
    geojson, countries = _run_job(tmp_path, loader, _answer("SK", "HU"))
    assert loader.sources == ["auto"]
    assert "HU" in countries and geojson.warnings == []


def test_a_job_at_a_closed_external_border_says_why(tmp_path: Path) -> None:
    loader = _Loader()
    geojson, countries = _run_job(tmp_path, loader, _answer("SK", "UA"))
    assert loader.sources == ["auto"]  # nothing to run to on the other side
    assert countries == {None}
    assert len(geojson.warnings) == 1 and "Hranice s Ukrajinou" in geojson.warnings[0]


def test_the_quick_map_respects_an_external_border_too(tmp_path: Path) -> None:
    loader = _Loader(tiles=False)  # the surroundings come from Overpass, both sides of them
    geojson, countries = _run_job(tmp_path, loader, _answer("SK", "UA"))
    assert loader.sources == ["overpass"] and countries == {None}
    north = max(lat for f in geojson.features[1:] for _, lat in f.geometry.coordinates)
    assert north < lonlat(BORDER_ROW, 0)[1]


def test_a_job_without_the_map_of_the_other_side_says_so(tmp_path: Path) -> None:
    loader = _Loader(overpass_down=True)
    geojson, countries = _run_job(tmp_path, loader, _answer("SK", "HU"))
    assert loader.sources == ["overpass", "auto"] and countries == {None}
    assert len(geojson.warnings) == 1 and "nepodařilo stáhnout" in geojson.warnings[0]


def test_a_job_that_cannot_find_the_border_goes_on_only_in_an_inner_country(
    tmp_path: Path,
) -> None:
    loader = _Loader(tiles=False)
    _run_job(tmp_path / "sk", loader, None, error="hranice")
    assert loader.sources == [], "no map is even loaded: an external border may be near"
    BorderSource._failed.clear()
    geojson, _ = _run_job(tmp_path / "cz", loader, None, country="cz")
    assert geojson.warnings == [BORDERS_UNKNOWN]


@pytest.mark.parametrize("country", ["cz", "CZ ", "de", "xx", "", None])
def test_a_start_clicked_by_an_external_border_is_refused_whatever_country_is_sent(
    tmp_path: Path, country: str | None
) -> None:
    """The web sends the search filter's country, also for a start clicked in the east of SK."""
    loader = _Loader(tiles=False)
    _run_job(
        tmp_path, loader, None, country=country, error="hranice", start=Coordinate(48.5, 22.0)
    )
    assert loader.sources == []


# Where the external land borders come nearest to the inner states (one decimal is enough).
EXTERNAL_BORDERS = {
    "SK-HU-UA": (22.1, 48.4), "PL-UA": (22.5, 49.1), "PL-BY": (23.2, 52.3),
    "PL-RU": (19.6, 54.4), "HU-RS": (18.8, 45.9), "HR-BA": (15.7, 45.0), "HR-BA-N": (17.0, 45.2),
    "HR-ME": (18.4, 42.5), "IT-SM": (12.4, 43.9), "IT-VA": (12.4, 41.9), "FR-MC": (7.4, 43.7),
    "FR-AD": (1.7, 42.6), "ES-AD": (1.4, 42.4), "ES-GI": (-5.3, 36.2), "NO-RU": (28.9, 69.0),
}  # fmt: skip


def test_no_box_of_an_inner_state_comes_near_an_external_border() -> None:
    assert set(rules.INNER_STATE_BOXES) == rules.INNER_STATES
    for code, (west, south, east, north) in rules.INNER_STATE_BOXES.items():
        for name, (lon, lat) in EXTERNAL_BORDERS.items():
            nearest = Coordinate(min(max(lat, south), north), min(max(lon, west), east))
            assert haversine(nearest, Coordinate(lat, lon)) > 100_000, (code, name)


def test_a_job_tells_the_runner_that_the_loop_starts_further_away(tmp_path: Path) -> None:
    geojson, _ = _run_job(tmp_path, _Loader(), _answer(), start=_coord(7, -2))
    assert len(geojson.warnings) == 1 and "začíná až na křižovatce" in geojson.warnings[0]


def test_a_job_far_from_any_border_is_unchanged(tmp_path: Path) -> None:
    loader = _Loader()
    geojson, countries = _run_job(tmp_path, loader, _answer())
    assert loader.sources == ["auto"] and countries == {None} and geojson.warnings == []

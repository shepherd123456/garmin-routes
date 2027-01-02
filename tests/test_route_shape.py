"""Route rules: no small loops, never into closed areas, no jumps between levels, no motorway
crossed on the level; and the independent checker that judges a finished loop.

Everything here runs on invented maps (a 100 m grid near a made-up origin); no real place, no
network.
"""

from __future__ import annotations

import math
from dataclasses import replace
from pathlib import Path
from types import SimpleNamespace

import geopandas as gpd
import net_support
import networkx as nx
import numpy as np
import pyarrow.parquet as pq
import pytest
import scipy.sparse.csgraph
import shapely
from learning_support import lonlat, make_grid, nid

from garmin_routes import osm, route_check, rules
from garmin_routes.config import GREEN_TAGS, LoopProfile
from garmin_routes.exceptions import OverpassError
from garmin_routes.extract import OsmExtractReader, OsmTileStore, _extract_area_polygons
from garmin_routes.graph_build import (
    Area,
    MapFeatures,
    build_graph,
    level_node_id,
    motor_nodes_of_way,
    osm_node_id,
)
from garmin_routes.learning.matcher import match_polyline
from garmin_routes.learning.model import LearnedEdge, LearnedModel
from garmin_routes.loops import LoopPlanner, cut_spurs
from garmin_routes.models import Coordinate
from garmin_routes.route_check import check_route, find_small_loops, hard_violations

# ---------------------------------------------------------------- helpers


def _pt(node_id: int, i: float, j: float) -> tuple[int, float, float]:
    lon, lat = lonlat(i, j)
    return (node_id, lon, lat)


def _coord(i: float, j: float) -> Coordinate:
    lon, lat = lonlat(i, j)
    return Coordinate(lat=lat, lon=lon)


def _osm(
    nodes: dict[int, tuple[float, float]],
    ways: list[tuple[int, list[int], dict]],
    node_tags: dict[int, dict] | None = None,
) -> str:
    """OSM XML of nodes {id: (row, col)} on the 100 m grid and ways (id, node ids, tags)."""
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<osm version="0.6" generator="test">']
    for node_id, (i, j) in nodes.items():
        lon, lat = lonlat(i, j)
        tags = (node_tags or {}).get(node_id, {})
        if tags:
            lines.append(f'  <node id="{node_id}" lat="{lat:.7f}" lon="{lon:.7f}">')
            lines.extend(f'    <tag k="{k}" v="{v}"/>' for k, v in tags.items())
            lines.append("  </node>")
        else:
            lines.append(f'  <node id="{node_id}" lat="{lat:.7f}" lon="{lon:.7f}"/>')
    for way_id, refs, tags in ways:
        lines.append(f'  <way id="{way_id}">')
        lines.extend(f'    <nd ref="{r}"/>' for r in refs)
        lines.extend(f'    <tag k="{k}" v="{v}"/>' for k, v in tags.items())
        lines.append("  </way>")
    lines.append("</osm>")
    return "\n".join(lines)


INNER = range(50_000, 60_000)  # node ids of the paths inside the zoo


def _zoo_map() -> str:
    """A 10x10 street grid; a fenced zoo fills the block between rows and columns 3 and 6.

    The streets around the zoo stay. Inside runs a web of footpaths without any access tag,
    joined to the street through the main gate. A public path (foot=designated) cuts across the
    zoo's corner; a paid path, a private road and a path through a locked gate lie elsewhere.
    """
    nodes: dict[int, tuple[float, float]] = {}
    node_tags: dict[int, dict] = {}
    ways: list[tuple[int, list[int], dict]] = []
    way_ids = iter(range(1001, 100_000))

    def node(i: int, j: int) -> int:
        nodes[nid(i, j) + 1] = (i, j)
        return nid(i, j) + 1

    street = {"highway": "residential"}
    for i in range(10):
        for j in range(9):
            if not (3 < i < 6 and 3 <= j <= 5):
                ways.append((next(way_ids), [node(i, j), node(i, j + 1)], street))
    for j in range(10):
        for i in range(9):
            if not (3 < j < 6 and 3 <= i <= 5):
                ways.append((next(way_ids), [node(i, j), node(i + 1, j)], street))

    inner = {}
    for a in range(4):
        for b in range(4):
            inner[(a, b)] = INNER.start + a * 10 + b
            nodes[inner[(a, b)]] = (3.3 + a * 0.8, 3.3 + b * 0.8)
    for a in range(4):
        for b in range(3):
            footway = {"highway": "footway"}
            ways.append((next(way_ids), [inner[(a, b)], inner[(a, b + 1)]], footway))
            ways.append((next(way_ids), [inner[(b, a)], inner[(b + 1, a)]], footway))
    gate = 60_000
    nodes[gate] = (3.1, 3.2)
    node_tags[gate] = {"barrier": "gate", "entrance": "main"}
    # The way to the gate lies outside and stays (a dead end); beyond the gate it is the zoo.
    ways.append((next(way_ids), [node(3, 4), gate], {"highway": "footway"}))
    ways.append((next(way_ids), [gate, inner[(0, 0)]], {"highway": "footway"}))
    nodes[60_001] = (5.8, 5.8)
    ways.append(
        (next(way_ids), [node(5, 6), 60_001, node(6, 5)], {"highway": "path", "foot": "designated"})
    )
    for k, tags in (
        (0, {"highway": "path", "fee": "yes"}),
        (1, {"highway": "service", "access": "private"}),
    ):
        nodes[70_000 + k] = (1 + k, -1)
        ways.append((next(way_ids), [node(1 + k, 0), 70_000 + k], tags))
    # A short cut between two streets through a locked gate, and one past a lift gate.
    for k, tags in (
        (0, {"barrier": "gate", "locked": "yes"}),
        (1, {"barrier": "lift_gate", "access": "no"}),
    ):
        mid = 71_000 + k
        nodes[mid] = (7.5 + k, 0.5)
        node_tags[mid] = tags
        ways.append((next(way_ids), [node(7 + k, 0), mid, node(8 + k, 1)], {"highway": "track"}))

    for k, ij in enumerate([(3.05, 3.05), (3.05, 5.95), (5.95, 5.95), (5.95, 3.05)]):
        nodes[80_000 + k] = ij
    ways.append(
        (90_000, [80_000, 80_001, 80_002, 80_003, 80_000], {"tourism": "zoo", "name": "Zoo"})
    )
    return _osm(nodes, ways, node_tags)


def _check_zoo_graph(graph: nx.MultiDiGraph) -> None:
    assert not [n for n in graph if n in INNER], "a path inside the zoo survived"
    tags = [d for _, _, d in graph.edges(data=True)]
    assert [d for d in tags if d.get("foot") == "designated"], "the public path stays"
    assert not [d for d in tags if d.get("fee") == "yes" or d.get("access") == "private"]
    assert not graph.has_edge(nid(7, 0) + 1, nid(8, 1) + 1)  # the locked gate
    assert graph.has_edge(nid(8, 0) + 1, nid(9, 1) + 1)  # the lift gate lets runners by
    assert graph.has_edge(nid(3, 3) + 1, nid(3, 4) + 1)  # the street along the fence


# ---------------------------------------------------------------- the rules, row by row


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"highway": "footway"}, rules.OPEN),
        ({"highway": "footway", "access": "private"}, rules.CLOSED),
        ({"highway": "footway", "access": "no", "foot": "yes"}, rules.OPEN),
        ({"highway": "path", "fee": "yes"}, rules.CLOSED),
        ({"highway": "path", "foot": "private", "access": "yes"}, rules.CLOSED),
        ({"highway": "service", "access": "customers"}, rules.RESTRICTED),
        ({"highway": "track", "access": "destination"}, rules.OPEN),
        ({"highway": "path", "foot": "designated", "fee": "yes"}, rules.CLOSED),
        ({"highway": "path", "access": "yes", "fee": "yes"}, rules.CLOSED),
        ({"highway": "service", "access": "emergency"}, rules.CLOSED),
        ({"highway": "service", "access": "emergency", "foot": "yes"}, rules.OPEN),
        ({"highway": "primary", "motorroad": "yes"}, rules.CLOSED),
        ({"highway": "primary", "motorroad": "yes", "foot": "yes"}, rules.OPEN),
        ({"highway": "primary", "motorroad": "no"}, rules.OPEN),
        ({"highway": "busway"}, rules.CLOSED),
        ({"highway": "busway", "foot": "yes"}, rules.OPEN),
        ({"highway": "path", "sac_scale": "difficult_alpine_hiking"}, rules.CLOSED),
        ({"highway": "path", "sac_scale": "demanding_alpine_hiking", "foot": "yes"}, rules.CLOSED),
        ({"highway": "path", "sac_scale": "alpine_hiking"}, rules.OPEN),
    ],
)
def test_way_access(tags: dict, expected: str) -> None:
    assert rules.way_access(tags) == expected


@pytest.mark.parametrize("highway", sorted(rules.UNRUNNABLE_HIGHWAYS))
def test_what_nobody_runs_on_is_closed_also_in_older_tiles(highway: str) -> None:
    for tags in ({"highway": highway}, {"highway": highway, "foot": "yes"}):
        assert not rules.could_be_walkable(tags)  # new tiles leave it out
        assert rules.way_access(tags) == rules.CLOSED  # older ones still hold it


def test_a_road_for_motor_vehicles_is_crossed_but_not_run_along(tmp_path: Path) -> None:
    nodes = {1: (-1, 0), 2: (1, 0), 10: (0, -2), 11: (0, 0), 12: (0, 2)}
    ways = [
        (1, [10, 11, 12], {"highway": "primary", "motorroad": "yes"}),
        (2, [1, 11, 2], {"highway": "footway"}),
    ]
    osm_path = tmp_path / "motorroad.osm"
    osm_path.write_text(_osm(nodes, ways), encoding="utf-8")
    store = OsmTileStore(data_dir=tmp_path / "data")
    tile_dir = store.build(osm_path, tmp_path / "tiles")
    graph, _ = store.load_tiles_from_dir(tile_dir, _coord(0, 0), 1000)
    assert _joined(graph, 1, 2)
    assert 10 not in graph and 12 not in graph

    # Tiles written before the column existed are still valid and load as they did; the rule
    # starts to work with their next rebuild.
    for way_file in tile_dir.glob("ways_*.parquet"):
        table = pq.read_table(way_file)
        pq.write_table(table.drop_columns(["motorroad"]), way_file)
    assert store.is_valid(osm_path, tile_dir) and store.has_cache(tile_dir)
    graph, _ = store.load_tiles_from_dir(tile_dir, _coord(0, 0), 1000)
    assert _joined(graph, 1, 2) and _joined(graph, 10, 12)


@pytest.mark.parametrize(
    ("tags", "expected"),
    [
        ({"tourism": "zoo"}, rules.CLOSED),
        ({"tourism": "zoo", "fee": "no"}, rules.OPEN),  # a free petting zoo in a park
        ({"tourism": "zoo", "fee": "yes", "access": "yes"}, rules.CLOSED),  # open to who pays
        ({"tourism": "theme_park", "fee": "yes", "foot": "yes"}, rules.CLOSED),
        ({"leisure": "garden", "fee": "yes", "foot": "yes"}, rules.CLOSED),
        ({"tourism": "zoo", "access": "yes"}, rules.OPEN),
        ({"leisure": "garden", "fee": "yes"}, rules.CLOSED),
        ({"landuse": "industrial", "access": "private"}, rules.CLOSED),
        ({"landuse": "military"}, rules.CLOSED),
        ({"landuse": "forest", "access": "private"}, rules.OPEN),  # meant for vehicles
        ({"boundary": "protected_area", "access": "no"}, rules.OPEN),
        ({"landuse": "residential", "access": "private"}, rules.OPEN),
        ({"tourism": "camp_site", "fee": "yes"}, rules.OPEN),
        ({"amenity": "school", "access": "private"}, rules.CLOSED),
        ({"amenity": "marketplace", "access": "customers"}, rules.RESTRICTED),
        ({"landuse": "cemetery"}, rules.RESTRICTED),
        ({"leisure": "garden", "garden:type": "botanical"}, rules.RESTRICTED),
        ({"leisure": "park"}, rules.OPEN),
    ],
)
def test_area_access(tags: dict, expected: str) -> None:
    assert rules.area_access(tags) == expected
    assert rules.area_candidate(tags) == (expected != rules.OPEN)


def test_car_parks_and_buildings_are_never_rule_areas() -> None:
    assert not rules.area_candidate({"amenity": "parking", "fee": "yes"})
    assert not rules.area_candidate({"building": "yes", "amenity": "school", "access": "private"})


@pytest.mark.parametrize(
    ("tags", "blocks"),
    [
        ({"barrier": "gate", "locked": "yes"}, True),
        ({"barrier": "gate", "foot": "no"}, True),
        ({"barrier": "turnstile", "fee": "yes"}, True),
        ({"barrier": "gate", "access": "private"}, True),
        ({"barrier": "gate", "access": "private", "foot": "yes"}, False),
        ({"barrier": "gate"}, False),
        ({"barrier": "lift_gate", "access": "no"}, False),  # keeps cars out, not runners
        ({"barrier": "bollard", "access": "no"}, False),
    ],
)
def test_barriers(tags: dict, blocks: bool) -> None:
    assert rules.barrier_blocks(tags) is blocks


@pytest.mark.parametrize(
    ("tags", "level", "structure"),
    [
        ({}, 0, False),
        ({"bridge": "yes"}, 1, True),
        ({"bridge": "yes", "layer": "2"}, 2, True),
        ({"tunnel": "yes"}, -1, True),
        ({"layer": "-1"}, -1, False),
        ({"bridge": "boardwalk"}, 0, False),
        ({"tunnel": "building_passage"}, 0, False),
        ({"bridge": "yes", "layer": "inf"}, 1, True),
        ({"bridge": "yes", "layer": "nonsense"}, 1, True),
        ({"bridge": "yes", "layer": "0"}, 1, True),  # a bridge is never on the ground
        ({"tunnel": "yes", "layer": "0"}, -1, True),
        ({"bridge": "boardwalk", "layer": "0"}, 0, False),
    ],
)
def test_levels(tags: dict, level: int, structure: bool) -> None:
    assert rules.way_level(tags) == level
    assert rules.is_structure(tags) is structure


# ---------------------------------------------------------------- closed areas


def test_closed_areas_are_left_out_of_the_tiles_and_the_extract(tmp_path: Path) -> None:
    osm_path = tmp_path / "zoo.osm"
    osm_path.write_text(_zoo_map(), encoding="utf-8")
    center = _coord(4.5, 4.5)

    graph, _ = OsmExtractReader().load(osm_path, center, radius_m=2000)
    _check_zoo_graph(graph)

    store = OsmTileStore(data_dir=tmp_path / "data")
    tile_dir = store.build(osm_path, tmp_path / "tiles")
    tiled, _ = store.load_tiles_from_dir(tile_dir, center, 2000)
    _check_zoo_graph(tiled)


def test_a_changed_rule_needs_no_rebuild_of_the_tiles(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    osm_path = tmp_path / "zoo.osm"
    osm_path.write_text(_zoo_map(), encoding="utf-8")
    store = OsmTileStore(data_dir=tmp_path / "data")
    tile_dir = store.build(osm_path, tmp_path / "tiles")
    center = _coord(4.5, 4.5)
    assert not [n for n in store.load_tiles_from_dir(tile_dir, center, 2000)[0] if n in INNER]

    # Say zoos were open to runners: the same tiles give a graph with the paths inside.
    monkeypatch.setattr(rules, "CLOSED_TOURISM", frozenset())
    assert [n for n in store.load_tiles_from_dir(tile_dir, center, 2000)[0] if n in INNER]


def test_loops_never_enter_a_zoo_but_run_around_it(tmp_path: Path) -> None:
    osm_path = tmp_path / "zoo.osm"
    osm_path.write_text(_zoo_map(), encoding="utf-8")
    start = _coord(0, 4)
    graph, _ = OsmExtractReader().load(osm_path, start, radius_m=2000)
    # The zoo counts as green, so without the rule nature loops would head straight in.
    lon0, lat0 = lonlat(2.9, 2.9)
    lon1, lat1 = lonlat(6.1, 6.1)
    green = gpd.GeoDataFrame(
        {"geometry": [shapely.box(lon0, lat0, lon1, lat1)]}, geometry="geometry", crs="EPSG:4326"
    )
    osm.enrich_graph_attributes(graph, green)
    results = LoopPlanner(graph).build_loops(
        start, [2.0], [LoopProfile.NATURE, LoopProfile.MIXED], variants=2
    )
    assert results
    fence_corners = {nid(3, 3) + 1, nid(3, 6) + 1, nid(6, 3) + 1, nid(6, 6) + 1}
    along_fence = False
    for res in results:
        assert not [n for n in res.node_ids if n in INNER]
        assert hard_violations(check_route(graph, res.node_ids)) == []
        along_fence = along_fence or bool(fence_corners & set(res.node_ids))
    assert along_fence, "a loop still runs along the zoo's fence"


def _past_an_area(
    path: list[tuple[float, float]], *outlines: list[tuple[float, float]], **tags: str
) -> tuple[bool, bool]:
    """(the graph keeps the path, the checker lets it pass) with zoos of these outlines.

    Without the zoos the graph always has the path; the checker judges that one.
    """
    way = ([_pt(k, *ij) for k, ij in enumerate(path, 1)], {"highway": "footway", **tags})
    zoos = [Area(shapely.Polygon([lonlat(*c) for c in o]), {"tourism": "zoo"}) for o in outlines]
    kept = build_graph([way], features=MapFeatures(areas=zoos)).has_edge(1, len(path))
    free = build_graph([way])
    free.graph["closed_areas"] = [z.geom for z in zoos]
    # A cached map may come without the lines of its straight edges.
    if len(path) == 2:
        for _, _, d in free.edges(data=True):
            del d["geometry"]
    codes = {v.code for v in check_route(free, [1, len(path)])}
    return kept, route_check.CLOSED_AREA not in codes


def _block(j0: float, j1: float, i0: float = -1.0, i1: float = 1.0) -> list[tuple[float, float]]:
    return [(i0, j0), (i0, j1), (i1, j1), (i1, j0)]


LONG = [(0.0, 0.0), (0.0, 20.0)]  # 2 km without a junction


def test_a_long_way_through_a_closed_area_is_closed() -> None:
    assert _past_an_area(LONG, _block(4, 8)) == (False, False)  # 400 m, a fifth of it
    # About 100 m decide, the same from west to east and from south to north.
    north = [(0.0, 0.0), (20.0, 0.0)]
    for metres, stays in ((1.02, True), (1.18, False)):  # less the 5 m at either fence
        assert _past_an_area(LONG, _block(4, 4 + metres)) == (stays, stays)
        assert _past_an_area(north, _block(-1, 1, 4, 4 + metres)) == (stays, stays)
    # Explicitly public, or a street of a village inside: stays (the owner's decision).
    assert _past_an_area(LONG, _block(4, 8), foot="yes") == (True, True)
    assert _past_an_area(LONG, _block(-1, 21), highway="residential") == (True, True)


@pytest.mark.parametrize("parallel", [False, True])
def test_a_split_street_is_judged_whole(parallel: bool) -> None:
    # 150 m of the path lie in the zoo, 75 m on either side of the node where it is split.
    path = [(-1, 0), (0, 0.6), (0, 2.0), (0, 2.3), (0, 2.6), (0, 4.0), (-1, 4.6)]
    ids = [1, 10, 11, 12, 13, 14, 2]
    ways = [([_pt(n, *ij) for n, ij in zip(ids, path, strict=True)],
             {"highway": "path", "way_id": "5"})]
    if parallel:
        ways.append(([_pt(1, -1, 0), _pt(2, -1, 4.6)], {"highway": "path", "way_id": "6"}))
    zoo = Area(shapely.Polygon([lonlat(*c) for c in _block(1.5, 3.1)]), {"tourism": "zoo"})
    graph = build_graph(ways, features=MapFeatures(areas=[zoo]))
    assert not [d for _, _, d in graph.edges(data=True) if d["way_id"] == 5]

    free = build_graph(ways)
    free.graph["closed_areas"] = [zoo.geom]
    route = [1, 12, 2, 1] if parallel else [1, 2, 1]
    assert route_check.CLOSED_AREA in {v.code for v in check_route(free, route)}


def test_parts_of_a_split_street_inherit_that_it_is_open(tmp_path: Path) -> None:
    # One half lies mostly in the zoo, the street as a whole does not: it stays, and the
    # checker agrees, also when the loop turns back at the split.
    path = ([_pt(1, 0, 0), _pt(10, 1, 0.1), _pt(11, 1, 0.7), _pt(12, 1, 1.4), _pt(2, 0, 1.4)],
            {"highway": "path", "way_id": "5"})
    road = ([_pt(1, 0, 0), _pt(2, 0, 1.4)], {"highway": "path", "way_id": "6"})
    zoo = Area(
        shapely.Polygon([lonlat(*c) for c in _block(1.0, 2.0, 0.35, 1.2)]), {"tourism": "zoo"}
    )
    graph = build_graph([path, road], features=MapFeatures(areas=[zoo]))
    middle = next(n for n, d in graph.nodes(data=True) if d.get("split"))
    osm.save_graph(graph, tmp_path / "map.graphml")
    for g in (graph, osm.load_graph(tmp_path / "map.graphml")):
        for route in ([1, middle, 2, 1], [middle, 2, 1, middle], [1, 2, middle, 2, 1]):
            assert hard_violations(check_route(g, route)) == []


@pytest.mark.parametrize("junction", [0, 10, 20])
def test_a_ring_through_a_closed_area_is_cut_wherever_it_begins(junction: int) -> None:
    ring, access = _ring_map(())
    nodes = ring[0]
    # The way begins at `junction`; the zoo covers about 150 m of it around node 110 (north).
    turned = ([*nodes[junction:-1], *nodes[: junction + 1]], ring[1])
    zoo = Area(
        shapely.Polygon([lonlat(*c) for c in _block(-0.75, 0.75, 2.0, 4.0)]), {"tourism": "zoo"}
    )
    graph = build_graph([turned, access], features=MapFeatures(areas=[zoo]))
    assert nx.is_forest(nx.Graph(graph.to_undirected()))  # nobody gets round it any more
    # With a side path the zoo's stretch lies in the northern half only: the southern stays.
    side = ([nodes[20], _pt(920, 0, -4)], {"highway": "path", "way_id": "3"})
    graph = build_graph([turned, access, side], features=MapFeatures(areas=[zoo]))
    kept = sum(d["length"] for _, _, d in graph.edges(data=True) if d["way_id"] == 1) / 2
    assert 0.99 * math.pi * 300 < kept < 1.51 * math.pi * 300

    free = build_graph([turned, access])
    free.graph["closed_areas"] = [zoo.geom]
    start = nodes[0][0]
    route = nx.find_cycle(free.subgraph([n for n in free if n != 1]).to_undirected(), start)
    walk = [route[0][0], *(step[1] for step in route)]
    assert route_check.CLOSED_AREA in {v.code for v in check_route(free, walk)}


def test_a_stretch_inside_goes_on_over_a_junction() -> None:
    # Two edges of one way with 80 m each in the zoo, meeting at a junction inside it.
    way = ([_pt(1, 0, 0), _pt(2, 0, 4), _pt(3, 0, 8.5)], {"highway": "path", "way_id": "5"})
    side = ([_pt(2, 0, 4), _pt(4, 3, 4)], {"highway": "path", "foot": "yes", "way_id": "6"})
    zoo = Area(shapely.Polygon([lonlat(*c) for c in _block(3.2, 4.9)]), {"tourism": "zoo"})
    graph = build_graph([way, side], features=MapFeatures(areas=[zoo]))
    assert graph.has_edge(1, 2) and not graph.has_edge(2, 3)  # the longer one inside goes
    assert hard_violations(check_route(graph, [1, 2, 4, 2, 1])) == []

    free = build_graph([way, side])
    free.graph["closed_areas"] = [zoo.geom]
    (broken,) = hard_violations(check_route(free, [1, 2, 3, 2, 1]))
    assert broken.code == route_check.CLOSED_AREA and broken.count == 4
    assert hard_violations(check_route(free, [1, 2, 4, 2, 1])) == []  # turns off inside


def test_a_saved_map_of_older_rules_is_built_again(tmp_path: Path) -> None:
    fresh = build_graph([([_pt(1, 0, 0), _pt(2, 0, 1)], {"highway": "path", "way_id": "1"})])

    class Client:
        calls = 0

        def fetch_map(self, *_: object, **__: object) -> tuple[nx.MultiDiGraph, None]:
            self.calls += 1
            return fresh, None

    client = Client()
    path = tmp_path / "map.graphml"
    loader = osm.OsmGraphLoader(client=client)  # type: ignore[arg-type]
    old = fresh.copy()
    old.graph["rules_version"] = rules.RULES_VERSION - 1
    unnumbered = fresh.copy()
    del unnumbered.graph["rules_version"]
    for calls, stale in enumerate((old, unnumbered, "<graphml", ""), start=1):
        if isinstance(stale, str):
            path.write_text(stale, encoding="utf-8")
        else:
            osm.save_graph(stale, path)
        for _ in range(2):  # built again once, then served from the file
            graph = loader.load(_coord(0, 0), 1000, path)
            assert graph.graph["rules_version"] == rules.RULES_VERSION
        assert client.calls == calls


def test_a_way_along_the_fence_or_across_corners_stays() -> None:
    # 1 km along a fence drawn up to 4 m on the wrong side of the path.
    fence = [(-0.04, 4.0), (-0.04, 14.0), (3.0, 14.0), (3.0, 4.0)]
    assert _past_an_area(LONG, fence) == (True, True)
    # Three corners of 80 m each: no stretch is long, though together they are.
    assert _past_an_area(LONG, *(_block(j, j + 0.8) for j in (2, 7, 12))) == (True, True)


def test_areas_that_touch_or_overlap_count_as_one() -> None:
    assert _past_an_area(LONG, _block(4, 4.8), _block(4.8, 5.6)) == (False, False)
    # 40 % of a short path, mapped twice (a pitch within a sports ground), is not 80 %.
    short = [(0.0, 0.0), (0.0, 2.0)]
    assert _past_an_area(short, _block(0.5, 1.3), _block(0.5, 1.3)) == (True, True)


def test_a_broken_outline_keeps_its_area() -> None:
    # Two pieces joined by a line there and back: made valid, they are a collection.
    ring = [(0, 0), (0, 2), (2, 2), (2, 0), (0, 0), (0, -2), (0, 0)]
    made = shapely.make_valid(shapely.Polygon(ring))
    assert made.geom_type == "GeometryCollection"
    outline = [SimpleNamespace(lon=float(x), lat=float(y)) for x, y in ring]
    area = SimpleNamespace(outer_rings=lambda: [outline], inner_rings=lambda _: [])
    polygons = _extract_area_polygons(area)
    assert [p.geom_type for p in polygons] == ["Polygon"]
    assert polygons[0].area == pytest.approx(4.0)


def test_restricted_areas_stay_but_cost_more() -> None:
    lon0, lat0 = lonlat(-0.5, 0.5)
    lon1, lat1 = lonlat(0.5, 2.5)
    cemetery = Area(shapely.box(lon0, lat0, lon1, lat1), {"landuse": "cemetery"})
    ways = [
        ([_pt(1, 0, 0), _pt(2, 0, 1)], {"highway": "footway", "way_id": "1"}),
        ([_pt(2, 0, 1), _pt(3, 0, 2)], {"highway": "footway", "way_id": "2"}),
        ([_pt(3, 0, 2), _pt(4, 0, 3)], {"highway": "footway", "way_id": "3"}),
        ([_pt(4, 0, 3), _pt(5, 0, 4)], {"highway": "footway", "way_id": "4"}),
    ]
    graph = build_graph(ways, features=MapFeatures(areas=[cemetery]))
    assert graph[2][3][0].get("restricted") is True
    assert "restricted" not in graph[4][5][0]

    osm.enrich_graph_attributes(graph, None)
    planner = LoopPlanner(graph)
    planner._prepare_for_area(_coord(0, 0), None)
    pg = planner._prepare_profile_graph(LoopProfile.FAR)
    idx = planner._node_to_idx
    inside = pg.base_csr[idx[2], idx[3]]
    outside = pg.base_csr[idx[4], idx[5]]
    assert inside == pytest.approx(rules.RESTRICTED_COST_FACTOR * outside, rel=0.02)


# ---------------------------------------------------------------- levels

BRIDGE_TAGS = {"highway": "footway", "bridge": "yes", "layer": "1"}
ONE_PIECE = [([_pt(1, 0, -2), _pt(2, 0, 0), _pt(3, 0, 2)], BRIDGE_TAGS)]
TWO_PIECES = [
    ([_pt(1, 0, -2), _pt(2, 0, 0)], BRIDGE_TAGS),
    ([_pt(2, 0, 0), _pt(3, 0, 2)], {**BRIDGE_TAGS, "surface": "wood"}),
]


def _crossing(bridge: list[tuple[list, dict]], steps: bool = False) -> nx.MultiDiGraph:
    """A bridge A(1) - M(2) - B(3) over a street C(4) - M - D(5) that shares the node M.

    Ramps join the bridge's ends to the street's ends the long way round (A-C, B-D); with
    steps, a staircase S(8) - M joins the street's side to the bridge on purpose.
    """
    ways = [
        *bridge,
        ([_pt(4, -2, 0), _pt(2, 0, 0), _pt(5, 2, 0)], {"highway": "residential"}),
        ([_pt(1, 0, -2), _pt(6, -2, -2), _pt(4, -2, 0)], {"highway": "footway"}),
        ([_pt(3, 0, 2), _pt(7, 2, 2), _pt(5, 2, 0)], {"highway": "footway"}),
    ]
    if steps:
        ways.append(([_pt(8, -0.5, 0.5), _pt(2, 0, 0)], {"highway": "steps"}))
        ways.append(([_pt(4, -2, 0), _pt(8, -0.5, 0.5)], {"highway": "footway"}))
    return build_graph(ways)


def test_a_street_under_a_bridge_never_joins_it_in_the_middle() -> None:
    for bridge in (ONE_PIECE, TWO_PIECES):  # drawn as one way, or split in two at the node
        graph = _crossing(bridge)
        # The street passes underneath in one piece; from it the bridge is reached only round
        # by a ramp to one of its ends, never straight up at the shared node.
        assert graph.has_edge(4, 5)
        assert nx.shortest_path(graph, 4, 3, weight="length")[:2] in ([4, 1], [4, 5])
        assert nx.shortest_path_length(graph, 4, 3, weight="length") > 500.0
        assert graph.has_edge(1, 4) and graph.has_edge(3, 5)  # the ends still join the ground


def _bridge_in_pieces(second: dict, bend_deg: float = 0.0) -> nx.MultiDiGraph:
    """A bridge A(1) - M(2) - B(3) in two pieces over a street C(4) - M - D(5), ramp A - C."""
    bend = math.radians(bend_deg)
    return build_graph(
        [
            ([_pt(1, 0, -2), _pt(2, 0, 0)], BRIDGE_TAGS),
            ([_pt(2, 0, 0), _pt(3, 2 * math.sin(bend), 2 * math.cos(bend))], second),
            ([_pt(4, -2, 0), _pt(2, 0, 0), _pt(5, 2, 0)], {"highway": "residential"}),
            ([_pt(1, 0, -2), _pt(6, -2, -2), _pt(4, -2, 0)], {"highway": "footway"}),
        ]
    )


@pytest.mark.parametrize(
    ("second", "bend_deg"),
    [
        ({**BRIDGE_TAGS, "foot": "no"}, 0.0),
        ({**BRIDGE_TAGS, "access": "private"}, 0.0),
        ({**BRIDGE_TAGS, "layer": "2"}, 0.0),
        (BRIDGE_TAGS, 70.0),
        ({**BRIDGE_TAGS, "layer": "2"}, -60.0),
    ],
)
def test_a_bridge_in_unlike_pieces_is_not_joined_in_the_middle(
    second: dict, bend_deg: float
) -> None:
    graph = _bridge_in_pieces(second, bend_deg)
    assert graph.has_edge(4, 5)  # the street runs on underneath
    assert not graph.has_edge(4, 2) and not graph.has_edge(5, 2)
    assert graph.has_edge(1, 2) and graph.has_edge(1, 4)  # the real end still joins the ground
    if rules.way_access(second) == rules.OPEN:
        assert graph.has_edge(2, 3)  # the pieces stay one bridge


@pytest.mark.parametrize("bend_deg", [70.0, 89.0])
@pytest.mark.parametrize(
    "under", [{"highway": "motorway"}, {"highway": "path", "tunnel": "yes", "foot": "no"}]
)
def test_a_bridge_in_pieces_bends_over_a_closed_way_too(under: dict, bend_deg: float) -> None:
    bend = math.radians(bend_deg)
    graph = build_graph(
        [
            ([_pt(1, 0, -2), _pt(2, 0, 0)], BRIDGE_TAGS),
            ([_pt(2, 0, 0), _pt(3, 2 * math.sin(bend), 2 * math.cos(bend))], BRIDGE_TAGS),
            ([_pt(5, -2, 1), _pt(2, 0, 0), _pt(6, 2, -1)], under),
            ([_pt(4, -1.5, -1.5), _pt(2, 0, 0)], {"highway": "footway"}),
        ]
    )
    assert graph.graph["mid_structures"] == {2: [1]}
    assert graph.has_edge(1, 2) and graph.has_edge(2, 3) and not graph.has_edge(4, 2)


def test_a_bridge_closed_to_walkers_changes_nothing_on_the_ground() -> None:
    # Nobody runs on the bridge, so the crossing underneath keeps its node and its joints.
    closed = {**BRIDGE_TAGS, "foot": "no"}
    graph = build_graph(
        [
            ([_pt(1, 0, -2), _pt(2, 0, 0), _pt(3, 0, 2)], closed),
            ([_pt(4, -2, 0), _pt(2, 0, 0)], {"highway": "path"}),
            ([_pt(2, 0, 0), _pt(5, 2, 0)], {"highway": "path", "layer": "-1"}),
        ]
    )
    assert graph.has_edge(4, 2) and graph.has_edge(2, 5)


@pytest.mark.parametrize("bend_deg", [0.0, 50.0, 90.0, 130.0, 160.0])
@pytest.mark.parametrize(
    "closed",
    [
        {"highway": "path", "tunnel": "yes", "foot": "no"},
        {"highway": "service", "tunnel": "yes", "access": "private"},
        {"highway": "motorway", "bridge": "yes", "layer": "1"},
    ],
    ids=["tunnel foot=no", "private tunnel", "lower motorway bridge"],
)
def test_a_closed_structure_below_does_not_join_a_footbridge_to_the_ground(
    closed: dict, bend_deg: float
) -> None:
    # One node for all: the footbridge 1 - 2 - 3, a closed structure 5 - 2 - 6 on a lower level
    # and a footway 4 - 2 that ends there on the ground.
    bend = math.radians(bend_deg)
    graph = build_graph(
        [
            (
                [_pt(1, 0, -2), _pt(2, 0, 0), _pt(3, 2 * math.sin(bend), 2 * math.cos(bend))],
                {**BRIDGE_TAGS, "layer": "2"},
            ),
            ([_pt(5, -2, 0.3), _pt(2, 0, 0), _pt(6, 2, -0.3)], closed),
            ([_pt(4, -1.5, -1.5), _pt(2, 0, 0)], {"highway": "footway"}),
        ]
    )
    assert graph.has_edge(1, 3) and not graph.has_edge(4, 2)
    assert graph.graph["mid_structures"] == {2: [2]}
    # Should a graph ever join them, the checker sees it however sharp the bend is.
    for a, b, tags in ((1, 2, BRIDGE_TAGS), (2, 4, {"highway": "footway"})):
        lon, lat = lonlat(0, 0)
        graph.add_node(2, x=lon, y=lat)
        graph.add_edge(a, b, length=200.0, **{**tags, "layer": "2" if a == 1 else "0"})
    codes = {v.code for v in hard_violations(check_route(graph, [1, 2, 4]))}
    assert codes == {route_check.LEVEL_JUMP}


@pytest.mark.parametrize("towards", [(1, 2), (1.2, 1)])
def test_bridges_on_one_side_of_a_street_still_end_there(towards: tuple[float, float]) -> None:
    # Two bridges leave a street on the bank, side by side or wide apart: both end there.
    graph = build_graph(
        [
            ([_pt(2, 0, 0), _pt(1, *towards)], BRIDGE_TAGS),
            ([_pt(2, 0, 0), _pt(3, -towards[0], towards[1])], BRIDGE_TAGS),
            ([_pt(4, -2, 0), _pt(2, 0, 0), _pt(5, 2, 0)], {"highway": "residential"}),
        ]
    )
    assert set(graph.successors(2)) == {1, 3, 4, 5}


def test_a_bridge_that_runs_into_a_tunnel_still_joins_the_ground_between() -> None:
    graph = build_graph(
        [
            ([_pt(1, 0, -2), _pt(2, 0, 0)], BRIDGE_TAGS),
            ([_pt(2, 0, 0), _pt(3, 0, 2)], {"highway": "footway", "tunnel": "yes"}),
            ([_pt(4, -2, 0), _pt(2, 0, 0)], {"highway": "footway"}),
        ]
    )
    assert set(graph.successors(2)) == {1, 3, 4}


def test_the_checker_knows_the_middle_of_a_bridge_from_the_map(tmp_path: Path) -> None:
    # The piece that goes on is closed to walkers, so the graph holds only one: should a graph
    # ever join the ground there, the checker must still see the jump.
    graph = _bridge_in_pieces({**BRIDGE_TAGS, "foot": "no"})
    graph.add_edge(4, 2, length=200.0, highway="residential")
    graph.add_edge(2, 4, length=200.0, highway="residential")
    osm.save_graph(graph, tmp_path / "map.graphml")
    for g in (graph, osm.load_graph(tmp_path / "map.graphml")):
        codes = {v.code for v in hard_violations(check_route(g, [4, 2, 1, 4]))}
        assert codes == {route_check.LEVEL_JUMP}


def test_the_checker_sees_a_motorway_also_at_a_level_copy_of_its_node() -> None:
    # Node 2: a footbridge, and below it a street on the level of a motorway that runs there.
    graph = _crossing(ONE_PIECE)
    copy = level_node_id(2, 0)
    lon, lat = lonlat(0, 0)
    graph.add_node(copy, x=lon, y=lat)
    for a, b in ((4, copy), (copy, 5)):
        graph.add_edge(a, b, length=200.0, highway="residential")
    graph.graph["motor_blocked"] = {2: [0]}
    assert route_check.MOTOR_CROSSING in {v.code for v in check_route(graph, [4, copy, 5])}
    assert route_check.MOTOR_CROSSING not in {v.code for v in check_route(graph, [1, 3])}


def test_steps_join_a_bridge_wherever_they_meet_it() -> None:
    graph = _crossing(ONE_PIECE, steps=True)
    assert 8 in set(graph.successors(2))
    assert 8 in nx.shortest_path(graph, 4, 2, weight="length")


def test_bridges_that_fork_at_their_end_still_join_the_ground() -> None:
    # Two footbridges leave one abutment (node 2) at a sharp angle: that node is their end,
    # not their middle, and the path on the ground joins both.
    ways = [
        ([_pt(2, 0, 0), _pt(1, 1, 2)], BRIDGE_TAGS),
        ([_pt(2, 0, 0), _pt(3, -1, 2)], BRIDGE_TAGS),
        ([_pt(4, 0, -2), _pt(2, 0, 0)], {"highway": "footway"}),
    ]
    assert set(build_graph(ways).successors(2)) == {1, 3, 4}


def test_a_boardwalk_keeps_its_side_paths() -> None:
    ways = [
        ([_pt(1, 0, 0), _pt(2, 0, 1), _pt(3, 0, 2)], {"highway": "footway", "bridge": "boardwalk"}),
        ([_pt(2, 0, 1), _pt(4, 1, 1)], {"highway": "path"}),
    ]
    assert build_graph(ways).has_edge(2, 4)



def test_the_overpass_fallback_keeps_the_same_rules(monkeypatch: pytest.MonkeyPatch) -> None:
    """Without downloaded map data the loops come from Overpass, under the very same rules."""
    fake = net_support.install(monkeypatch, net_support.answer(_zoo_map()))
    client = osm.OverpassClient(endpoints=("https://overpass.invalid/api/interpreter",))
    graph, _ = client.fetch_map(_coord(4.5, 4.5), 2000)
    _check_zoo_graph(graph)
    assert fake.urls == ["https://overpass.invalid/api/interpreter"]
    assert 'way["highway"]' in fake.calls[0].data["data"]


def test_overpass_goes_on_with_the_next_address_after_a_failure(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    fake = net_support.install(
        monkeypatch, net_support.failure("timeout"), net_support.answer(_zoo_map())
    )
    client = osm.OverpassClient(
        endpoints=("https://first.invalid/api/interpreter", "https://second.invalid/api")
    )
    graph, _ = client.fetch_map(_coord(4.5, 4.5), 2000)
    _check_zoo_graph(graph)
    assert fake.urls == [
        "https://first.invalid/api/interpreter",
        "https://second.invalid/api/interpreter",
    ]


def test_overpass_fails_with_every_address_named_when_all_fail(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    net_support.install(
        monkeypatch, net_support.failure("timeout"), net_support.answer("busy", status=500)
    )
    client = osm.OverpassClient(
        endpoints=("https://first.invalid/api/interpreter", "https://second.invalid/api")
    )
    with pytest.raises(OverpassError) as caught:
        client.fetch_map(_coord(4.5, 4.5), 2000)
    assert "first.invalid" in str(caught.value) and "second.invalid" in str(caught.value)
    assert "HTTP 500" in str(caught.value)


def test_the_overpass_query_asks_for_everything_the_rules_close() -> None:
    query = osm.overpass_map_query(_coord(0, 0), 1000, 90)
    for value in (
        *rules.CLOSED_TOURISM,
        *rules.CLOSED_LEISURE,
        *rules.CLOSED_LANDUSE,
        *rules.ACCESS_CLOSED,
        *rules.ACCESS_RESTRICTED,
        "cemetery",
        "grave_yard",
        "garden",
    ):
        assert value in query, value
    for values in GREEN_TAGS.values():
        for value in values:
            assert value in query, value
    assert '["fee"="yes"]' in query
    assert "(._;>;);" in query  # the nodes of every way, barrier tags included


def test_an_overpass_error_inside_a_good_answer_is_an_error(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    timed_out = (
        '<?xml version="1.0"?><osm version="0.6"><remark> runtime error: Query timed out '
        "</remark></osm>"
    )
    net_support.install(monkeypatch, net_support.answer(timed_out))
    client = osm.OverpassClient(endpoints=("https://overpass.invalid/api/interpreter",))
    with pytest.raises(OverpassError, match="timed out"):
        client.fetch_map(_coord(4.5, 4.5), 2000)


def test_a_cached_graph_keeps_what_the_checker_needs(tmp_path: Path) -> None:
    osm_path = tmp_path / "zoo.osm"
    osm_path.write_text(_zoo_map(), encoding="utf-8")
    graph, _ = OsmExtractReader().load(osm_path, _coord(4.5, 4.5), radius_m=2000)
    graph.graph["motor_blocked"] = {11: [0], 12: [0, 1]}
    osm.save_graph(graph, tmp_path / "map.graphml")
    assert isinstance(graph.graph["closed_areas"], list)  # the graph in memory is untouched

    loaded = osm.load_graph(tmp_path / "map.graphml")
    assert len(loaded.graph["closed_areas"]) == len(graph.graph["closed_areas"]) > 0
    assert loaded.graph["closed_areas"][0].equals_exact(graph.graph["closed_areas"][0], 1e-9)
    assert loaded.graph["motor_blocked"] == {11: [0], 12: [0, 1]}
    assert loaded.graph["rules_version"] == rules.RULES_VERSION


# ---------------------------------------------------------------- motorways


def _motor_crossing(
    road: dict, foot: dict, crossing_at: tuple[float, float] | None = None
) -> nx.MultiDiGraph:
    """A road P(10) - N(11) - Q(12) and a footway X(1) - N - Y(2) sharing the node N."""
    road_way = ([_pt(10, 0, -2), _pt(11, 0, 0), _pt(12, 0, 2)], road)
    ways = [([_pt(1, -1, 0), _pt(11, 0, 0), _pt(2, 1, 0)], foot)]
    features = MapFeatures(motor_nodes=motor_nodes_of_way(*road_way))
    if crossing_at is not None:
        features.crossings.append(_pt(99, *crossing_at))
    return build_graph(ways, features=features)


def _joined(graph: nx.MultiDiGraph, a: int, b: int) -> bool:
    return graph.has_node(a) and graph.has_node(b) and nx.has_path(graph, a, b)


def test_a_motorway_is_never_crossed_on_the_level() -> None:
    footway = {"highway": "footway"}
    assert not _joined(_motor_crossing({"highway": "motorway"}, footway), 1, 2)
    # Not even where somebody mapped a crossing.
    assert not _joined(_motor_crossing({"highway": "motorway"}, footway, (0, 0)), 1, 2)


def test_a_trunk_road_is_crossed_anywhere_but_never_run_along() -> None:
    footway = {"highway": "footway"}
    assert _joined(_motor_crossing({"highway": "trunk"}, footway), 1, 2)
    assert _joined(_motor_crossing({"highway": "trunk_link"}, footway), 1, 2)
    assert not rules.could_be_walkable({"highway": "trunk"})


def test_a_motorway_slip_road_is_crossed_at_a_marked_crossing_only() -> None:
    footway = {"highway": "footway"}
    slip = {"highway": "motorway_link"}
    assert _joined(_motor_crossing(slip, footway, (0, 0.2)), 1, 2)
    assert not _joined(_motor_crossing(slip, footway, (0, 3)), 1, 2)  # too far
    # Tiles from before rules version 2 say only "link".
    road = ([_pt(10, 0, -2), _pt(11, 0, 0), _pt(12, 0, 2)], slip)
    old = [replace(m, kind="link") for m in motor_nodes_of_way(*road)]
    ways = [([_pt(1, -1, 0), _pt(11, 0, 0), _pt(2, 1, 0)], footway)]
    assert not _joined(build_graph(ways, features=MapFeatures(motor_nodes=old)), 1, 2)


def test_a_footbridge_over_a_motorway_stays() -> None:
    assert _joined(_motor_crossing({"highway": "motorway"}, BRIDGE_TAGS), 1, 2)
    # The motorway on a viaduct, the footway underneath.
    viaduct = {"highway": "motorway", "bridge": "yes", "layer": "1"}
    assert _joined(_motor_crossing(viaduct, {"highway": "footway"}), 1, 2)


def test_the_mouth_of_a_slip_road_is_only_made_expensive() -> None:
    slip = ([_pt(10, 0, -2), _pt(11, 0, 0)], {"highway": "motorway_link"})
    ways = [([_pt(1, -1, 0), _pt(11, 0, 0), _pt(2, 1, 0)], {"highway": "tertiary"})]
    graph = build_graph(ways, features=MapFeatures(motor_nodes=motor_nodes_of_way(*slip)))
    assert _joined(graph, 1, 2)
    assert graph[1][2][0].get("restricted") is True


def test_the_mouth_of_a_slip_road_leaves_the_rest_of_the_street_alone() -> None:
    street = ([_pt(j, 0, j) for j in range(1, 8)], {"highway": "tertiary"})
    sides = [([_pt(j, 0, j), _pt(20 + j, 1, j)], {"highway": "footway"}) for j in range(1, 8)]
    # One slip road ends at the junction 3, another between the junctions 5 and 6.
    street[0].insert(5, _pt(55, 0, 5.5))
    slips = [
        ([_pt(10, -2, 3), _pt(3, 0, 3)], {"highway": "motorway_link"}),
        ([_pt(11, -2, 5.5), _pt(55, 0, 5.5)], {"highway": "motorway_link"}),
    ]
    motor = [m for slip in slips for m in motor_nodes_of_way(*slip)]
    graph = build_graph([street, *sides], features=MapFeatures(motor_nodes=motor))
    marked = {
        tuple(sorted((u, v))) for u, v, d in graph.edges(data=True)
        if d.get("restricted") and d["highway"] == "tertiary"
    }
    assert marked == {(2, 3), (3, 4), (5, 6)}


def test_motorways_cut_footways_in_a_map_read_from_a_file(tmp_path: Path) -> None:
    nodes = {1: (-1, 0), 2: (1, 0), 10: (0, -2), 11: (0, 0), 12: (0, 2), 3: (-1, 1), 4: (1, 1)}
    ways = [
        (1, [10, 11, 12], {"highway": "motorway"}),
        (2, [1, 11, 2], {"highway": "footway"}),
        (3, [1, 3], {"highway": "footway"}),
        (4, [2, 4], {"highway": "footway"}),
    ]
    osm_path = tmp_path / "motorway.osm"
    osm_path.write_text(_osm(nodes, ways), encoding="utf-8")
    center = _coord(0, 0)
    graph, _ = OsmExtractReader().load(osm_path, center, radius_m=1000)
    assert not _joined(graph, 3, 4)

    store = OsmTileStore(data_dir=tmp_path / "data")
    tiled, _ = store.load_tiles_from_dir(store.build(osm_path, tmp_path / "tiles"), center, 1000)
    assert not _joined(tiled, 3, 4)


# ---------------------------------------------------------------- rings and parallel streets


def _ring_map(side_paths: tuple[int, ...], n: int = 40) -> list[tuple[list, dict]]:
    """A path in a circle of 300 m radius (nodes 100..), 200 m from the start (node 1)."""

    def at(k: int, r: float = 3.0) -> tuple[float, float]:
        return r * math.sin(math.tau * k / n), r * math.cos(math.tau * k / n)

    ring = [_pt(100 + k % n, *at(k % n)) for k in range(n + 1)]
    ways = [
        (ring, {"highway": "path", "way_id": "1"}),
        ([_pt(1, 0, 5), ring[0]], {"highway": "path", "way_id": "2"}),
    ]
    for k in side_paths:
        ways.append(([ring[k], _pt(900 + k, *at(k, 3.5))], {"highway": "path", "way_id": str(k)}))
    return ways


def _simple(graph: nx.MultiDiGraph) -> bool:
    return nx.number_of_selfloops(graph) == 0 and not [e for e in graph.edges(keys=True) if e[2]]


@pytest.mark.parametrize("side_paths", [(), (20,), (13, 27)])
def test_a_ring_gives_a_loop_however_few_junctions_it_has(side_paths: tuple[int, ...]) -> None:
    graph = build_graph(_ring_map(side_paths))
    assert _simple(graph)
    assert all(n == 1 or 100 <= n < 140 or n >= 900 for n in graph)  # OSM nodes, no new ids
    ring_m = sum(d["length"] for _, _, d in graph.edges(data=True) if d["way_id"] == 1) / 2
    assert ring_m == pytest.approx(math.tau * 300, rel=0.01)

    osm.enrich_graph_attributes(graph, None)
    results = LoopPlanner(graph).build_loops(
        _coord(0, 5), [2.3], [LoopProfile.NATURE], tolerance=0.1, variants=1
    )
    assert len(results) == 1
    assert results[0].overlap_pct < 20.0  # once round, not there and back
    assert hard_violations(check_route(graph, results[0].node_ids)) == []


def test_of_two_streets_between_two_junctions_the_shorter_keeps_its_identity() -> None:
    street = ([_pt(1, 0, 0), _pt(2, 0, 2)], {"highway": "primary", "way_id": "5"})
    path = (
        [_pt(1, 0, 0), _pt(11, 0.5, 0.2), _pt(12, 0.5, 1), _pt(13, 0.5, 1.8), _pt(2, 0, 2)],
        {"highway": "path", "way_id": "6"},
    )
    for ways in ([street, path], [path, street]):
        graph = build_graph(ways)
        assert _simple(graph)
        assert graph[1][2][0]["way_id"] == 5
        assert {graph[1][12][0]["way_id"], graph[12][2][0]["way_id"]} == {6}

    # So the checker judges the very street the planner took: here the path, not the road.
    xy, _ = route_check.route_shape(graph, [1, 12, 2])
    drawn = float(np.hypot(*np.diff(xy, axis=0).T).sum())
    assert drawn == pytest.approx(graph[1][12][0]["length"] + graph[12][2][0]["length"], rel=0.01)


def test_a_street_drawn_twice_gets_a_midpoint_with_a_stable_id(tmp_path: Path) -> None:
    road = ([_pt(1, 0, 0), _pt(2, 0, 2)], {"highway": "residential", "way_id": "7"})
    track = ([_pt(2, 0, 2), _pt(1, 0, 0)], {"highway": "footway", "way_id": str(2**33)})
    graph = build_graph([road, track])
    assert _simple(graph)
    assert graph[1][2][0]["way_id"] == 7
    (middle,) = set(graph) - {1, 2}
    assert set(build_graph([track, road])) == set(graph)  # whatever comes first in the tiles
    assert -(2**53) < middle < level_node_id(2**43 - 1, 15)  # apart from every level copy
    assert osm_node_id(middle) == middle and osm_node_id(level_node_id(123, -2)) == 123
    assert graph[1][middle][0]["length"] == pytest.approx(100.0, rel=0.01)

    osm.save_graph(graph, tmp_path / "map.graphml")
    loaded = osm.load_graph(tmp_path / "map.graphml")
    assert set(loaded) == set(graph) and loaded.has_edge(1, middle)


def test_what_was_learned_about_a_ring_or_a_pair_still_applies() -> None:
    graph = build_graph(_ring_map(()))
    osm.enrich_graph_attributes(graph, None)
    # The whole ring used to be one edge from its junction to itself, known by its way.
    entry = LearnedEdge(multiplier=2.0, items=1)
    learned = LearnedModel(edges={(100, 100): entry}, ways={1: entry}, items=1)
    planner = LoopPlanner(graph)
    planner._prepare_for_area(_coord(0, 5), None)
    plain = planner._prepare_profile_graph(LoopProfile.FAR).base_csr.sum()
    planner._learned = learned
    taught = planner._prepare_profile_graph(LoopProfile.FAR).base_csr.sum()
    assert taught > 1.5 * plain


# ---------------------------------------------------------------- the checker


def _line(*pts: tuple[float, float]) -> shapely.LineString:
    return shapely.LineString([lonlat(i, j) for i, j in pts])


def _flawed_graph() -> nx.MultiDiGraph:
    """1 =private= 2 =bridge= 3 =bridge= 4 - 6, a path 3 - 5 under the bridge; 4-6 lies in a
    closed area and node 4 is where a motorway runs through."""
    graph = nx.MultiDiGraph(crs="epsg:4326")
    where = {1: (0, 0), 2: (0, 1), 3: (0, 2), 4: (0, 3), 5: (1, 2), 6: (0, 4)}
    for node_id, (i, j) in where.items():
        lon, lat = lonlat(i, j)
        graph.add_node(node_id, x=lon, y=lat)

    def edge(u: int, v: int, **tags: str) -> None:
        graph.add_edge(u, v, length=100.0, geometry=_line(where[u], where[v]), **tags)
        graph.add_edge(v, u, length=100.0, geometry=_line(where[v], where[u]), **tags)

    edge(1, 2, highway="footway", access="private")
    edge(2, 3, highway="footway", bridge="yes", layer="1")
    edge(3, 4, highway="footway", bridge="yes", layer="1")
    edge(3, 5, highway="footway")
    edge(4, 6, highway="footway")
    lon0, lat0 = lonlat(-0.5, 3.1)
    lon1, lat1 = lonlat(0.5, 4.5)
    graph.graph["closed_areas"] = [shapely.box(lon0, lat0, lon1, lat1)]
    graph.graph["motor_blocked"] = {4: [0]}
    return graph


def test_the_checker_names_every_broken_hard_rule() -> None:
    graph = _flawed_graph()
    assert check_route(graph, [2, 3, 4]) == []  # along the bridge: nothing wrong

    broken = {v.code: v for v in check_route(graph, [1, 2, 3, 5])}
    assert set(broken) == {route_check.CLOSED_WAY, route_check.LEVEL_JUMP}
    assert broken[route_check.CLOSED_WAY].length_m == 100.0

    codes = {v.code for v in check_route(graph, [3, 4, 6, 1])}
    assert codes == {route_check.MOTOR_CROSSING, route_check.CLOSED_AREA, route_check.NOT_AN_EDGE}
    assert codes <= route_check.HARD_RULES


def test_the_checker_agrees_with_the_graph_about_forking_bridges() -> None:
    # Two bridges fork from one abutment: stepping from the ground onto either is no jump.
    ways = [
        ([_pt(2, 0, 0), _pt(1, 1, 2)], BRIDGE_TAGS),
        ([_pt(2, 0, 0), _pt(3, -1, 2)], BRIDGE_TAGS),
        ([_pt(4, 0, -2), _pt(2, 0, 0)], {"highway": "footway"}),
    ]
    assert check_route(build_graph(ways), [4, 2, 1]) == []


def test_the_planner_never_hands_out_a_loop_that_breaks_a_hard_rule(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    graph = make_grid(8)
    osm.enrich_graph_attributes(graph, None)
    start = _coord(0, 0)
    assert LoopPlanner(graph).build_loops(start, [2.0], [LoopProfile.MIXED], variants=1)
    monkeypatch.setattr(LoopPlanner, "_passes_hard_rules", lambda self, cand: False)
    assert LoopPlanner(graph).build_loops(start, [2.0], [LoopProfile.MIXED], variants=1) == []


# ---------------------------------------------------------------- small loops: shape

RING = [(0, 0), (2000, 0), (2000, 2000), (0, 2000), (0, 0)]  # an 8 km square, in metres


def _xy(*pts: tuple[float, float]) -> np.ndarray:
    return np.array(pts, dtype=np.float64)


def _with(extra: list[tuple[float, float]]) -> np.ndarray:
    """The ring with an excursion from its eastern side at (2000, 500)."""
    return _xy(*RING[:2], *extra, *RING[2:])


def test_a_plain_loop_has_no_small_loops() -> None:
    assert find_small_loops(_xy(*RING)) == []


def test_a_lap_around_a_block_is_a_small_loop() -> None:
    lap = [(2000, 500), (2100, 500), (2100, 600), (2000, 600), (2000, 500)]
    found = find_small_loops(_with(lap))
    assert len(found) == 1
    assert 300 <= found[0].length_m <= 600 and not found[0].thin


def test_a_short_lap_is_seen_when_it_ends_where_it_began() -> None:
    lap = [(2000, 500), (2025, 500), (2025, 525), (2000, 525), (2000, 500)]  # 100 m
    for far in (False, True):
        (found,) = find_small_loops(_with(lap), allow_out_and_back=far)
        assert found.length_m == pytest.approx(100.0) and not found.thin
    spur = [(2000, 500), (2040, 500), (2000, 500)]
    assert [s.thin for s in find_small_loops(_with(spur))] == [True]
    assert find_small_loops(_with(spur), allow_out_and_back=True) == []
    # A longer lap with the same point twice is still one small loop.
    longer = [(2000, 500), (2045, 500), (2045, 545), (2000, 545), (2000, 500)]
    assert len(find_small_loops(_with(longer))) == 1


def test_an_ordinary_crossing_is_no_short_lap() -> None:
    # Round three corners of a crossing with a path along every side, never twice at one point.
    corners = [(2000, 500), (2020, 500), (2020, 520), (2000, 520.5)]
    assert find_small_loops(_with(corners)) == []
    # Round the corner of a triangle of 30 m, to its first point again: too short to matter.
    island = [(2000, 500), (2010, 500), (2010, 510), (2000, 500)]
    assert find_small_loops(_with(island)) == []
    # Down a ramp and under the bridge, at the same place on another level.
    lap = [(2000, 500), (2025, 500), (2025, 525), (2000, 525), (2000, 500)]
    levels = np.zeros(len(_with(lap)), dtype=np.int64)
    levels[2:4] = 1  # over the bridge: on it before the shared place and after
    assert find_small_loops(_with(lap), levels=levels) == []


@pytest.mark.parametrize("raised", [2, 6], ids=["comes up first", "comes back over them"])
def test_a_short_lap_back_over_steps_is_seen(raised: int) -> None:
    # The same junction, reached once along the street and once over raised steps.
    lap = [(2000, 500), (2025, 500), (2025, 525), (2000, 525), (2000, 500)]
    levels = np.zeros(len(_with(lap)), dtype=np.int64)
    levels[raised] = 1
    (found,) = find_small_loops(_with(lap), levels=levels)
    assert found.length_m == pytest.approx(100.0)


def test_a_spur_there_and_back_is_a_small_loop_except_on_far_loops() -> None:
    spur = [(2000, 500), (2400, 500), (2000, 500)]
    found = find_small_loops(_with(spur))
    assert len(found) == 1 and found[0].thin
    assert find_small_loops(_with(spur), allow_out_and_back=True) == []


def test_coming_back_along_the_other_pavement_is_a_small_loop() -> None:
    # Out along a street and back 15 m beside it: no node is shared, the shape tells.
    both_sides = [(2000, 500), (2700, 500), (2700, 515), (2015, 515), (2015, 500), (2000, 500)]
    found = find_small_loops(_with(both_sides))
    assert len(found) == 1 and found[0].thin and found[0].length_m > 1000


def test_a_bigger_loop_around_something_is_kept() -> None:
    # A 1.6 km lap around a pond: more than 1 km and round, so it stays.
    pond = [(2000, 500), (2400, 500), (2400, 900), (2000, 900), (2000, 500)]
    assert find_small_loops(_with(pond)) == []


def test_leaving_and_returning_along_the_same_street_is_fine() -> None:
    # The first and last 300 m of the loop run together: that is the way home, not a lobe.
    home = [(0, -300), (0, 0), (2000, 0), (2000, 2000), (0, 2000), (0, 0), (0, -300)]
    assert find_small_loops(_xy(*home)) == []


def test_passing_under_a_bridge_crossed_before_is_no_small_loop() -> None:
    # Over a bridge, down the bank and back under it: the track crosses itself in plan after
    # 600 m, but on two levels.
    xy = _xy(
        (0, 0), (2000, 0), (2000, 400), (2000, 600), (2000, 700), (2100, 700), (2100, 500),
        (1900, 500), (1900, 2000), (0, 2000), (0, 0),
    )  # fmt: skip
    assert len(find_small_loops(xy)) == 1
    levels = np.zeros(len(xy), dtype=np.int64)
    levels[3] = 1  # the stretch that ends at (2000, 600) is the bridge
    assert find_small_loops(xy, levels=levels) == []


# ---------------------------------------------------------------- small loops: planner


def _walk(nodes: list[int], kept: list[int]) -> list[int]:
    return [nodes[kept[0]], *(nodes[k + 1] for k in kept)]


def test_cut_spurs_drops_spurs_and_keeps_everything_else() -> None:
    ring = [*range(40), 0]  # a 4 km square of 100 m edges

    def hundreds(nodes: list[int]) -> list[float]:
        return [100.0] * (len(nodes) - 1)

    nodes = ring[:11] + [200, 201, 202, 201, 200, 10] + ring[11:]
    assert _walk(nodes, cut_spurs(nodes, hundreds(nodes))) == ring

    # A spur with a fork at its end (a little tree) goes as a whole.
    nodes = ring[:11] + [200, 201, 200, 202, 200, 10] + ring[11:]
    assert _walk(nodes, cut_spurs(nodes, hundreds(nodes))) == ring

    # A lap is not a spur: it is left for the shape check to judge.
    nodes = ring[:11] + [100, 101, 102, 10] + ring[11:]
    assert len(cut_spurs(nodes, hundreds(nodes))) == len(nodes) - 1

    # Out and back over 3 km is how the walk gets its length: it stays whole, to its very tip;
    # the short spur that branches off it half way goes.
    there_and_back = [*range(31), *range(29, -1, -1)]
    assert _walk(there_and_back, cut_spurs(there_and_back, hundreds(there_and_back))) == (
        there_and_back
    )
    walk = [*range(16), 300, 15, *range(16, 31), *range(29, -1, -1)]
    assert _walk(walk, cut_spurs(walk, hundreds(walk))) == there_and_back


def _grid_with_dead_end(size: int = 12) -> tuple[nx.MultiDiGraph, Coordinate, int]:
    """A size x size grid of 100 m blocks with a 300 m dead end sticking out of its side."""
    graph = make_grid(size)
    tip = 99_999
    lon, lat = lonlat(5, size + 2)
    graph.add_node(tip, x=lon, y=lat)
    for u, v in ((nid(5, size - 1), tip), (tip, nid(5, size - 1))):
        graph.add_edge(u, v, length=300.0, highway="residential", surface="asphalt", way_id=7)
    osm.enrich_graph_attributes(graph, None)
    return graph, _coord(0, 0), tip


def test_via_points_are_never_put_into_a_dead_end() -> None:
    graph, start, tip = _grid_with_dead_end()
    planner = LoopPlanner(graph)
    planner._prepare_for_area(start, None)
    assert planner._node_to_idx[tip] not in set(planner._through_idx.tolist())
    assert planner._node_ids[planner._via_idx(_coord(5, 14))] == nid(5, 11)


def test_a_via_point_in_a_dead_end_leaves_no_spur_in_the_loop() -> None:
    graph, start, tip = _grid_with_dead_end()
    planner = LoopPlanner(graph)
    planner._prepare_for_area(start, None)
    pg = planner._prepare_profile_graph(LoopProfile.NATURE)
    start_idx = planner._nearest_node_idx(start)
    _, preds = scipy.sparse.csgraph.dijkstra(
        pg.base_csr, directed=True, indices=start_idx, return_predecessors=True
    )
    via = [planner._node_to_idx[tip], planner._node_to_idx[nid(11, 6)]]
    cand = planner._evaluate_leg_sequence(pg, via, start_idx, preds, LoopProfile.NATURE, 4.0)
    assert cand is not None
    assert tip not in cand.node_ids
    edge_m = sum(
        min(d["length"] for d in graph.get_edge_data(u, v).values())
        for u, v in zip(cand.node_ids, cand.node_ids[1:], strict=False)
    )
    assert math.isclose(cand.length_km * 1000.0, edge_m, abs_tol=1.0)  # metrics match the cut


def test_generated_loops_have_no_small_loops() -> None:
    graph, start, _ = _grid_with_dead_end(size=18)  # room enough for a 5 km loop
    for straightness in (0, 1):
        results = LoopPlanner(graph).build_loops(
            start, [3.0, 5.0], variants=2, straightness=straightness
        )
        assert results
        for res in results:
            far = res.profile == LoopProfile.FAR
            broken = check_route(graph, res.node_ids, res.route.track, allow_out_and_back=far)
            assert broken == [], (res.file_name, straightness, broken)
            assert res.small_loops == 0


def test_loops_with_small_loops_lose_to_loops_without() -> None:
    graph, start, _ = _grid_with_dead_end()
    planner = LoopPlanner(graph)
    planner._prepare_for_area(start, None)
    pg = planner._prepare_profile_graph(LoopProfile.MIXED)
    start_idx = planner._nearest_node_idx(start)
    _, preds = scipy.sparse.csgraph.dijkstra(
        pg.base_csr, directed=True, indices=start_idx, return_predecessors=True
    )
    via = [planner._node_to_idx[nid(6, 6)]]
    clean = planner._evaluate_leg_sequence(pg, via, start_idx, preds, LoopProfile.MIXED, 2.4)
    assert clean is not None and clean.small_loops == 0
    flawed = replace(clean, small_loops=2)
    assert LoopPlanner._fewest_small_loops([flawed, clean]) == [clean]
    assert LoopPlanner._fewest_small_loops([flawed]) == [flawed]  # better than no loop at all
    worse = replace(clean, small_loops=3)
    assert LoopPlanner._fewest_small_loops([worse, flawed, clean], want=2) == [clean, flawed]


# ---------------------------------------------------------------- run matching


def test_the_run_matcher_handles_nodes_with_negative_ids() -> None:
    # Nodes on another level than the bridge they share a node with get negative ids.
    graph = make_grid(6)
    graph = nx.relabel_nodes(graph, {nid(0, j): -(nid(0, j) + 1) * 32 for j in range(6)})
    lons, lats = zip(*(lonlat(0, j / 4) for j in range(21)), strict=True)
    _, path = match_polyline(graph, np.array(lats), np.array(lons))
    assert len([e for e in path if e[0] < 0 and e[1] < 0]) >= 4


# ---------------------------------------------------------------- ponds and marked trails


def _circle(center: tuple[float, float], radius_m: float, start_deg: float = 0.0) -> list:
    """Points (lon, lat) on a circle around the grid position center, from start_deg round."""
    lon0, lat0 = lonlat(*center)
    kx = 111_320.0 * math.cos(math.radians(lat0))
    return [
        (
            lon0 + radius_m * math.cos(math.radians(start_deg + a)) / kx,
            lat0 + radius_m * math.sin(math.radians(start_deg + a)) / 110_540.0,
        )
        for a in range(0, 361, 10)
    ]


def _loop_with_lobe(lobe: list) -> list[Coordinate]:
    """A 2 km square loop that runs a lobe (lon, lat points) at its first corner."""
    corners = [(0, 0), (0, 5), (5, 5), (5, 0), (0, 0)]
    track = [_coord(*corners[0])]
    track += [Coordinate(lat=lat, lon=lon) for lon, lat in lobe]
    for a, b in zip(corners, corners[1:], strict=False):
        track += [_coord(a[0] + (b[0] - a[0]) * t / 10, a[1] + (b[1] - a[1]) * t / 10)
                  for t in range(1, 11)]
    return track


def test_a_small_loop_around_a_pond_is_fine_one_in_a_park_is_not() -> None:
    # The lobe: a circle of 80 m radius touching the corner (its centre 80 m south-west).
    center = (-0.8 / math.sqrt(2), -0.8 / math.sqrt(2))
    lobe = _circle(center, 80.0, start_deg=45.0)
    xy = route_check.track_xy(_loop_with_lobe(lobe))
    assert len(find_small_loops(xy)) == 1

    lon, lat = lonlat(*center)
    pond = shapely.Point(lon, lat).buffer(0.0006)  # about 65 m across in latitude
    assert len(find_small_loops(xy, water=route_check.WaterIndex([pond]))) == 0
    # A puddle in the middle of a park is no pond to run around.
    puddle = shapely.Point(lon, lat).buffer(0.0001)
    assert len(find_small_loops(xy, water=route_check.WaterIndex([puddle]))) == 1


def test_ponds_are_read_from_the_map_and_rivers_are_not() -> None:
    assert rules.is_water_area({"natural": "water", "water": "pond"})
    assert rules.is_water_area({"natural": "water"})
    assert rules.is_water_area({"landuse": "reservoir"})
    assert not rules.is_water_area({"natural": "water", "water": "river"})
    pond = Area(shapely.Point(lonlat(5, 5)).buffer(0.0005), {"natural": "water"})
    ways = [([_pt(1, 0, 0), _pt(2, 0, 1)], {"highway": "path"})]
    graph = build_graph(ways, features=MapFeatures(areas=[pond]))
    assert len(graph.graph["water_areas"]) == 1
    assert route_check.water_index(graph) is not None


def _trail_map() -> str:
    """Two parallel paths between the same corners; a hiking relation holds the first."""
    nodes = {1: (0, 0), 2: (0, 5), 3: (1, 0), 4: (1, 5)}
    ways = [
        (1, [1, 2], {"highway": "path"}),
        (2, [3, 4], {"highway": "path"}),
        (3, [1, 3], {"highway": "path"}),
        (4, [2, 4], {"highway": "path"}),
    ]
    relation = (
        '  <relation id="1">\n    <member type="way" ref="1" role=""/>\n'
        '    <tag k="type" v="route"/>\n    <tag k="route" v="hiking"/>\n'
        '    <tag k="osmc:symbol" v="red:white:red_bar"/>\n  </relation>\n</osm>'
    )
    return _osm(nodes, ways).replace("</osm>", relation)


def test_marked_trails_reach_the_graph_and_cost_less(tmp_path: Path) -> None:
    osm_path = tmp_path / "trail.osm"
    osm_path.write_text(_trail_map(), encoding="utf-8")
    center = _coord(0.5, 2.5)
    graph, _ = OsmExtractReader().load(osm_path, center, radius_m=1000)
    store = OsmTileStore(data_dir=tmp_path / "data")
    tiled, _ = store.load_tiles_from_dir(store.build(osm_path, tmp_path / "tiles"), center, 1000)
    for g in (graph, tiled):
        assert g[1][2][0].get("marked_trail") == "yes"
        assert g[3][4][0].get("marked_trail") is None

    osm.enrich_graph_attributes(graph, None)
    planner = LoopPlanner(graph)
    planner._prepare_for_area(center, None)
    index = planner._node_to_idx

    def per_m(pg, u: int, v: int) -> float:
        k = pg.edge_idx_map[(index[u], index[v])]
        return float(pg.edge_cost_arc[k] / pg.edge_length[k])

    nature = planner._prepare_profile_graph(LoopProfile.NATURE)
    assert per_m(nature, 1, 2) < per_m(nature, 3, 4)
    far = planner._prepare_profile_graph(LoopProfile.FAR)
    assert per_m(far, 1, 2) == pytest.approx(per_m(far, 3, 4))

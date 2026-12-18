"""Route shape rules: no small loops, never into closed areas, no jumps between levels.

Everything here runs on invented maps (a grid near a made-up origin); no real place, no network.
"""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import networkx as nx
import scipy.sparse.csgraph
import shapely
from learning_support import lonlat, make_grid, nid

from garmin_routes.config import LoopProfile
from garmin_routes.extract import OsmExtractReader, OsmTileStore, _build_graph_from_ways
from garmin_routes.loops import LoopPlanner, cut_small_loops
from garmin_routes.models import Coordinate
from garmin_routes.osm import enrich_graph_attributes

# ---------------------------------------------------------------- invented OSM maps


def _osm(nodes: dict[int, tuple[float, float]], ways: list[tuple[int, list[int], dict]],
         node_tags: dict[int, dict] | None = None) -> str:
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


def _zoo_map() -> tuple[str, shapely.Polygon]:
    """A 10x10 street grid; a fenced zoo fills the block between rows and columns 3 and 6.

    The streets around the zoo stay. Inside runs a web of footpaths joined to the street through
    the main gate. A public path (foot=designated) cuts across the zoo's corner; a paid path and
    a private road lie elsewhere. Returns the OSM XML and the zoo's inside (a little inset).
    """
    nodes: dict[int, tuple[float, float]] = {}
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
            inner[(a, b)] = 50_000 + a * 10 + b
            nodes[inner[(a, b)]] = (3.3 + a * 0.8, 3.3 + b * 0.8)
    for a in range(4):
        for b in range(3):
            footway = {"highway": "footway"}
            ways.append((next(way_ids), [inner[(a, b)], inner[(a, b + 1)]], footway))
            ways.append((next(way_ids), [inner[(b, a)], inner[(b + 1, a)]], footway))
    gate = 60_000
    nodes[gate] = (3.1, 3.2)
    ways.append((next(way_ids), [node(3, 4), gate, inner[(0, 0)]], {"highway": "footway"}))
    public_mid = 60_001
    nodes[public_mid] = (5.8, 5.8)
    ways.append((next(way_ids), [node(5, 6), public_mid, node(6, 5)],
                 {"highway": "path", "foot": "designated"}))
    for k, tags in ((0, {"highway": "path", "fee": "yes"}),
                    (1, {"highway": "service", "access": "private"})):
        nodes[70_000 + k] = (1 + k, -1)
        ways.append((next(way_ids), [node(1 + k, 0), 70_000 + k], tags))

    fence = [(3.05, 3.05), (3.05, 5.95), (5.95, 5.95), (5.95, 3.05)]
    for k, ij in enumerate(fence):
        nodes[80_000 + k] = ij
    ways.append((90_000, [80_000, 80_001, 80_002, 80_003, 80_000],
                 {"tourism": "zoo", "name": "Zoo"}))
    lon0, lat0 = lonlat(3.05, 3.05)
    lon1, lat1 = lonlat(5.95, 5.95)
    inside = shapely.box(lon0, lat0, lon1, lat1).buffer(-1e-5)
    return _osm(nodes, ways), inside


def _edge_midpoints(graph: nx.MultiDiGraph) -> list[shapely.Point]:
    return [
        shapely.line_interpolate_point(data["geometry"], 0.5, normalized=True)
        for _, _, data in graph.edges(data=True)
    ]


def _check_zoo_graph(graph: nx.MultiDiGraph, inside: shapely.Polygon) -> None:
    public = [
        d for _, _, d in graph.edges(data=True) if d.get("foot") == "designated"
    ]
    assert public, "the public path across the zoo stays"
    for (_, _, data), mid in zip(graph.edges(data=True), _edge_midpoints(graph), strict=True):
        if data.get("foot") == "designated":
            continue
        assert not inside.contains(mid), "an edge inside the zoo survived"
    assert not [d for _, _, d in graph.edges(data=True) if d.get("fee") == "yes"]
    assert not [d for _, _, d in graph.edges(data=True) if d.get("access") == "private"]


def test_closed_areas_are_left_out_of_the_tiles_and_the_extract(tmp_path: Path) -> None:
    xml, inside = _zoo_map()
    osm_path = tmp_path / "zoo.osm"
    osm_path.write_text(xml, encoding="utf-8")
    center = Coordinate(*reversed(lonlat(4.5, 4.5)))

    graph, _ = OsmExtractReader().load(osm_path, center, radius_m=2000)
    _check_zoo_graph(graph, inside)

    store = OsmTileStore(data_dir=tmp_path / "data")
    tile_dir = store.build(osm_path, tmp_path / "tiles")
    tiled, _ = store.load_tiles_from_dir(tile_dir, center, 2000)
    _check_zoo_graph(tiled, inside)


def test_loops_never_enter_a_zoo_but_run_around_it(tmp_path: Path) -> None:
    xml, inside = _zoo_map()
    osm_path = tmp_path / "zoo.osm"
    osm_path.write_text(xml, encoding="utf-8")
    start = Coordinate(*reversed(lonlat(0, 4)))
    graph, green = OsmExtractReader().load(osm_path, start, radius_m=2000)
    # The zoo counts as green, so without the rule nature loops would head straight in.
    zoo_green = shapely.box(*inside.buffer(2e-4).bounds)
    enrich_graph_attributes(
        graph, gpd.GeoDataFrame({"geometry": [zoo_green]}, geometry="geometry", crs="EPSG:4326")
    )
    results = LoopPlanner(graph).build_loops(
        start, [2.0], [LoopProfile.NATURE, LoopProfile.MIXED], variants=2
    )
    assert results
    for res in results:
        for pt in res.route.track:
            point = shapely.Point(pt.lon, pt.lat)
            assert not inside.buffer(-1e-4).contains(point), "a loop went into the zoo"


def test_a_locked_gate_cuts_the_way_through_it() -> None:
    a, gate, b = (1, 0.0, 0.0), (2, 0.001, 0.0), (3, 0.002, 0.0)
    graph = _build_graph_from_ways(
        [([a, gate, b], {"highway": "footway", "way_id": "7"})], blocked_nodes={2}
    )
    assert not (graph.has_node(1) and graph.has_node(3) and nx.has_path(graph, 1, 3))


# ---------------------------------------------------------------- levels


def _bridge_ways(steps: bool = False) -> list[tuple[list[tuple[int, float, float]], dict]]:
    """A bridge A-M-B over a street C-M-D that (wrongly) shares the bridge's middle node M.

    The bridge's ends join the ground network through ramps A-R1-C and B-R2-D, each a long
    way round; with steps, a staircase S-M joins the street's side to the bridge on purpose.
    """
    def pt(node_id: int, i: float, j: float) -> tuple[int, float, float]:
        lon, lat = lonlat(i, j)
        return (node_id, lon, lat)

    a, m, b = pt(1, 0, -2), pt(2, 0, 0), pt(3, 0, 2)
    c, d = pt(4, -2, 0), pt(5, 2, 0)
    r1, r2 = pt(6, -2, -2), pt(7, 2, 2)
    ways = [
        ([a, m, b], {"highway": "footway", "bridge": "yes", "layer": "1", "way_id": "10"}),
        ([c, m, d], {"highway": "residential", "way_id": "11"}),
        ([a, r1, c], {"highway": "footway", "way_id": "12"}),
        ([b, r2, d], {"highway": "footway", "way_id": "13"}),
    ]
    if steps:
        s = pt(8, -0.5, 0.5)
        ways.append(([s, m], {"highway": "steps", "way_id": "14"}))
        ways.append(([c, s], {"highway": "footway", "way_id": "15"}))
    return ways


def test_a_street_under_a_bridge_never_joins_it_in_the_middle() -> None:
    graph = _build_graph_from_ways(_bridge_ways())
    # The bridge runs end to end in one piece and the street passes underneath in one piece:
    # the shared middle node joins nothing any more.
    assert 2 not in graph
    assert graph.has_edge(1, 3) and graph.has_edge(4, 5)
    # From the street up onto the bridge's far end only round by a ramp, never straight up.
    path = nx.shortest_path(graph, 4, 3, weight="length")
    assert path in ([4, 1, 3], [4, 5, 3])


def test_steps_join_a_bridge_wherever_they_meet_it() -> None:
    graph = _build_graph_from_ways(_bridge_ways(steps=True))
    assert 8 in set(graph.successors(2))
    path = nx.shortest_path(graph, 4, 2, weight="length")
    assert 8 in path


def test_bridge_ends_still_join_the_ground() -> None:
    graph = _build_graph_from_ways(_bridge_ways())
    assert graph.has_edge(1, 4) and graph.has_edge(3, 5)


# ---------------------------------------------------------------- small loops


def test_cut_small_loops_drops_laps_and_spurs_but_keeps_big_loops() -> None:
    # A 4 km square (40 edges of 100 m) with a 400 m lap around a block at node 10.
    ring = list(range(40)) + [0]
    lap = [100, 101, 102, 10]
    nodes = ring[:11] + lap + ring[11:]
    lengths = [100.0] * (len(nodes) - 1)
    kept = cut_small_loops(nodes, lengths)
    walk = [nodes[kept[0]], *(nodes[k + 1] for k in kept)]
    assert walk == ring

    # An out-and-back spur of 300 m into a dead end.
    spur = [200, 201, 202, 201, 200, 10]
    nodes = ring[:11] + spur + ring[11:]
    kept = cut_small_loops(nodes, [100.0] * (len(nodes) - 1))
    assert [nodes[kept[0]], *(nodes[k + 1] for k in kept)] == ring
    # A far loop keeps its spur: out and back is what it is for.
    kept_far = cut_small_loops(nodes, [100.0] * (len(nodes) - 1), cut_spurs=False)
    assert len(kept_far) == len(nodes) - 1

    # A 1.6 km lobe (more than a quarter of the 5.6 km walk) is a loop around something: it stays.
    lobe = list(range(300, 315)) + [10]
    nodes = ring[:11] + lobe + ring[11:]
    kept = cut_small_loops(nodes, [100.0] * (len(nodes) - 1))
    assert len(kept) == len(nodes) - 1


def _short_cycles(node_ids: tuple[int, ...], graph: nx.MultiDiGraph) -> list[float]:
    lengths = [
        min(d["length"] for d in graph.get_edge_data(u, v).values())
        for u, v in zip(node_ids, node_ids[1:], strict=False)
    ]
    total = sum(lengths)
    limit = min(max(1000.0, 0.25 * total), 0.5 * total)
    cum = [0.0]
    for x in lengths:
        cum.append(cum[-1] + x)
    seen: dict[int, int] = {}
    found = []
    for pos, node in enumerate(node_ids):
        if node in seen and cum[pos] - cum[seen[node]] < limit:
            found.append(cum[pos] - cum[seen[node]])
        seen[node] = pos
    return found


def _grid_with_dead_end() -> tuple[nx.MultiDiGraph, Coordinate, int]:
    graph = make_grid(12)
    tip = 99_999
    lon, lat = lonlat(5, 14)
    graph.add_node(tip, x=lon, y=lat)
    for u, v in ((nid(5, 11), tip), (tip, nid(5, 11))):
        graph.add_edge(u, v, length=300.0, highway="residential", surface="asphalt", way_id=7)
    enrich_graph_attributes(graph, None)
    lon, lat = lonlat(0, 0)
    return graph, Coordinate(lat=lat, lon=lon), tip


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
    assert _short_cycles(cand.node_ids, graph) == []
    assert abs(cand.length_km * 1000.0 - sum(
        min(d["length"] for d in graph.get_edge_data(u, v).values())
        for u, v in zip(cand.node_ids, cand.node_ids[1:], strict=False)
    )) < 1.0


def test_generated_loops_have_no_small_loops() -> None:
    graph, start, _ = _grid_with_dead_end()
    for straightness in (0, 1):
        results = LoopPlanner(graph).build_loops(
            start, [3.0, 5.0], variants=2, straightness=straightness
        )
        assert results
        for res in results:
            assert _short_cycles(res.node_ids, graph) == [], (res.file_name, straightness)

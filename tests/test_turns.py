"""Offline tests for turn metrics and turn-aware (edge-based) routing (stage 03)."""
from __future__ import annotations

import csv
import math
import random
from pathlib import Path
from typing import Any
from unittest.mock import patch

import geopandas as gpd
import networkx as nx
import numpy as np
import pytest
import scipy.sparse.csgraph
import shapely
from click.testing import CliRunner
from learning_support import lonlat, make_grid
from test_width import (
    ALL_PROFILES,
    _job_request,
    _one_result,
    _OneNodeLoader,
    _park_graph,
    _recording_planner,
)

import garmin_routes.edge_routing as edge_routing
from garmin_routes import loops as loops_module
from garmin_routes.api.schemas import JobCreateRequest, RoutesGeoJson, StartPoint
from garmin_routes.api.storage import read_routes_geojson, read_status
from garmin_routes.api.worker import execute_job
from garmin_routes.config import LoopProfile
from garmin_routes.edge_routing import (
    build_edge_graph,
    count_arcs,
    turn_angle_deg,
    turn_penalty_m,
)
from garmin_routes.exceptions import RoutingError
from garmin_routes.geometry import haversine
from garmin_routes.loops import LoopCandidate, LoopPlanner
from garmin_routes.loops_cli import main as loops_main
from garmin_routes.models import Coordinate, Route, Waypoint
from garmin_routes.osm import enrich_graph_attributes
from garmin_routes.turns import compute_turn_metrics

LAT0, LON0 = 49.5938, 17.2509
M_LAT, M_LON = 110_540.0, 111_320.0 * 0.6472  # metres per degree near 49.6 N


def _at(east_m: float, north_m: float) -> Coordinate:
    return Coordinate(lat=LAT0 + north_m / M_LAT, lon=LON0 + east_m / M_LON)


def _densify(corners: list[Coordinate], step_m: float = 20.0) -> list[Coordinate]:
    points: list[Coordinate] = []
    for a, b in zip(corners, corners[1:], strict=False):
        n = max(1, int(haversine(a, b) // step_m))
        for k in range(n):
            t = k / n
            points.append(
                Coordinate(lat=a.lat + (b.lat - a.lat) * t, lon=a.lon + (b.lon - a.lon) * t)
            )
    points.append(corners[-1])
    return points


# ---------------------------------------------------------------- turn metrics


def test_square_track_has_four_turns_of_90_degrees() -> None:
    corners = [_at(0, 0), _at(400, 0), _at(400, 400), _at(0, 400), _at(0, 0)]
    for track in (corners, _densify(corners)):
        metrics = compute_turn_metrics(track)
        assert metrics is not None
        assert metrics.turns == 4
        assert metrics.sharp_turns == 0  # exactly 90 degrees is not above 90
        assert metrics.turns_per_km == pytest.approx(4 / 1.6, rel=0.02)


def test_sharp_turns_are_above_90_degrees() -> None:
    # A hairpin: out 500 m east, then back north-west at a 135 degree heading change.
    track = _densify([_at(0, 0), _at(500, 0), _at(100, 300), _at(0, 0)])
    metrics = compute_turn_metrics(track)
    assert metrics is not None
    assert metrics.sharp_turns >= 2
    assert metrics.turns >= metrics.sharp_turns


def test_straight_and_noisy_tracks_have_no_turns() -> None:
    straight = _densify([_at(0, 0), _at(1000, 0)])
    metrics = compute_turn_metrics(straight)
    assert metrics is not None and metrics.turns == 0

    rng = random.Random(3)
    noisy = [_at(x, rng.uniform(-3, 3)) for x in range(0, 1001, 10)]  # GPS jitter under 8 m
    metrics = compute_turn_metrics(noisy)
    assert metrics is not None and metrics.turns == 0 and metrics.sharp_turns == 0

    assert compute_turn_metrics([_at(0, 0), _at(10, 0)]) is None


def test_short_segments_are_merged_before_counting() -> None:
    # A 90 degree corner built from 5 m steps still counts once, not once per tiny step.
    track = [_at(x, 0) for x in range(0, 200, 5)] + [_at(200, y) for y in range(0, 200, 5)]
    metrics = compute_turn_metrics(track)
    assert metrics is not None and metrics.turns == 1


# ---------------------------------------------------------------- penalties and edge graph


def test_turn_penalty_levels() -> None:
    angles = turn_angle_deg(np.zeros(5), np.array([10.0, 30.0, 60.0, 120.0, 350.0]))
    assert angles.tolist() == [10.0, 30.0, 60.0, 120.0, 10.0]
    assert turn_penalty_m(angles, 1).tolist() == [0.0, 8.0, 25.0, 60.0, 0.0]
    assert turn_penalty_m(angles, 2).tolist() == [0.0, 16.0, 50.0, 120.0, 0.0]
    assert turn_penalty_m(angles, 3).tolist() == [0.0, 32.0, 100.0, 240.0, 0.0]


def _zigzag_graph(zig_offset_m: float = 15.0, road_length_m: float = 1270.0) -> nx.MultiDiGraph:
    """Start A and end B 1000 m apart: a zigzag of 10 hops and one longer, straight road."""
    graph = nx.MultiDiGraph(crs="epsg:4326")
    coords = {1: _at(0, 0), 2: _at(1000, 0)}
    for k in range(1, 10):
        coords[100 + k] = _at(100 * k, zig_offset_m if k % 2 else -zig_offset_m)
    for node, c in coords.items():
        graph.add_node(node, x=c.lon, y=c.lat)
    chain = [1, *range(101, 110), 2]
    tags = {"highway": "residential", "surface": "asphalt", "width": "5"}
    for a, b in zip(chain, chain[1:], strict=False):
        length = haversine(coords[a], coords[b])
        graph.add_edge(a, b, length=length, **tags)
        graph.add_edge(b, a, length=length, **tags)
    for a, b in ((1, 2), (2, 1)):  # straight road, longer than the zigzag
        graph.add_edge(a, b, length=road_length_m, **tags)
    enrich_graph_attributes(graph, None)
    return graph


def _route_nodes(planner: LoopPlanner, pg: Any, a: int, b: int) -> list[int]:
    """Node path a -> b (graph ids) using whatever routing mode the planner has active."""
    if planner._edge_graph is not None:
        search = planner._edge_graph.search(a, pg.base_csr.data)
        path = planner._edge_graph.path_to(search, b)
    else:
        _, preds = scipy.sparse.csgraph.dijkstra(
            pg.base_csr, directed=True, indices=a, return_predecessors=True
        )
        path = planner._reconstruct_path(preds, a, b)
    assert path is not None
    return [planner._node_ids[i] for i in path]


def test_zigzag_shortcut_vs_straight_road_depends_on_straightness() -> None:
    graph = _zigzag_graph()
    planner = LoopPlanner(graph)
    start = _at(0, 0)
    planner._prepare_for_area(start, None)
    pg = planner._prepare_profile_graph(LoopProfile.MIXED)
    a = planner._nearest_node_idx(start)
    b = planner._nearest_node_idx(_at(1000, 0))
    results = {}
    for level in (0, 1, 2, 3):
        planner._straightness = level
        planner._activate_edge_routing(pg, LoopProfile.MIXED, a, 0.0, False, None)
        assert (planner._edge_graph is None) == (level == 0)
        results[level] = _route_nodes(planner, pg, a, b)
    zigzag = [1, *range(101, 110), 2]
    # zigzag: about 1037 m with 9 turns of 25-33 degrees (8 m each at level 1); road: 1270 m.
    assert results[0] == zigzag
    assert results[1] == zigzag  # 1037 + 9 * 8
    assert results[2] == zigzag  # 1037 + 9 * 16
    assert results[3] == [1, 2]  # 1037 + 9 * 32 is longer than the straight road


def test_zero_penalties_edge_routing_matches_node_routing() -> None:
    rng = random.Random(11)
    graph = nx.MultiDiGraph(crs="epsg:4326")
    size = 8
    coords = {(i, j): _at(j * 120, i * 120) for i in range(size) for j in range(size)}
    for (i, j), c in coords.items():
        graph.add_node(i * 100 + j, x=c.lon, y=c.lat)
    for (i, j), c in coords.items():
        for di, dj in ((0, 1), (1, 0)):
            if (i + di, j + dj) in coords:
                length = haversine(c, coords[(i + di, j + dj)]) * rng.uniform(1.0, 1.4)
                for u, v in (((i, j), (i + di, j + dj)), ((i + di, j + dj), (i, j))):
                    graph.add_edge(
                        u[0] * 100 + u[1],
                        v[0] * 100 + v[1],
                        length=length,
                        highway="residential",
                        surface="asphalt",
                    )
    enrich_graph_attributes(graph, None)
    planner = LoopPlanner(graph)
    planner._prepare_for_area(_at(0, 0), None)
    pg = planner._prepare_profile_graph(LoopProfile.MIXED)
    planner._straightness = 3
    planner._turn_penalties = (0.0, 0.0, 0.0, 0.0)
    planner._activate_edge_routing(pg, LoopProfile.MIXED, 0, 0.0, False, None)
    assert planner._edge_graph is not None
    n = len(planner._node_ids)
    for _ in range(12):
        a, b = rng.randrange(n), rng.randrange(n)
        if a == b:
            continue
        edge_path = _route_nodes(planner, pg, a, b)
        planner._edge_graph, saved = None, planner._edge_graph
        node_path = _route_nodes(planner, pg, a, b)
        planner._edge_graph = saved
        assert edge_path == node_path


def test_no_u_turns_except_at_dead_ends() -> None:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    size = 5
    for i in range(size):
        for j in range(size):
            c = _at(j * 100, i * 100)
            graph.add_node(i * 100 + j, x=c.lon, y=c.lat)
    tail = _at(size * 100, 0)  # a dead-end spur off the east side of row 0
    graph.add_node(999, x=tail.lon, y=tail.lat)
    links = [((i, j), (i, j + 1)) for i in range(size) for j in range(size - 1)]
    links += [((i, j), (i + 1, j)) for i in range(size - 1) for j in range(size)]
    ids = [(i * 100 + j, k * 100 + m) for (i, j), (k, m) in links] + [(4, 999)]
    for u, v in ids:
        cu, cv = graph.nodes[u], graph.nodes[v]
        length = haversine(Coordinate(cu["y"], cu["x"]), Coordinate(cv["y"], cv["x"]))
        for x, y in ((u, v), (v, u)):
            graph.add_edge(x, y, length=length, highway="residential", surface="asphalt")
    enrich_graph_attributes(graph, None)
    planner = LoopPlanner(graph)
    planner._prepare_for_area(_at(0, 0), None)
    pg = planner._prepare_profile_graph(LoopProfile.MIXED)
    first, last = planner._edge_bearings(pg)
    eg = build_edge_graph(pg.base_csr, first, last, 2)

    degree = np.diff(eg.indptr)
    src_heads, src_tails = eg.edge_head[eg.arc_src], eg.edge_tail[eg.arc_src]
    uturn = eg.edge_head[eg.arc_dst] == src_tails
    assert uturn.sum() >= 1  # the dead end is the only place a U-turn survives
    assert (degree[src_heads[uturn]] == 1).all()
    assert eg.n_arcs < count_arcs(pg.base_csr)  # U-turn arcs were removed
    assert int(uturn.sum()) == 1  # ... except the single turnaround at the dead end

    planner._straightness = 2
    planner._activate_edge_routing(pg, LoopProfile.MIXED, 0, 0.0, False, None)
    spur = planner._node_to_idx[999]
    rng = random.Random(5)
    n = len(planner._node_ids)
    for _ in range(25):
        a, b = rng.randrange(n), rng.randrange(n)
        if a == b:
            continue
        path = _route_nodes(planner, pg, a, b)
        for x, y, z in zip(path, path[1:], path[2:], strict=False):
            assert x != z or planner._node_to_idx[y] == spur
    # the dead end itself is reachable and can be left again
    assert _route_nodes(planner, pg, 0, spur)[-1] == 999
    assert _route_nodes(planner, pg, spur, 0)[0] == 999


# ---------------------------------------------------------------- planner integration


def test_build_loops_reports_turn_metrics_and_validates_straightness() -> None:
    graph, start = _park_graph()
    for level in (0, 1, 3):
        results = LoopPlanner(graph).build_loops(
            start, [3.0], ALL_PROFILES, variants=1, straightness=level
        )
        assert results
        for res in results:
            assert res.turns_per_km is not None and res.turns_per_km >= 0.0
            assert res.sharp_turns_per_km is not None
            assert res.sharp_turns_per_km <= res.turns_per_km
    for bad in (-1, 4):
        with pytest.raises(RoutingError, match="0 až 3"):
            LoopPlanner(graph).build_loops(start, [3.0], ALL_PROFILES, straightness=bad)


def test_edge_routing_respects_width_filter_and_reuse_penalty() -> None:
    graph, start = _park_graph()
    results = LoopPlanner(graph).build_loops(
        start, [3.0], ALL_PROFILES, variants=2, min_path_width_m=2.0, straightness=3
    )
    assert results
    for res in results:
        assert res.narrowest_m is not None and res.narrowest_m >= 2.0
    planner = LoopPlanner(graph)
    planner._prepare_for_area(start, None, min_path_width_m=2.0)
    pg = planner._prepare_profile_graph(LoopProfile.MIXED)
    planner._straightness = 2
    planner._activate_edge_routing(pg, LoopProfile.MIXED, 0, 2.0, False, None)
    assert planner._edge_graph is not None
    # no arc belongs to a removed (narrow) edge: the edge graph is built from the filtered CSR
    assert planner._edge_graph.edge_head.shape[0] == pg.base_csr.nnz
    assert float(pg.edge_width.min()) >= 2.0
    # reuse penalty: a path whose edges were just used becomes more expensive
    start_idx = planner._nearest_node_idx(start)
    far = planner._nearest_node_idx(
        Coordinate(lat=start.lat + 0.004, lon=start.lon)
    )
    cost = pg.base_csr.data.copy()
    first = planner._edge_graph.search(start_idx, cost)
    path = planner._edge_graph.path_to(first, far)
    assert path is not None
    used = [pg.edge_idx_map[(u, v)] for u, v in zip(path, path[1:], strict=False)]
    penalised = cost.copy()
    penalised[used] *= loops_module._REUSE_PENALTY
    second = planner._edge_graph.search(start_idx, penalised)
    assert planner._edge_graph.path_to(second, far) != path


def test_edge_graph_is_cached_per_profile_and_width_filter() -> None:
    edge_routing._EDGE_GRAPH_CACHE.clear()
    graph, start = _park_graph()
    calls = 0
    original = LoopPlanner._edge_bearings

    def counting(self: LoopPlanner, pg: Any) -> Any:
        nonlocal calls
        calls += 1
        return original(self, pg)

    with patch.object(LoopPlanner, "_edge_bearings", counting):
        LoopPlanner(graph).build_loops(start, [3.0], [LoopProfile.MIXED], straightness=2)
        assert calls == 1
        LoopPlanner(graph).build_loops(start, [3.0], [LoopProfile.MIXED], straightness=2)
        assert calls == 1  # second job in the same process reuses the cached edge graph
        LoopPlanner(graph).build_loops(
            start, [3.0], [LoopProfile.MIXED], straightness=2, min_path_width_m=2.0
        )
        assert calls == 2  # another width filter is another graph
        LoopPlanner(graph).build_loops(start, [3.0], [LoopProfile.MIXED], straightness=3)
        assert calls == 3
    assert len(edge_routing._EDGE_GRAPH_CACHE) == 3


def test_too_many_arcs_falls_back_to_node_routing_with_czech_message() -> None:
    graph, start = _park_graph()
    events: list[str] = []
    with patch.object(loops_module, "MAX_ARCS", 10):
        planner = LoopPlanner(graph)
        results = planner.build_loops(
            start,
            [3.0],
            [LoopProfile.MIXED],
            variants=1,
            straightness=3,
            progress_cb=lambda _p, _f, msg: events.append(msg),
        )
    assert results
    assert any("příliš velký" in msg and "oblouků" in msg for msg in events)
    assert planner._edge_graph is None


def _candidate(sharp_per_km: float, score: float) -> LoopCandidate:
    track = [Coordinate(LAT0, LON0), Coordinate(LAT0 + 0.01, LON0), Coordinate(LAT0, LON0)]
    return LoopCandidate(
        profile=LoopProfile.MIXED,
        target_km=3.0,
        route=Route(track=track, waypoints=[Waypoint("Start/Finish", track[0])], length_m=3000.0),
        length_km=3.0,
        green_share_pct=0.0,
        unpaved_share_pct=0.0,
        max_distance_from_start_km=1.0,
        overlap_pct=0.0,
        score=score,
        unique_edges=frozenset(),
        turns_per_km=5.0,
        sharp_turns_per_km=sharp_per_km,
    )


def test_straightness_three_rejects_sharp_candidates_but_never_all() -> None:
    smooth, sharp = _candidate(0.5, 1.0), _candidate(2.0, 2.0)
    assert LoopPlanner._reject_sharp_turn_candidates([sharp, smooth]) == [smooth]
    assert LoopPlanner._reject_sharp_turn_candidates([sharp]) == [sharp]
    both_sharp = [_candidate(2.0, 1.0), _candidate(3.0, 2.0)]
    assert LoopPlanner._reject_sharp_turn_candidates(both_sharp) == both_sharp


def test_turn_rate_lowers_candidate_score() -> None:
    graph, start = _park_graph()
    scores = {}
    for level in (0, 3):
        res = LoopPlanner(graph)
        res._straightness = level
        res._prepare_for_area(start, None)
        pg = res._prepare_profile_graph(LoopProfile.FAR)
        start_idx = res._nearest_node_idx(start)
        _, preds = scipy.sparse.csgraph.dijkstra(
            pg.base_csr, directed=True, indices=start_idx, return_predecessors=True
        )
        cand = res._evaluate_leg_sequence(
            pg, [res._nearest_node_idx(Coordinate(start.lat + 0.004, start.lon + 0.003))],
            start_idx, preds, LoopProfile.FAR, 3.0,
        )
        assert cand is not None and cand.turns_per_km is not None
        scores[level] = (cand.score, cand.turns_per_km)
    assert scores[3][1] == scores[0][1]
    assert scores[3][0] == pytest.approx(scores[0][0] - 0.01 * 3 * scores[0][1])


# ---------------------------------------------------------------- schema, worker, CLI


def test_schema_and_openapi_contain_straightness_and_turn_metrics() -> None:
    point = StartPoint(lat=49.59, lon=17.25, label="Olomouc")
    assert JobCreateRequest(start=point).straightness == 1
    assert JobCreateRequest(start=point, straightness=0).straightness == 0
    assert JobCreateRequest(start=point, straightness=3).straightness == 3
    for bad in (-1, 4):
        with pytest.raises(ValueError):
            JobCreateRequest(start=point, straightness=bad)
    props = RoutesGeoJson.model_json_schema()["$defs"]["RouteFeatureProperties"]["properties"]
    assert "turns_per_km" in props
    assert "sharp_turns_per_km" in props
    assert "straightness" in JobCreateRequest.model_json_schema()["properties"]


def test_worker_passes_straightness_only_when_not_default_and_exports_metrics(
    tmp_path: Path,
) -> None:
    def with_turns(start: Coordinate, profile: LoopProfile) -> list[Any]:
        from dataclasses import replace

        return [
            replace(r, turns_per_km=4.25, sharp_turns_per_km=0.5)
            for r in _one_result(start, profile)
        ]

    calls: list[dict[str, Any]] = []
    job_dir = tmp_path / "jobs" / "s1"
    execute_job(
        job_id="s1",
        request=_job_request(straightness=3),
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner(calls, with_turns),
    )
    assert calls[0]["straightness"] == 3
    assert read_status(job_dir).state == "done"
    props = read_routes_geojson(job_dir).features[1].properties
    assert props.turns_per_km == 4.25
    assert props.sharp_turns_per_km == 0.5
    gpx_text = (job_dir / "gpx" / "s1-nature-1.gpx").read_text(encoding="utf-8")
    assert "Turns/km: 4.2" in gpx_text or "Turns/km: 4.3" in gpx_text
    assert "Sharp turns/km: 0.5" in gpx_text

    default_calls: list[dict[str, Any]] = []
    execute_job(
        job_id="s2",
        request=_job_request(),
        job_dir=tmp_path / "jobs" / "s2",
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner(default_calls, _one_result),
    )
    assert "straightness" not in default_calls[0]


def test_cli_straightness_option(tmp_path: Path) -> None:
    graph, start = _park_graph()
    out_dir = tmp_path / "routes"
    with patch("garmin_routes.loops_cli.LoopMapLoader") as loader_cls:
        loader_cls.return_value.load.return_value = (graph, gpd.GeoDataFrame({"geometry": []}))
        result = CliRunner().invoke(
            loops_main,
            [
                "--start", f"{start.lat},{start.lon}",
                "--min-km", "3", "--max-km", "3", "--steps", "1",
                "--profiles", "mixed",
                "--variants", "1",
                "--straightness", "3",
                "--out-dir", str(out_dir),
            ],
        )  # fmt: skip
    assert result.exit_code == 0, result.output
    with (out_dir / "summary.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows
    for row in rows:
        assert float(row["turns_per_km"]) >= 0.0
        assert float(row["sharp_turns_per_km"]) >= 0.0

    bad = CliRunner().invoke(
        loops_main, ["--start", "49.59,17.25", "--straightness", "4", "--out-dir", str(tmp_path)]
    )
    assert bad.exit_code != 0


def test_a_limited_leg_search_finds_the_same_way_as_a_full_one() -> None:
    graph, start = _park_graph()
    planner = LoopPlanner(graph)
    planner._prepare_for_area(start, None)
    pg = planner._prepare_profile_graph(LoopProfile.MIXED)
    planner._straightness = 2
    planner._activate_edge_routing(pg, LoopProfile.MIXED, 0, 0.0, False, None)
    eg = planner._edge_graph
    assert eg is not None and np.isfinite(pg.cost_per_m)
    cost = pg.edge_cost_arc.copy()
    start_idx = planner._nearest_node_idx(start)
    targets = range(0, len(planner._node_ids), max(1, len(planner._node_ids) // 25))
    full = eg.search(start_idx, cost)
    assert full is not None
    for b in targets:
        if b != start_idx:
            expected = eg.path_to(full, b)
            assert planner._edge_leg(start_idx, b, cost, None, pg.cost_per_m) == expected
    # a target beyond the limit is not answered by the limited search, only by the full one
    far = max(targets, key=lambda b: float(full.dist[eg.in_idx[eg.in_ptr[b]]]))
    tight = eg.search(start_idx, cost, limit=1.0)
    assert tight is not None and eg.path_to(tight, far) is None
    retries = planner._leg_retries
    assert planner._edge_leg(start_idx, far, cost, None, 1e-9) == eg.path_to(full, far)
    assert planner._leg_retries == retries + 1


def test_vectorised_edge_costs_equal_the_per_edge_cost_bit_for_bit() -> None:
    import itertools

    import numpy as np

    from garmin_routes.config import (
        LoopProfile,
        compute_edge_cost,
        edge_cost_features,
        edge_costs,
        profile_base_weight,
    )

    highways = [None, "path", "footway", ["footway", "residential"], "primary;track", "weird"]
    edges = [
        {
            "highway": hw,
            "footway": fw,
            "sidewalk": sw,
            "green_share": green,
            "unpaved": unpaved,
            "length": length,
        }
        for hw, fw, sw, green, unpaved, length in itertools.product(
            highways, [None, "sidewalk"], [False, True], [0.0, 0.1999, 0.2, 0.73, 1.4],
            [False, True], [0.3, 1.0, 37.25, 812.6],
        )
    ]
    features = [edge_cost_features(e) for e in edges]
    for profile in LoopProfile:
        base = np.array(
            [
                profile_base_weight(hw, side and green < 0.2, profile)
                for hw, side, green, _ in features
            ]
        )
        fast = edge_costs(
            np.array([max(1.0, e["length"]) for e in edges]),
            base,
            np.array([f[2] for f in features]),
            np.array([f[3] for f in features]),
            profile,
        )
        slow = [compute_edge_cost(e, profile) for e in edges]
        assert fast.tolist() == slow, profile


# ---------------------------------------------------------------- geometry only where it is needed


def _grid_start() -> Coordinate:
    lon, lat = lonlat(3, 3)
    return Coordinate(lat=lat, lon=lon)


def _bent_graph() -> nx.MultiDiGraph:
    """A grid whose streets bend: some drawn backwards, some with repeated points, some straight."""
    rng = random.Random(7)
    graph = make_grid(8)
    for u, v, data in graph.edges(data=True):
        a, b = ((graph.nodes[n]["x"], graph.nodes[n]["y"]) for n in (u, v))
        kind = rng.randrange(5)
        if kind == 0:
            continue
        points = [a]
        for t in (0.3, 0.6)[: kind % 3]:
            x, y = a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t
            points.append((x + rng.uniform(-2e-4, 2e-4), y + rng.uniform(-2e-4, 2e-4)))
        points.append(b)
        if kind == 3:
            points = [a, a, (a[0], b[1]), b, b]
        data["geometry"] = shapely.LineString(points[:: rng.choice([1, -1])])
    enrich_graph_attributes(graph)
    return graph


def test_headings_read_all_at_once_equal_those_of_each_street() -> None:
    planner = LoopPlanner(_bent_graph())
    planner._prepare_for_area(_grid_start(), None)
    pg = planner._prepare_profile_graph(LoopProfile.MIXED)
    first, last = planner._edge_bearings(pg)
    assert planner._oriented_geometry == {}, "no street is laid out before a loop uses it"

    def heading(a: Coordinate, b: Coordinate) -> float:
        dx, dy = (b.lon - a.lon) * planner._kx, (b.lat - a.lat) * planner._ky
        return math.degrees(math.atan2(dx, dy))

    for (u, v), pos in pg.edge_idx_map.items():
        line = planner._orient_geometry(u, pg.edge_data[pos])
        line = line or [planner._node_coords[u], planner._node_coords[v]]
        assert haversine(line[0], planner._node_coords[u]) < 0.01
        line = [c for i, c in enumerate(line) if i == 0 or c != line[i - 1]]
        assert first[pos] == pytest.approx(heading(*line[:2]), abs=1e-9)
        assert last[pos] == pytest.approx(heading(*line[-2:]), abs=1e-9)


def test_only_the_streets_of_the_loops_are_laid_out() -> None:
    planner = LoopPlanner(_bent_graph())
    loops = planner.build_loops(_grid_start(), [1.5], (LoopProfile.FAR,), tolerance=0.2)
    assert loops
    assert 0 < len(planner._oriented_geometry) < planner._graph.number_of_edges()

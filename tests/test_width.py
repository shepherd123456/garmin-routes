"""Offline tests for the minimum path width / soft surface feature (stage 01)."""
from __future__ import annotations

import csv
import json
import xml.etree.ElementTree as ET
from pathlib import Path
from typing import Any
from unittest.mock import patch

import geopandas as gpd
import networkx as nx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from click.testing import CliRunner

from garmin_routes.api.schemas import JobCreateRequest, RoutesGeoJson, StartPoint
from garmin_routes.api.storage import read_routes_geojson, read_status
from garmin_routes.api.worker import execute_job
from garmin_routes.config import (
    PATH_WIDTH_ESTIMATES,
    LoopProfile,
    estimate_width_m,
    is_soft_surface,
    parse_width_m,
    resolve_edge_width,
)
from garmin_routes.exceptions import RoutingError
from garmin_routes.extract import (
    _TILE_CACHE_VERSION,
    _WAYS_ARROW_SCHEMA,
    KEEP_WAY_KEYS,
    OsmTileStore,
)
from garmin_routes.geometry import haversine
from garmin_routes.gpx import GPX_NS
from garmin_routes.loops import LoopPlanner, LoopResult
from garmin_routes.loops_cli import main as loops_main
from garmin_routes.models import Coordinate, Route, Waypoint
from garmin_routes.osm import ENRICHMENT_VERSION, enrich_graph_attributes, is_unpaved_edge

STEP_LAT, STEP_LON = 0.001, 0.00155
LAT0, LON0 = 49.5938, 17.2509
ALL_PROFILES = [LoopProfile.NATURE, LoopProfile.MIXED, LoopProfile.FAR]


def _pos(i: int, j: int) -> Coordinate:
    return Coordinate(lat=LAT0 + i * STEP_LAT, lon=LON0 + j * STEP_LON)


def _nid(i: int, j: int) -> int:
    return i * 100 + j + 1


def _park_graph(
    park_surface: str = "gravel", park_width: str = "1", second_gate: bool = False
) -> tuple[nx.MultiDiGraph, Coordinate]:
    """11x11 grid of 3 m roads; a 4x4 park of footways joined by a single gate footway.

    The only way into the green park is the gate footway (10,5)-(11,5), which is 1 m wide;
    second_gate adds another one, (10,3)-(11,3), so a loop can run through the park instead of
    in and back out (which the planner cuts out as a small loop).
    Returns the enriched graph and a start coordinate on the southern edge of the grid.
    """
    graph = nx.MultiDiGraph(crs="epsg:4326")

    def node(i: int, j: int) -> None:
        c = _pos(i, j)
        graph.add_node(_nid(i, j), x=c.lon, y=c.lat)

    def edge(a: tuple[int, int], b: tuple[int, int], **tags: str) -> None:
        length_m = haversine(_pos(*a), _pos(*b))
        graph.add_edge(_nid(*a), _nid(*b), length=length_m, **tags)
        graph.add_edge(_nid(*b), _nid(*a), length=length_m, **tags)

    for i in range(11):
        for j in range(11):
            node(i, j)
    road = {"highway": "residential", "surface": "asphalt", "width": "3"}
    for i in range(11):
        for j in range(10):
            edge((i, j), (i, j + 1), **road)
    for j in range(11):
        for i in range(10):
            edge((i, j), (i + 1, j), **road)

    for i in range(11, 15):
        for j in range(3, 7):
            node(i, j)
    foot = {"highway": "footway", "surface": park_surface, "width": park_width}
    for i in range(11, 15):
        for j in range(3, 6):
            edge((i, j), (i, j + 1), **foot)
    for j in range(3, 7):
        for i in range(11, 14):
            edge((i, j), (i + 1, j), **foot)
    edge((10, 5), (11, 5), **foot)
    if second_gate:
        edge((10, 3), (11, 3), **foot)

    sw, ne = _pos(11, 3), _pos(14, 6)
    park = shapely.box(sw.lon - 0.0003, sw.lat - 0.0003, ne.lon + 0.0003, ne.lat + 0.0003)
    green = gpd.GeoDataFrame({"geometry": [park]}, geometry="geometry", crs="EPSG:4326")
    enrich_graph_attributes(graph, green)
    return graph, _pos(0, 5)


def _row(coord: Coordinate) -> float:
    return (coord.lat - LAT0) / STEP_LAT


# ---------------------------------------------------------------- width parsing and estimates


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        ("2", 2.0),
        ("2.5", 2.5),
        ("2,5", 2.5),
        ("2 m", 2.0),
        ("2.5m", 2.5),
        (" 3 ", 3.0),
        ("2;3", 2.0),
        (["4", "2.5"], 2.5),
        ("6'", None),
        ("6 ft", None),
        ("6'6\"", None),
        ("10 in", None),
        ("2 feet", None),
        ("abc", None),
        ("", None),
        (None, None),
        ("0", None),
        ("-1", None),
        ("500", None),
    ],
)
def test_parse_width_m(raw: Any, expected: float | None) -> None:
    assert parse_width_m(raw) == expected


@pytest.mark.parametrize(
    ("edge", "expected"),
    [
        ({"highway": "primary"}, 8.0),
        ({"highway": "secondary"}, 7.0),
        ({"highway": "tertiary"}, 6.0),
        ({"highway": "residential"}, 5.0),
        ({"highway": "unclassified"}, 5.0),
        ({"highway": "living_street"}, 4.5),
        ({"highway": "service"}, 3.5),
        ({"highway": "pedestrian"}, 4.0),
        ({"highway": "cycleway"}, 2.5),
        ({"highway": "bridleway"}, 2.0),
        ({"highway": "steps"}, 1.5),
        ({"highway": "corridor"}, 1.5),
        ({"highway": "primary_link"}, 8.0),
        ({"highway": "path"}, 1.0),
        ({"highway": "path", "surface": "asphalt"}, 1.5),
        ({"highway": "path", "surface": "gravel"}, 1.0),
        ({"highway": "footway", "footway": "sidewalk"}, 1.5),
        ({"highway": "footway", "footway": "sidewalk", "surface": "asphalt"}, 1.5),
        ({"highway": "footway", "footway": "crossing"}, 2.0),
        ({"highway": "footway", "surface": "paving_stones"}, 2.0),
        ({"highway": "footway", "surface": "gravel"}, 1.2),
        ({"highway": "footway"}, 1.2),
        ({"highway": "track", "tracktype": "grade1"}, 3.5),
        ({"highway": "track", "tracktype": "grade2"}, 3.0),
        ({"highway": "track", "tracktype": "grade3"}, 2.5),
        ({"highway": "track", "tracktype": "grade4"}, 2.0),
        ({"highway": "track", "tracktype": "grade5"}, 2.0),
        ({"highway": "track"}, 2.5),
    ],
)
def test_estimate_table(edge: dict[str, str], expected: float) -> None:
    assert estimate_width_m(edge) == expected


def test_estimate_table_values_from_config() -> None:
    assert PATH_WIDTH_ESTIMATES["residential"] == 5.0
    assert set(PATH_WIDTH_ESTIMATES) >= {"primary", "secondary", "tertiary", "service", "steps"}


def test_width_source_priority_tag_then_est_width_then_estimate() -> None:
    assert resolve_edge_width({"highway": "path", "width": "2.5", "est_width": "4"}) == (2.5, "tag")
    assert resolve_edge_width({"highway": "path", "est_width": "4"}) == (4.0, "est_width")
    assert resolve_edge_width({"highway": "path", "width": "6'", "est_width": "3"}) == (
        3.0,
        "est_width",
    )
    assert resolve_edge_width({"highway": "path", "width": "6'"}) == (1.0, "estimate")
    assert resolve_edge_width({"highway": "residential"}) == (5.0, "estimate")


def test_soft_surface_detection() -> None:
    for surface in ("grass", "ground", "dirt", "earth", "mud", "sand", "grass_paver"):
        assert is_soft_surface({"surface": surface})
    for surface in ("asphalt", "gravel", "compacted", None):
        assert not is_soft_surface({"surface": surface})


def test_enrichment_adds_width_attributes() -> None:
    graph = nx.MultiDiGraph(crs="epsg:4326")
    graph.add_node(1, x=17.25, y=49.59)
    graph.add_node(2, x=17.26, y=49.59)
    graph.add_node(3, x=17.27, y=49.59)
    graph.add_edge(1, 2, length=700.0, highway="path", width="2,5", surface="grass")
    graph.add_edge(2, 3, length=700.0, highway="residential")
    enrich_graph_attributes(graph, None)
    tagged = graph.edges[1, 2, 0]
    assert tagged["width_m"] == 2.5
    assert tagged["width_source"] == "tag"
    assert tagged["soft_surface"] is True
    estimated = graph.edges[2, 3, 0]
    assert estimated["width_m"] == 5.0
    assert estimated["width_source"] == "estimate"
    assert estimated["soft_surface"] is False
    assert ENRICHMENT_VERSION >= 3


# ---------------------------------------------------------------- tile format


def test_tile_format_keeps_width_tags_and_old_caches_are_outdated(tmp_path: Path) -> None:
    assert _TILE_CACHE_VERSION >= 2
    for key in ("width", "est_width", "footway", "surface", "tracktype"):
        assert key in KEEP_WAY_KEYS
        assert key in _WAYS_ARROW_SCHEMA.names

    store = OsmTileStore(data_dir=tmp_path)
    tile_dir = tmp_path / "tiles" / "europe_czech-republic"
    tile_dir.mkdir(parents=True)
    assert store.is_outdated(tile_dir) is False
    (tile_dir / "ways_1_1.parquet").write_bytes(b"x")
    manifest = {"version": 1, "tile_deg": 0.25}
    (tile_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert store.is_outdated(tile_dir) is True
    assert store.has_cache(tile_dir) is False
    manifest["version"] = _TILE_CACHE_VERSION
    (tile_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    assert store.is_outdated(tile_dir) is False
    assert store.has_cache(tile_dir) is True


def test_width_tag_survives_tile_roundtrip_into_enriched_graph(tmp_path: Path) -> None:
    tile_dir = tmp_path / "tiles" / "x"
    tile_dir.mkdir(parents=True)
    rows = [
        {
            "way_id": 1,
            "node_ids": [1, 2],
            "lons": [17.3000, 17.3050],
            "lats": [49.6000, 49.6050],
            "highway": "footway",
            "surface": "grass",
            "width": "2,5",
            "est_width": "4",
        },
        {
            "way_id": 2,
            "node_ids": [2, 3],
            "lons": [17.3050, 17.3100],
            "lats": [49.6050, 49.6000],
            "highway": "path",
            "est_width": "3 m",
        },
        {
            "way_id": 3,
            "node_ids": [3, 4],
            "lons": [17.3100, 17.3150],
            "lats": [49.6000, 49.6050],
            "highway": "track",
            "tracktype": "grade1",
        },
    ]
    pq.write_table(
        pa.Table.from_pylist(rows, schema=_WAYS_ARROW_SCHEMA), tile_dir / "ways_198_69.parquet"
    )
    graph, green = OsmTileStore(data_dir=tmp_path).load_tiles_from_dir(
        tile_dir, Coordinate(49.6000, 17.3000), 2000
    )
    enrich_graph_attributes(graph, green)
    by_way = {}
    for _, _, data in graph.edges(data=True):
        by_way[data["highway"]] = (data["width_m"], data["width_source"], data["soft_surface"])
    assert by_way["footway"] == (2.5, "tag", True)
    assert by_way["path"] == (3.0, "est_width", False)
    assert by_way["track"] == (3.5, "estimate", False)


# ---------------------------------------------------------------- planner


def test_width_filter_removes_edges_before_graph_is_built() -> None:
    graph, start = _park_graph()
    park_nodes = {_nid(i, j) for i in range(11, 15) for j in range(3, 7)}

    unlimited = LoopPlanner(graph)
    unlimited._prepare_for_area(start, None)
    assert park_nodes <= set(unlimited._node_ids)

    limited = LoopPlanner(graph)
    limited._prepare_for_area(start, None, min_path_width_m=2.0)
    assert not park_nodes & set(limited._node_ids)
    for _, _, data in limited._graph.edges(data=True):
        assert data["width_m"] >= 2.0


def test_route_uses_road_with_min_width_and_may_use_footway_without() -> None:
    graph, start = _park_graph()

    wide = LoopPlanner(graph).build_loops(
        start, [3.0], ALL_PROFILES, variants=2, min_path_width_m=2.0
    )
    assert wide
    for res in wide:
        assert res.narrowest_m is not None
        assert res.narrowest_m >= 2.0
        assert max(_row(p) for p in res.route.track) <= 10.01  # never entered the park

    graph, start = _park_graph(second_gate=True)
    free = LoopPlanner(graph).build_loops(start, [3.0], ALL_PROFILES, variants=2)
    nature = [r for r in free if r.profile == LoopProfile.NATURE]
    assert nature
    assert nature[0].narrowest_m == 1.0  # nature loop takes the 1 m footway into the park
    assert max(_row(p) for p in nature[0].route.track) > 10.5


def test_never_routes_over_excluded_edge_on_the_way_back() -> None:
    graph, start = _park_graph()
    planner = LoopPlanner(graph)
    planner._prepare_for_area(start, None, min_path_width_m=2.0)
    pg = planner._prepare_profile_graph(LoopProfile.NATURE)
    assert float(pg.edge_width.min()) >= 2.0


def test_avoid_soft_surfaces_removes_grass_even_when_wide_enough() -> None:
    graph, start = _park_graph(park_surface="grass", park_width="3", second_gate=True)
    results = LoopPlanner(graph).build_loops(
        start, [3.0], ALL_PROFILES, variants=2, avoid_soft_surfaces=True
    )
    assert results
    for res in results:
        assert max(_row(p) for p in res.route.track) <= 10.01
    free = LoopPlanner(graph).build_loops(start, [3.0], [LoopProfile.NATURE], variants=1)
    assert max(_row(p) for p in free[0].route.track) > 10.5


def test_width_estimated_pct_counts_untagged_edges() -> None:
    graph, start = _park_graph()
    for _, _, data in graph.edges(data=True):
        data.pop("width", None)  # nothing is tagged any more
    enrich_graph_attributes(graph, None)
    res = LoopPlanner(graph).build_loops(
        start, [3.0], [LoopProfile.FAR], variants=1, min_path_width_m=2.0
    )[0]
    assert res.width_estimated_pct == pytest.approx(100.0)
    assert res.narrowest_m == 5.0

    tagged_graph, tagged_start = _park_graph()
    tagged = LoopPlanner(tagged_graph).build_loops(
        tagged_start, [3.0], [LoopProfile.FAR], variants=1, min_path_width_m=2.0
    )[0]
    assert tagged.width_estimated_pct == 0.0


def _island_graph(island_offset_rows: float) -> tuple[nx.MultiDiGraph, Coordinate, int]:
    """A 3 m road grid plus an island of 1 m footways around the requested start coordinate."""
    graph, _ = _park_graph()
    start = _pos(-island_offset_rows, 5)
    island_ids = []
    for k in range(3):
        c = Coordinate(lat=start.lat, lon=start.lon + k * STEP_LON)
        island_ids.append(9000 + k)
        graph.add_node(9000 + k, x=c.lon, y=c.lat)
    # The island hangs on the road grid only through 1 m footways.
    links = [*zip(island_ids, island_ids[1:], strict=False), (island_ids[-1], _nid(0, 7))]
    for a, b in links:
        length_m = haversine(
            Coordinate(graph.nodes[a]["y"], graph.nodes[a]["x"]),
            Coordinate(graph.nodes[b]["y"], graph.nodes[b]["x"]),
        )
        for u, v in ((a, b), (b, a)):
            graph.add_edge(u, v, length=length_m, highway="footway", width="1", surface="gravel")
    enrich_graph_attributes(graph, None)
    return graph, start, island_ids[0]


def test_start_snaps_to_filtered_component_and_reports_distance() -> None:
    graph, start, island_node = _island_graph(island_offset_rows=1.0)  # about 111 m below row 0
    unfiltered = LoopPlanner(graph)
    unfiltered._prepare_for_area(start, None)
    assert unfiltered._nearest_node(start) == island_node

    events: list[tuple[str, float, str]] = []
    planner = LoopPlanner(graph)
    results = planner.build_loops(
        start,
        [3.0],
        [LoopProfile.FAR],
        variants=1,
        min_path_width_m=2.0,
        progress_cb=lambda phase, frac, msg: events.append((phase, frac, msg)),
    )
    assert results
    snapped = planner._node_ids[planner._nearest_node_idx(start)]
    assert snapped != island_node
    assert snapped in planner._graph.nodes
    assert any("přichycen" in msg and "m" in msg for _, _, msg in events)
    assert results[0].narrowest_m is not None and results[0].narrowest_m >= 2.0


def test_start_too_far_from_filtered_graph_fails_with_czech_message() -> None:
    graph, start, _ = _island_graph(island_offset_rows=4.0)  # about 440 m below row 0
    with pytest.raises(RoutingError, match="Start je"):
        LoopPlanner(graph).build_loops(
            start, [3.0], [LoopProfile.FAR], variants=1, min_path_width_m=2.0
        )


def test_width_limit_too_strict_gives_czech_hint() -> None:
    graph, start = _park_graph()
    with pytest.raises(RoutingError) as excinfo:
        LoopPlanner(graph).build_loops(start, [3.0], ALL_PROFILES, min_path_width_m=6.0)
    message = str(excinfo.value)
    assert "příliš přísný" in message
    assert "menší hodnotu" in message

    events: list[tuple[str, float, str]] = []
    results = LoopPlanner(graph).build_loops(
        start,
        [40.0],  # far longer than the synthetic area allows
        [LoopProfile.FAR],
        variants=1,
        min_path_width_m=2.0,
        progress_cb=lambda phase, frac, msg: events.append((phase, frac, msg)),
    )
    assert results == []
    assert "příliš přísný" in events[-1][2]
    assert "menší hodnotu" in events[-1][2]


def test_min_path_width_is_validated_by_planner_and_schema() -> None:
    graph, start = _park_graph()
    with pytest.raises(RoutingError, match="0 až 6"):
        LoopPlanner(graph).build_loops(start, [3.0], ALL_PROFILES, min_path_width_m=7.0)
    with pytest.raises(RoutingError, match="0 až 6"):
        LoopPlanner(graph).build_loops(start, [3.0], ALL_PROFILES, min_path_width_m=-0.5)

    point = StartPoint(lat=49.59, lon=17.25, label="Olomouc")
    defaults = JobCreateRequest(start=point)
    assert defaults.min_path_width_m == 0.0
    assert defaults.avoid_soft_surfaces is False
    assert JobCreateRequest(start=point, min_path_width_m=6.0).min_path_width_m == 6.0
    with pytest.raises(ValueError):
        JobCreateRequest(start=point, min_path_width_m=6.5)
    with pytest.raises(ValueError):
        JobCreateRequest(start=point, min_path_width_m=-1)


def test_openapi_schema_contains_width_metrics() -> None:
    schema = RoutesGeoJson.model_json_schema()
    props = schema["$defs"]["RouteFeatureProperties"]["properties"]
    assert "narrowest_m" in props
    assert "width_estimated_pct" in props
    request_props = JobCreateRequest.model_json_schema()["properties"]
    assert "min_path_width_m" in request_props
    assert "avoid_soft_surfaces" in request_props


# ---------------------------------------------------------------- worker


class _OneNodeLoader:
    def load(self, center: Coordinate, **_kwargs: Any) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        graph = nx.MultiDiGraph(crs="epsg:4326")
        graph.add_node(1, x=center.lon, y=center.lat)
        return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")


def _recording_planner(calls: list[dict[str, Any]], results_factory: Any) -> Any:
    class _Planner:
        def __init__(self, _graph: nx.MultiDiGraph) -> None:
            pass

        def build_loops(self, start: Coordinate, **kwargs: Any) -> list[LoopResult]:
            calls.append(kwargs)
            return results_factory(start, kwargs["profiles"][0])

    return _Planner


def _one_result(start: Coordinate, profile: LoopProfile) -> list[LoopResult]:
    route = Route(
        track=[start, Coordinate(lat=start.lat + 0.01, lon=start.lon + 0.01), start],
        waypoints=[Waypoint("Start/Finish", start)],
        length_m=10_100.0,
    )
    return [
        LoopResult(
            file_name="x.gpx",
            profile=profile,
            target_km=10.0,
            variant_index=1,
            route=route,
            length_km=10.1,
            green_share_pct=50.0,
            unpaved_share_pct=20.0,
            max_distance_from_start_km=3.0,
            overlap_pct=5.0,
            narrowest_m=2.5,
            width_estimated_pct=40.0,
        )
    ]


def _job_request(**extra: Any) -> JobCreateRequest:
    return JobCreateRequest(
        start=StartPoint(lat=49.5938, lon=17.2509, label="Olomouc", country_code="cz"),
        min_km=10.0,
        max_km=10.0,
        steps=1,
        profiles=["nature"],
        variants=1,
        **extra,
    )


def test_worker_passes_width_settings_and_exports_metrics(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    job_dir = tmp_path / "jobs" / "j1"
    execute_job(
        job_id="j1",
        request=_job_request(min_path_width_m=2.0, avoid_soft_surfaces=True),
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner(calls, _one_result),
    )
    assert calls[0]["min_path_width_m"] == 2.0
    assert calls[0]["avoid_soft_surfaces"] is True
    assert read_status(job_dir).state == "done"
    props = read_routes_geojson(job_dir).features[1].properties
    assert props.narrowest_m == 2.5
    assert props.width_estimated_pct == 40.0
    gpx_text = (job_dir / "gpx" / "j1-nature-1.gpx").read_text(encoding="utf-8")
    assert "Narrowest: 2.5 m" in gpx_text
    assert "Width estimated: 40%" in gpx_text


def test_worker_omits_width_settings_by_default(tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    execute_job(
        job_id="j2",
        request=_job_request(),
        job_dir=tmp_path / "jobs" / "j2",
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner(calls, _one_result),
    )
    assert "min_path_width_m" not in calls[0]
    assert "avoid_soft_surfaces" not in calls[0]


def test_worker_reports_strict_width_limit_when_no_loop_found(tmp_path: Path) -> None:
    job_dir = tmp_path / "jobs" / "j3"
    execute_job(
        job_id="j3",
        request=_job_request(min_path_width_m=4.0),
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _OneNodeLoader(),
        planner_factory=_recording_planner([], lambda _s, _p: []),
    )
    status = read_status(job_dir)
    assert status.state == "error"
    assert status.error is not None
    assert "příliš přísný" in status.error
    assert "menší hodnotu" in status.error


# ---------------------------------------------------------------- CLI


def test_cli_min_width_flags_write_metrics(tmp_path: Path) -> None:
    graph, start = _park_graph()
    out_dir = tmp_path / "routes"
    runner = CliRunner()
    with patch("garmin_routes.loops_cli.LoopMapLoader") as loader_cls:
        loader_cls.return_value.load.return_value = (graph, gpd.GeoDataFrame({"geometry": []}))
        result = runner.invoke(
            loops_main,
            [
                "--start", f"{start.lat},{start.lon}",
                "--min-km", "3", "--max-km", "3", "--steps", "1",
                "--profiles", "nature",
                "--variants", "1",
                "--min-width", "2",
                "--avoid-soft-surfaces",
                "--out-dir", str(out_dir),
            ],
        )  # fmt: skip
    assert result.exit_code == 0, result.output
    with (out_dir / "summary.csv").open(encoding="utf-8") as fh:
        rows = list(csv.DictReader(fh))
    assert rows
    for row in rows:
        assert float(row["narrowest_m"]) >= 2.0
        assert 0.0 <= float(row["width_estimated_pct"]) <= 100.0
        root = ET.parse(out_dir / row["file"]).getroot()
        desc = root.find(f"{{{GPX_NS}}}metadata/{{{GPX_NS}}}desc")
        assert desc is not None and "Narrowest:" in (desc.text or "")


def test_cli_rejects_out_of_range_min_width(tmp_path: Path) -> None:
    result = CliRunner().invoke(
        loops_main,
        ["--start", "49.59,17.25", "--min-width", "7", "--out-dir", str(tmp_path / "r")],
    )
    assert result.exit_code != 0


def test_the_routes_say_which_minimum_width_the_job_asked_for() -> None:
    from garmin_routes.api.worker import _build_routes_geojson

    start = Coordinate(lat=49.5938, lon=17.2509)
    results = _one_result(start, LoopProfile.NATURE)
    wide = _build_routes_geojson("job", _job_request(min_path_width_m=2.0), results)
    assert wide.min_path_width_m == 2.0
    assert _build_routes_geojson("job", _job_request(), results).min_path_width_m is None


def test_the_planners_best_loop_of_each_profile_is_recommended() -> None:
    from dataclasses import replace

    from garmin_routes.api.schemas import RouteFeature
    from garmin_routes.api.worker import _build_routes_geojson

    start = Coordinate(lat=49.5938, lon=17.2509)
    nature = _one_result(start, LoopProfile.NATURE)[0]
    far = _one_result(start, LoopProfile.FAR)[0]
    results = [
        replace(nature, score=0.4),
        replace(nature, score=0.7),
        replace(far, score=-0.2),
    ]
    geojson = _build_routes_geojson("job", _job_request(), results)
    flags = [f.properties.recommended for f in geojson.features if isinstance(f, RouteFeature)]
    assert flags == [False, True, True]

    # Results without the planner's score (older code paths) leave the choice to the web app.
    plain = _build_routes_geojson("job", _job_request(), [nature])
    assert [f.properties.recommended for f in plain.features if isinstance(f, RouteFeature)] == [
        None
    ]


def test_a_paved_path_is_not_unpaved() -> None:
    assert not is_unpaved_edge({"highway": "path", "surface": "asphalt"})
    assert is_unpaved_edge({"highway": "path"})
    assert is_unpaved_edge({"highway": "track", "surface": ["asphalt", "ground"]})
    assert not is_unpaved_edge({"highway": "footway"})

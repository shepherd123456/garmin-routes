"""Whose map is it: Overpass or a country's tiles, and which country's (made-up streets only)."""

from __future__ import annotations

import json
import os
import shutil
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest
import shapely
from click.testing import CliRunner
from learning_support import gpx_bytes, lonlat, loop_nodes, make_grid, walk

from garmin_routes import extract, rules
from garmin_routes.borders import BorderLine, BorderLines, load_map
from garmin_routes.exceptions import OverpassError
from garmin_routes.extract import (
    _ENRICHED_GRAPH_MEMORY_CACHE,
    _TILE_CACHE_VERSION,
    _WAYS_ARROW_SCHEMA,
    ContextPoint,
    LoopMapLoader,
    _tile_indices,
    _tile_set_cache_key,
)
from garmin_routes.graph_build import Area, MapFeatures, MotorNode
from garmin_routes.learning import analysis
from garmin_routes.loops_cli import main as loops_main
from garmin_routes.models import Coordinate
from garmin_routes.osm import enrich_graph_attributes, make_cache_key

TY, TX = 40, 80  # one tile in the sea; the border between the two countries runs through it
CENTER = Coordinate(lat=TY * 0.25 + 0.1, lon=TX * 0.25 + 0.1)
CZ, SK = "europe_czech-republic", "europe_slovakia"
OVERPASS_WAY = 900


def _way(way_id: int, first_node: int, north: float = 0.0) -> dict[str, Any]:
    lat = CENTER.lat + north
    return {
        "way_id": way_id,
        "node_ids": [first_node, first_node + 1],
        "lons": [CENTER.lon, CENTER.lon + 0.001],
        "lats": [lat, lat],
        "highway": "path",
        "surface": "gravel",
    }


def _write_tiles(
    data_dir: Path,
    slug: str,
    ways: list[dict[str, Any]],
    at: tuple[float, float] = (CENTER.lon, CENTER.lat),
) -> Path:
    ty, tx = _tile_indices(at[1], at[0])
    tile_dir = data_dir / "tiles" / slug
    tile_dir.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist(ways, schema=_WAYS_ARROW_SCHEMA), tile_dir / f"ways_{ty}_{tx}.parquet"
    )
    manifest = {"version": _TILE_CACHE_VERSION, "tile_deg": 0.25}
    (tile_dir / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return tile_dir


class _Overpass:
    def __init__(self) -> None:
        self.calls = 0

    def fetch_map(self, center: Coordinate, _radius_m: int, progress_cb: Any = None) -> Any:
        self.calls += 1
        graph = nx.MultiDiGraph(crs="epsg:4326")
        for node, north in ((91, 0.0), (92, 0.001)):
            graph.add_node(node, x=center.lon, y=center.lat + north)
        for u, v in ((91, 92), (92, 91)):
            graph.add_edge(u, v, length=110.0, highway="path", way_id=OVERPASS_WAY)
        return graph, gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4326")


class _NoDownload:
    def ensure_extract(self, *_args: Any, **_kwargs: Any) -> Path:
        raise RuntimeError("no download in tests")


@pytest.fixture
def loader(tmp_path: Path) -> LoopMapLoader:
    _ENRICHED_GRAPH_MEMORY_CACHE.clear()
    made = LoopMapLoader(
        overpass_client=_Overpass(),  # type: ignore[arg-type]
        downloader=_NoDownload(),  # type: ignore[arg-type]
        cache_dir=tmp_path / "cache",
        data_dir=tmp_path,
    )
    return made


def _ways(loader: LoopMapLoader, source: str = "auto", country: str = "cz", **options: Any) -> set:
    graph, _ = loader.load(CENTER, 500, source=source, country_code=country, **options)
    return {int(data["way_id"]) for *_, data in graph.edges(data=True)}


def test_a_cached_overpass_map_does_not_stand_in_for_the_country_map(
    loader: LoopMapLoader, tmp_path: Path
) -> None:
    assert _ways(loader, "auto") == {OVERPASS_WAY}  # no country map yet
    assert _ways(loader, "auto") == {OVERPASS_WAY} and loader._overpass.calls == 1
    _write_tiles(tmp_path, CZ, [_way(1, 1)])
    assert _ways(loader, "auto") == {1}
    assert _ways(loader, "overpass") == {OVERPASS_WAY} and loader._overpass.calls == 1


def test_two_countries_sharing_a_tile_keep_a_graph_each(
    loader: LoopMapLoader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    _write_tiles(tmp_path, CZ, [_way(1, 1)])
    _write_tiles(tmp_path, SK, [_way(2, 3)])
    assert (_ways(loader, country="cz"), _ways(loader, country="sk")) == ({1}, {2})
    _ENRICHED_GRAPH_MEMORY_CACHE.clear()

    def never(*_args: Any, **_kwargs: Any) -> None:
        raise AssertionError("the graph was built again")

    monkeypatch.setattr(extract, "build_graph", never)
    assert (_ways(loader, country="cz"), _ways(loader, country="sk")) == ({1}, {2})


def test_caches_named_the_old_way_are_still_used(
    loader: LoopMapLoader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    cache = tmp_path / "cache"
    _ways(loader, "overpass")
    key = f"{make_cache_key(CENTER, 500)}_r{rules.RULES_VERSION}"
    for ending in (".graphml", "_green.geojson"):
        (cache / f"{key}_overpass{ending}").rename(cache / f"{key}{ending}")
    assert _ways(loader, "overpass") == {OVERPASS_WAY} and loader._overpass.calls == 1

    _write_tiles(tmp_path, CZ, [_way(1, 1)])
    _write_tiles(tmp_path, SK, [_way(2, 3)])
    _ways(loader, country="cz")
    (saved,) = cache.glob("tiles_*.pkl")
    old = cache / f"{_tile_set_cache_key(((TY, TX),))}.pkl"
    saved.rename(old)
    _ENRICHED_GRAPH_MEMORY_CACHE.clear()
    assert _ways(loader, country="sk") == {2}, "the old file holds the other country"
    assert old.exists()
    monkeypatch.setattr(extract, "build_graph", None)  # calling it would fail
    assert _ways(loader, country="cz") == {1}
    assert saved.exists() and not old.exists()


# ---------------------------------------------------------------- both sides of a border


def _square(size: float) -> shapely.Polygon:
    x, y = CENTER.lon, CENTER.lat + 0.01
    return shapely.Polygon([(x, y), (x + size, y), (x + size, y + size), (x, y + size)])


def test_ready_neighbours_join_the_map_and_shared_things_count_once(
    loader: LoopMapLoader, tmp_path: Path
) -> None:
    border_way = {**_way(5, 2), "node_ids": [2, 3]}
    cz = _write_tiles(tmp_path, CZ, [_way(1, 1), border_way])
    sk = _write_tiles(tmp_path, SK, [border_way, _way(2, 3, north=0.001)])
    _write_tiles(tmp_path, "my_own_extract", [_way(7, 70)])
    half_built = _write_tiles(tmp_path, "europe_poland", [_way(8, 80)])
    (half_built / "manifest.json").unlink()
    assert _ways(loader) == {1, 5}
    assert _ways(loader, neighbours=True) == {1, 2, 5}
    assert _ways(loader, country="sk", neighbours=True) == {1, 2, 5}
    assert _ways(loader) == {1, 5}, "the joint map has a cache of its own"
    graph, _ = loader.load(CENTER, 500, country_code="cz", neighbours=True)
    assert graph.number_of_edges(2, 3) == 1
    assert loader._tile_store.tile_dirs_for_area(CENTER, 500)[:2] == [cz, sk]


def test_a_rebuilt_neighbour_makes_the_joint_map_old(loader: LoopMapLoader, tmp_path: Path) -> None:
    _write_tiles(tmp_path, CZ, [_way(1, 1)])
    sk = _write_tiles(tmp_path, SK, [_way(2, 3)])
    assert _ways(loader, neighbours=True) == {1, 2}
    shutil.rmtree(sk)
    _write_tiles(tmp_path, SK, [_way(4, 3)])
    os.utime(sk / "manifest.json", (1, 1))
    assert _ways(loader, neighbours=True) == {1, 4}


def test_features_known_to_both_countries_are_not_doubled() -> None:
    end = MotorNode(1, 0.0, 0.0, "motorway", 0, 1)
    shared = Area(_square(0.01), {"access": "no"})
    home = MapFeatures([shared], {1: {"barrier": "gate"}}, [end, end], [(9, 0.0, 0.0)])
    abroad = MapFeatures(
        [Area(_square(0.01), {"access": "no"}), Area(_square(0.02), {"access": "no"})],
        {2: {"barrier": "gate"}},
        [end, MotorNode(2, 0.0, 0.0, "motorway", 0, 2)],
        [(9, 0.0, 0.0)],
    )
    merged = extract._merge_features([home, abroad])
    assert len(merged.areas) == 2 and set(merged.barriers) == {1, 2} and len(merged.crossings) == 1
    assert sorted((n.node_id, n.ends) for n in merged.motor_nodes) == [(1, 1), (1, 1), (2, 2)]


def _borders(*countries: str) -> BorderLines:
    lat = CENTER.lat + 0.0005
    line = shapely.LineString([(CENTER.lon - 1, lat), (CENTER.lon + 1, lat)])
    return BorderLines([BorderLine(line, frozenset(countries))])


def test_a_start_near_a_border_gets_both_sides(loader: LoopMapLoader, tmp_path: Path) -> None:
    def ways(borders: BorderLines | None) -> tuple[set[int], bool]:
        graph, both = load_map(loader, borders, CENTER, 500, 1000.0, "cz")
        return {int(data["way_id"]) for *_, data in graph.edges(data=True)}, both

    _write_tiles(tmp_path, CZ, [_way(1, 1)])
    internal = _borders("CZ", "SK")
    assert ways(internal) == ({OVERPASS_WAY}, True)  # the neighbour's tiles are not ready
    _write_tiles(tmp_path, SK, [_way(2, 3)])
    assert ways(internal) == ({1, 2}, True) and loader._overpass.calls == 1
    assert ways(None) == ways(BorderLines()) == ({1}, True)
    assert ways(_borders("CZ", "UA")) == ({1}, True)  # nothing to run to behind it


def test_without_the_other_side_the_map_of_home_is_used(
    loader: LoopMapLoader, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def down(*_args: Any, **_kwargs: Any) -> None:
        raise OverpassError("down")

    monkeypatch.setattr(loader._overpass, "fetch_map", down)
    _write_tiles(tmp_path, CZ, [_way(1, 1)])
    graph, both = load_map(loader, _borders("CZ", "SK"), CENTER, 500, 1000.0, "cz")
    assert graph.number_of_edges() == 2 and not both


def test_the_command_line_and_the_run_analysis_ask_for_both_sides(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    grid = make_grid(21)
    enrich_graph_attributes(grid)
    lon, lat = lonlat(10, 10)
    border = BorderLine(
        shapely.LineString([lonlat(12.5, -5), lonlat(12.5, 26)]), frozenset({"CZ", "SK"})
    )
    asked: list[dict[str, Any]] = []

    class _Recorder:
        def __init__(self, *_args: Any, **_kwargs: Any) -> None:
            pass

        def tiles_ready(self, _country: str | None) -> bool:
            return True

        def load(self, **options: Any) -> Any:
            asked.append(options)
            return grid, None

    class _Source:
        def __init__(self, _cache: Path) -> None:
            pass

        def load(self, *_args: Any) -> BorderLines:
            return BorderLines([border])

    monkeypatch.setenv("GARMIN_ROUTES_BORDERS", "1")
    monkeypatch.setattr("garmin_routes.loops_cli.LoopMapLoader", _Recorder)
    monkeypatch.setattr("garmin_routes.loops_cli.BorderSource", _Source)
    done = CliRunner().invoke(
        loops_main,
        ["--start", f"{lat},{lon}", "--min-km", "3", "--max-km", "3", "--steps", "1",
         "--profiles", "far", "--tolerance", "0.1", "--no-learning", "--no-hints",
         "--country", "cz", "--out-dir", str(tmp_path / "routes")],
    )  # fmt: skip
    assert done.exit_code == 0, done.output
    (options,) = asked
    assert options["source"] == "auto" and options["neighbours"] is True

    # The analysis of a run takes the signals and crossings of every country there as well.
    data_dir = tmp_path / "data"
    signals = [(CZ, 1, "traffic_signals"), (SK, 1, "traffic_signals"), (SK, 2, "stop")]
    for slug in (CZ, SK):
        _write_tiles(data_dir, slug, [], lonlat(0, 0))
        rows = [
            {"node_id": n, "lat": lonlat(0, n)[1], "lon": lonlat(0, n)[0], "kind": kind}
            for s, n, kind in signals
            if s == slug
        ]
        ty, tx = _tile_indices(lonlat(0, 1)[1], lonlat(0, 1)[0])
        folder = data_dir / "tiles" / slug
        pq.write_table(pa.Table.from_pylist(rows), folder / f"context_{ty}_{tx}.parquet")
    seen: list[list[ContextPoint]] = []
    monkeypatch.setattr(analysis, "analyse_trace", lambda *args: seen.append(args[3]))
    analysis.run_analysis(
        data=gpx_bytes(walk(loop_nodes())), filename="a.gpx", route_id=None,
        data_dir=data_dir, jobs_dir=tmp_path, loader_factory=_Recorder,
    )  # fmt: skip
    assert asked[-1]["neighbours"] is True
    assert sorted(point.kind for point in seen[0]) == ["stop", "traffic_signals"]

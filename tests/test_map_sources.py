"""Whose map is it: Overpass or a country's tiles, and which country's (made-up streets only)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import pyarrow as pa
import pyarrow.parquet as pq
import pytest

from garmin_routes import extract, rules
from garmin_routes.extract import (
    _ENRICHED_GRAPH_MEMORY_CACHE,
    _TILE_CACHE_VERSION,
    _WAYS_ARROW_SCHEMA,
    LoopMapLoader,
    _tile_set_cache_key,
)
from garmin_routes.models import Coordinate
from garmin_routes.osm import make_cache_key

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


def _write_tiles(data_dir: Path, slug: str, ways: list[dict[str, Any]]) -> Path:
    tile_dir = data_dir / "tiles" / slug
    tile_dir.mkdir(parents=True)
    pq.write_table(
        pa.Table.from_pylist(ways, schema=_WAYS_ARROW_SCHEMA), tile_dir / f"ways_{TY}_{TX}.parquet"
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

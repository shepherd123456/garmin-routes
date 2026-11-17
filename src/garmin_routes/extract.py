"""Local OSM extract (Geofabrik PBF / OSM XML) reader and map loader."""
from __future__ import annotations

import logging
import math
from collections import Counter
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import osmium
import osmnx as ox
import platformdirs
import requests
import shapely
from rich.progress import (
    BarColumn,
    DownloadColumn,
    Progress,
    TextColumn,
    TimeRemainingColumn,
    TransferSpeedColumn,
)

from garmin_routes.config import (
    GEOFABRIK_BASE_URL,
    GEOFABRIK_REGIONS,
    GREEN_TAGS,
    USER_AGENT,
    normalize_tag_values,
)
from garmin_routes.exceptions import OverpassError
from garmin_routes.geometry import haversine
from garmin_routes.models import Coordinate
from garmin_routes.osm import (
    OverpassClient,
    empty_green_gdf,
    enrich_graph_attributes,
    filter_polygon_gdf,
    get_cache_dir,
    load_green_geojson,
    make_cache_key,
    normalize_loaded_graph_types,
    save_green_geojson,
)

logger = logging.getLogger(__name__)

_NON_WALKABLE_HIGHWAYS = frozenset(
    {
        "motorway",
        "motorway_link",
        "trunk",
        "trunk_link",
        "bus_guideway",
        "raceway",
        "proposed",
        "construction",
        "abandoned",
        "razed",
    }
)
_FOOT_ALLOWED = frozenset({"yes", "designated", "permissive", "official", "destination"})
_GREEN_TAG_SETS: dict[str, frozenset[str]] = {
    k: frozenset(v) for k, v in GREEN_TAGS.items()
}


def get_data_dir(data_dir: Path | str | None = None) -> Path:
    """Return the platformdirs user data directory for downloaded OSM extracts."""
    if data_dir is not None:
        return Path(data_dir)
    return Path(platformdirs.user_data_dir("garmin-routes"))


def resolve_geofabrik_region(
    country_code: str | None,
    region_override: str | None = None,
) -> tuple[str, str]:
    """Resolve (geofabrik_region_path, approx_size) from region override or country code."""
    if region_override:
        cleaned = region_override.strip().strip("/")
        key = cleaned.lower()
        if key in GEOFABRIK_REGIONS:
            return GEOFABRIK_REGIONS[key]
        return cleaned, "unknown size"

    if country_code:
        key = country_code.strip().lower()
        if key in GEOFABRIK_REGIONS:
            return GEOFABRIK_REGIONS[key]

    supported = ", ".join(sorted(GEOFABRIK_REGIONS))
    raise ValueError(
        f"Cannot determine Geofabrik region for country_code={country_code!r}. "
        f"Built-in codes: {supported}. Pass --region (e.g. 'europe/france') or --osm-file."
    )


class GeofabrikDownloader:
    """Downloads and caches Geofabrik .osm.pbf extracts in the user data directory."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        base_url: str = GEOFABRIK_BASE_URL,
        user_agent: str = USER_AGENT,
    ) -> None:
        self._data_dir = get_data_dir(data_dir)
        self._base_url = base_url.rstrip("/")
        self._user_agent = user_agent

    def ensure_extract(
        self,
        region_path: str,
        approx_size: str = "",
        refresh: bool = False,
    ) -> Path:
        """Return path to the local .osm.pbf extract, downloading it once if needed."""
        slug = region_path.strip("/").replace("/", "_")
        target = self._data_dir / f"{slug}-latest.osm.pbf"
        if target.exists() and not refresh:
            logger.info("Using cached Geofabrik extract: %s", target)
            return target

        url = f"{self._base_url}/{region_path.strip('/')}-latest.osm.pbf"
        size_hint = f" ({approx_size})" if approx_size else ""
        logger.info("Downloading Geofabrik extract%s from %s ...", size_hint, url)

        self._data_dir.mkdir(parents=True, exist_ok=True)
        tmp_path = target.with_suffix(".pbf.part")

        with requests.get(
            url,
            stream=True,
            timeout=60,
            headers={"User-Agent": self._user_agent},
        ) as resp:
            resp.raise_for_status()
            total = int(resp.headers.get("Content-Length", 0)) or None
            with Progress(
                TextColumn("[bold blue]{task.description}"),
                BarColumn(),
                DownloadColumn(),
                TransferSpeedColumn(),
                TimeRemainingColumn(),
            ) as progress:
                task = progress.add_task(f"Downloading {slug}", total=total)
                with tmp_path.open("wb") as fh:
                    for chunk in resp.iter_content(chunk_size=1024 * 256):
                        if chunk:
                            fh.write(chunk)
                            progress.update(task, advance=len(chunk))

        tmp_path.replace(target)
        return target


def _is_walkable_way(tags: dict[str, str]) -> bool:
    hw = tags.get("highway", "").strip().lower()
    if not hw:
        return False
    foot = tags.get("foot", "").strip().lower()
    access = tags.get("access", "").strip().lower()
    if foot == "no" or (access == "no" and foot not in _FOOT_ALLOWED):
        return False
    if hw in _NON_WALKABLE_HIGHWAYS and foot not in _FOOT_ALLOWED:
        return False
    return True


def _is_green_tags(tags: dict[str, str]) -> bool:
    for key, allowed in _GREEN_TAG_SETS.items():
        val = tags.get(key)
        if val and any(token in allowed for token in normalize_tag_values(val)):
            return True
    return False


class _OsmExtractHandler(osmium.SimpleHandler):
    """Extracts walkable ways and green area polygons within a bounding box."""

    def __init__(
        self,
        min_lat: float,
        max_lat: float,
        min_lon: float,
        max_lon: float,
    ) -> None:
        super().__init__()
        self._min_lat = min_lat
        self._max_lat = max_lat
        self._min_lon = min_lon
        self._max_lon = max_lon
        self.ways: list[tuple[list[tuple[int, float, float]], dict[str, str]]] = []
        self.green_polys: list[shapely.Polygon] = []

    def _in_bbox(self, lon: float, lat: float) -> bool:
        return self._min_lon <= lon <= self._max_lon and self._min_lat <= lat <= self._max_lat

    def _ring_intersects_bbox(self, coords: list[tuple[float, float]]) -> bool:
        lons = [c[0] for c in coords]
        lats = [c[1] for c in coords]
        return not (
            max(lons) < self._min_lon
            or min(lons) > self._max_lon
            or max(lats) < self._min_lat
            or min(lats) > self._max_lat
        )

    def way(self, w: Any) -> None:
        tags = {t.k: t.v for t in w.tags}
        if not _is_walkable_way(tags):
            return
        nodes = [
            (int(n.ref), float(n.location.lon), float(n.location.lat))
            for n in w.nodes
            if n.location.valid()
        ]
        if len(nodes) < 2:
            return
        if any(self._in_bbox(lon, lat) for _, lon, lat in nodes):
            self.ways.append((nodes, tags))

    def area(self, a: Any) -> None:
        tags = {t.k: t.v for t in a.tags}
        if not _is_green_tags(tags):
            return
        for outer in a.outer_rings():
            outer_coords = [(float(n.lon), float(n.lat)) for n in outer]
            if len(outer_coords) < 4 or not self._ring_intersects_bbox(outer_coords):
                continue
            inners: list[list[tuple[float, float]]] = []
            for inner in a.inner_rings(outer):
                inner_coords = [(float(n.lon), float(n.lat)) for n in inner]
                if len(inner_coords) >= 4:
                    inners.append(inner_coords)
            poly = shapely.Polygon(outer_coords, inners)
            if not poly.is_valid:
                poly = shapely.make_valid(poly)
            if isinstance(poly, shapely.Polygon) and not poly.is_empty:
                self.green_polys.append(poly)
            elif isinstance(poly, shapely.MultiPolygon):
                self.green_polys.extend(
                    p for p in poly.geoms if isinstance(p, shapely.Polygon) and not p.is_empty
                )


class OsmExtractReader:
    """Builds a walkable MultiDiGraph and green polygon GeoDataFrame from a local OSM file."""

    def load(
        self,
        osm_path: Path | str,
        center: Coordinate,
        radius_m: int,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        """Cut out the area within radius_m of center from osm_path."""
        path = Path(osm_path)
        if not path.exists():
            raise FileNotFoundError(f"OSM extract not found: {path}")

        pad_m = radius_m * 1.05
        dlat = pad_m / 111_320.0
        dlon = pad_m / (111_320.0 * max(0.01, math.cos(math.radians(center.lat))))

        handler = _OsmExtractHandler(
            min_lat=center.lat - dlat,
            max_lat=center.lat + dlat,
            min_lon=center.lon - dlon,
            max_lon=center.lon + dlon,
        )
        handler.apply_file(str(path), locations=True)

        node_counts: Counter[int] = Counter()
        for nodes, _ in handler.ways:
            node_counts[nodes[0][0]] += 2
            node_counts[nodes[-1][0]] += 2
            for nid, _, _ in nodes[1:-1]:
                node_counts[nid] += 1

        graph = nx.MultiDiGraph(crs="epsg:4326")
        keep_keys = ("highway", "surface", "tracktype", "smoothness", "sac_scale", "footway", "sidewalk", "name")

        for nodes, tags in handler.ways:
            split_indices = [0]
            for idx in range(1, len(nodes) - 1):
                if node_counts[nodes[idx][0]] > 1:
                    split_indices.append(idx)
            split_indices.append(len(nodes) - 1)

            edge_attrs = {k: tags[k] for k in keep_keys if k in tags}

            for i0, i1 in zip(split_indices, split_indices[1:]):
                seg = nodes[i0 : i1 + 1]
                u_id, u_lon, u_lat = seg[0]
                v_id, v_lon, v_lat = seg[-1]
                if u_id == v_id and len(seg) < 3:
                    continue

                seg_coords = [Coordinate(lat=lat, lon=lon) for _, lon, lat in seg]
                if (
                    haversine(center, seg_coords[0]) > pad_m
                    and haversine(center, seg_coords[-1]) > pad_m
                ):
                    continue

                length_m = sum(haversine(a, b) for a, b in zip(seg_coords, seg_coords[1:]))
                geom_fwd = shapely.LineString([(lon, lat) for _, lon, lat in seg])
                geom_rev = shapely.LineString([(lon, lat) for _, lon, lat in reversed(seg)])

                graph.add_node(u_id, x=u_lon, y=u_lat)
                graph.add_node(v_id, x=v_lon, y=v_lat)
                graph.add_edge(u_id, v_id, length=length_m, geometry=geom_fwd, **edge_attrs)
                graph.add_edge(v_id, u_id, length=length_m, geometry=geom_rev, **edge_attrs)

        if handler.green_polys:
            green_gdf = filter_polygon_gdf(
                gpd.GeoDataFrame({"geometry": handler.green_polys}, geometry="geometry", crs="EPSG:4326")
            )
        else:
            green_gdf = empty_green_gdf()

        return graph, green_gdf


class LoopMapLoader:
    """Loads walkable graph and green areas using cache, local OSM extract, or Overpass."""

    def __init__(
        self,
        overpass_client: OverpassClient | None = None,
        downloader: GeofabrikDownloader | None = None,
        extract_reader: OsmExtractReader | None = None,
        cache_dir: Path | str | None = None,
    ) -> None:
        self._overpass = overpass_client or OverpassClient()
        self._downloader = downloader or GeofabrikDownloader()
        self._extract_reader = extract_reader or OsmExtractReader()
        self._cache_dir = get_cache_dir(cache_dir)

    def load(
        self,
        center: Coordinate,
        radius_m: int,
        source: str = "auto",
        osm_file: Path | str | None = None,
        country_code: str | None = None,
        region: str | None = None,
        refresh_data: bool = False,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        """Load and enrich graph + green areas according to the selected source strategy."""
        key = make_cache_key(center, radius_m)
        graph_cache = self._cache_dir / f"{key}.graphml"
        green_cache = self._cache_dir / f"{key}_green.geojson"

        if source == "auto" and not refresh_data and graph_cache.exists() and green_cache.exists():
            logger.info("Loading cached map: %s", graph_cache)
            graph = normalize_loaded_graph_types(ox.load_graphml(graph_cache))
            green_gdf = load_green_geojson(green_cache)
            if graph.number_of_edges() > 0:
                sample_edge = next(iter(graph.edges(data=True)))[2]
                if "green_share" not in sample_edge or "unpaved" not in sample_edge:
                    enrich_graph_attributes(graph, green_gdf)
            return graph, green_gdf

        graph: nx.MultiDiGraph | None = None
        green_gdf: gpd.GeoDataFrame | None = None

        if source in ("auto", "extract"):
            extract_path: Path | None = Path(osm_file) if osm_file else None
            if extract_path is None:
                try:
                    reg_path, approx_size = resolve_geofabrik_region(country_code, region)
                    extract_path = self._downloader.ensure_extract(
                        reg_path,
                        approx_size=approx_size,
                        refresh=refresh_data,
                    )
                except Exception as exc:  # noqa: BLE001
                    if source == "extract":
                        raise OverpassError(f"Local extract failed: {exc}") from exc
                    logger.info("Skipping local extract (%s); falling back to Overpass.", exc)

            if extract_path is not None:
                logger.info("Building graph and green areas from local extract: %s", extract_path)
                graph, green_gdf = self._extract_reader.load(extract_path, center, radius_m)

        if graph is None:
            if source == "extract":
                raise OverpassError("No local OSM extract available for --source extract.")
            logger.info("Fetching walkable network and green areas via Overpass (radius %d m)...", radius_m)
            graph = self._overpass.fetch_walkable_graph(center, radius_m)
            green_gdf = self._overpass.fetch_green_areas(center, radius_m)

        assert green_gdf is not None
        enrich_graph_attributes(graph, green_gdf)

        self._cache_dir.mkdir(parents=True, exist_ok=True)
        ox.save_graphml(graph, filepath=graph_cache)
        save_green_geojson(green_gdf, green_cache)
        return graph, green_gdf

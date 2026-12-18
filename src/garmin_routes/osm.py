"""OpenStreetMap Overpass loader, green-area enrichment, and GraphML caching."""
from __future__ import annotations

import json
import logging
import re
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

import geopandas as gpd
import networkx as nx
import osmnx as ox
import platformdirs
import requests
import shapely
from tenacity import Retrying, retry_if_exception, stop_after_attempt, wait_exponential

from garmin_routes.config import (
    EXTRA_WAY_TAGS,
    GREEN_TAGS,
    OVERPASS_ENDPOINTS,
    UNPAVED_SURFACES,
    USER_AGENT,
    is_soft_surface,
    normalize_tag_values,
    resolve_edge_width,
)
from garmin_routes.exceptions import OverpassError
from garmin_routes.models import Coordinate

logger = logging.getLogger(__name__)

ENRICHMENT_VERSION = 4  # Bump whenever enrich_graph_attributes or graph building changes.

_RETRYABLE_STATUS_CODES = frozenset({429, 502, 503, 504})
_STATUS_CODE_RE = re.compile(r"\b(429|502|503|504)\b")


def ensure_useful_way_tags() -> None:
    """Ensure extra surface and trail tags are preserved by OSMnx."""
    existing = list(ox.settings.useful_tags_way)
    for tag in EXTRA_WAY_TAGS:
        if tag not in existing:
            existing.append(tag)
    ox.settings.useful_tags_way = existing


def normalize_overpass_url(endpoint: str) -> str:
    """Convert an Overpass interpreter URL into the base URL osmnx.settings.overpass_url expects."""
    cleaned = endpoint.strip().rstrip("/")
    if cleaned.endswith("/interpreter"):
        cleaned = cleaned[: -len("/interpreter")].rstrip("/")
    return cleaned


def _is_retryable_error(exc: BaseException) -> bool:
    """Return True only for HTTP 429/502/503/504; never retry timeouts on the same host."""
    seen: set[int] = set()
    current: BaseException | None = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, (requests.exceptions.Timeout, TimeoutError)):
            return False
        current = current.__cause__ or current.__context__

    seen.clear()
    current = exc
    while current is not None and id(current) not in seen:
        seen.add(id(current))
        if isinstance(current, requests.exceptions.HTTPError) and current.response is not None:
            if current.response.status_code in _RETRYABLE_STATUS_CODES:
                return True
        status_code = getattr(current, "status_code", None)
        if status_code in _RETRYABLE_STATUS_CODES:
            return True
        if _STATUS_CODE_RE.search(str(current)):
            return True
        current = current.__cause__ or current.__context__
    return False


def _short_error_line(exc: BaseException) -> str:
    first_line = str(exc).strip().splitlines()[0] if str(exc).strip() else ""
    if len(first_line) > 120:
        first_line = first_line[:117] + "..."
    return f"{type(exc).__name__}: {first_line}" if first_line else type(exc).__name__


class OverpassClient:
    """Downloads walkable networks and green areas via OSMnx with retries and host fallback."""

    def __init__(
        self,
        endpoints: Sequence[str] = OVERPASS_ENDPOINTS,
        user_agent: str = USER_AGENT,
        timeout_s: int = 90,
        max_attempts: int = 2,
        backoff_min_s: float = 1.0,
        backoff_max_s: float = 8.0,
    ) -> None:
        self._endpoints = tuple(endpoints)
        self._user_agent = user_agent
        self._timeout_s = int(timeout_s)
        self._max_attempts = max_attempts
        self._backoff_min_s = backoff_min_s
        self._backoff_max_s = backoff_max_s

    def _run_with_fallback(self, fn: Any, *args: Any, **kwargs: Any) -> Any:
        if not self._endpoints:
            raise OverpassError("No Overpass endpoints configured.")

        ensure_useful_way_tags()
        prev_url = ox.settings.overpass_url
        prev_timeout = ox.settings.requests_timeout
        prev_user_agent = ox.settings.http_user_agent
        has_rate_limit = hasattr(ox.settings, "overpass_rate_limit")
        prev_rate_limit = getattr(ox.settings, "overpass_rate_limit", None)

        last_exc: Exception | None = None
        host_errors: list[str] = []

        try:
            ox.settings.requests_timeout = int(self._timeout_s)
            ox.settings.http_user_agent = self._user_agent
            if has_rate_limit:
                ox.settings.overpass_rate_limit = False

            for endpoint in self._endpoints:
                ox.settings.overpass_url = normalize_overpass_url(endpoint)
                retryer = Retrying(
                    retry=retry_if_exception(_is_retryable_error),
                    wait=wait_exponential(
                        multiplier=1,
                        min=self._backoff_min_s,
                        max=self._backoff_max_s,
                    ),
                    stop=stop_after_attempt(self._max_attempts),
                    reraise=True,
                )
                try:
                    return retryer(fn, *args, **kwargs)
                except Exception as exc:  # noqa: BLE001
                    last_exc = exc
                    short = _short_error_line(exc)
                    host_errors.append(f"{endpoint} -> {short}")
                    logger.warning("Overpass %s failed: %s", endpoint, short)
        finally:
            ox.settings.overpass_url = prev_url
            ox.settings.requests_timeout = prev_timeout
            ox.settings.http_user_agent = prev_user_agent
            if has_rate_limit:
                ox.settings.overpass_rate_limit = prev_rate_limit

        raise OverpassError(
            "All Overpass endpoints failed:\n" + "\n".join(host_errors)
        ) from last_exc

    def fetch_walkable_graph(
        self,
        center: Coordinate,
        radius_m: int,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> nx.MultiDiGraph:
        """Download a walkable OSMnx MultiDiGraph around center within radius_m meters."""
        if progress_cb is not None:
            progress_cb(
                "graph",
                0.0,
                f"Overpass fallback: fetching walkable network (radius {radius_m} m)...",
            )
        graph = self._run_with_fallback(
            ox.graph_from_point,
            (center.lat, center.lon),
            dist=radius_m,
            network_type="walk",
        )
        if progress_cb is not None:
            progress_cb("graph", 0.5, "Overpass fallback: walkable network downloaded")
        return graph

    def fetch_green_areas(
        self,
        center: Coordinate,
        radius_m: int,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> gpd.GeoDataFrame:
        """Download green-area polygons around center within radius_m meters."""
        if progress_cb is not None:
            progress_cb("graph", 0.55, "Overpass fallback: fetching green-area polygons...")
        try:
            gdf = self._run_with_fallback(
                ox.features_from_point,
                (center.lat, center.lon),
                tags=GREEN_TAGS,
                dist=radius_m,
            )
        except OverpassError:
            raise
        except Exception as exc:  # noqa: BLE001
            logger.warning("Failed to fetch green areas, continuing without polygons: %s", exc)
            return empty_green_gdf()
        if progress_cb is not None:
            progress_cb("graph", 0.75, "Overpass fallback: green-area polygons downloaded")
        return filter_polygon_gdf(gdf)


def empty_green_gdf() -> gpd.GeoDataFrame:
    """Return an empty GeoDataFrame in EPSG:4326 for green polygons."""
    return gpd.GeoDataFrame({"geometry": []}, geometry="geometry", crs="EPSG:4326")


def filter_polygon_gdf(gdf: gpd.GeoDataFrame | None) -> gpd.GeoDataFrame:
    """Keep only valid Polygon/MultiPolygon features in EPSG:4326."""
    if gdf is None or len(gdf) == 0:
        return empty_green_gdf()

    work = gdf
    if work.crs is None:
        work = work.set_crs("EPSG:4326")
    elif str(work.crs).upper() != "EPSG:4326":
        work = work.to_crs("EPSG:4326")

    polys = work[work.geometry.notna() & work.geometry.geom_type.isin(["Polygon", "MultiPolygon"])]
    if len(polys) == 0:
        return empty_green_gdf()

    geoms = [
        geom if geom.is_valid else shapely.make_valid(geom)
        for geom in polys.geometry
    ]
    geoms = [g for g in geoms if g is not None and not g.is_empty]
    if not geoms:
        return empty_green_gdf()
    return gpd.GeoDataFrame({"geometry": geoms}, geometry="geometry", crs="EPSG:4326")


def is_unpaved_edge(edge_data: dict[str, Any]) -> bool:
    """Return True if an edge has an unpaved surface or is a path/track."""
    surfaces = normalize_tag_values(edge_data.get("surface"))
    if any(surface in UNPAVED_SURFACES for surface in surfaces):
        return True
    highways = normalize_tag_values(edge_data.get("highway"))
    return any(hw in {"path", "track"} for hw in highways)


def annotate_edge_width(data: dict[str, Any]) -> None:
    """Set width_m, width_source ("tag", "est_width" or "estimate") and soft_surface on an edge."""
    width_m, source = resolve_edge_width(data)
    data["width_m"] = float(width_m)
    data["width_source"] = source
    data["soft_surface"] = is_soft_surface(data)


def _edge_linestring(
    graph: nx.MultiDiGraph | nx.Graph, u: int, v: int, data: dict[str, Any]
) -> shapely.LineString:
    geom = data.get("geometry")
    if geom is not None and isinstance(geom, shapely.LineString) and len(geom.coords) >= 2:
        return geom
    u_data = graph.nodes[u]
    v_data = graph.nodes[v]
    return shapely.LineString(
        [(float(u_data["x"]), float(u_data["y"])), (float(v_data["x"]), float(v_data["y"]))]
    )


def enrich_graph_attributes(
    graph: nx.MultiDiGraph | nx.Graph,
    green_gdf: gpd.GeoDataFrame | None = None,
    progress_cb: Callable[[str, float, str], None] | None = None,
) -> None:
    """Populate 'unpaved', 'green_share', 'width_m', 'width_source' and 'soft_surface' on edges."""
    t0 = time.perf_counter()
    if "crs" not in graph.graph:
        graph.graph["crs"] = "epsg:4326"
    if progress_cb is not None:
        progress_cb("graph", 0.75, "Enriching graph with surface and green coverage...")

    edge_records: list[tuple[dict[str, Any], shapely.LineString]] = []
    if graph.is_multigraph():
        for u, v, _, data in graph.edges(keys=True, data=True):
            data["unpaved"] = is_unpaved_edge(data)
            annotate_edge_width(data)
            edge_records.append((data, _edge_linestring(graph, u, v, data)))
    else:
        for u, v, data in graph.edges(data=True):
            data["unpaved"] = is_unpaved_edge(data)
            annotate_edge_width(data)
            edge_records.append((data, _edge_linestring(graph, u, v, data)))

    if not edge_records:
        elapsed = time.perf_counter() - t0
        logger.info("Surface and green enrichment (0 edges) in %.2fs", elapsed)
        if progress_cb is not None:
            progress_cb("graph", 1.0, f"Surface & green enrichment: {elapsed:.1f}s")
        return

    filtered_green = filter_polygon_gdf(green_gdf)
    if len(filtered_green) == 0:
        for data, _ in edge_records:
            data["green_share"] = 0.0
        elapsed = time.perf_counter() - t0
        logger.info("Surface and green enrichment (%d edges) in %.2fs", len(edge_records), elapsed)
        if progress_cb is not None:
            progress_cb("graph", 1.0, f"Surface & green enrichment: {elapsed:.1f}s")
        return

    edges_gdf = gpd.GeoDataFrame(
        {"geometry": [geom for _, geom in edge_records]},
        geometry="geometry",
        crs="EPSG:4326",
    )
    utm_crs = edges_gdf.estimate_utm_crs()
    edges_proj = edges_gdf.to_crs(utm_crs)
    green_proj = filtered_green.to_crs(utm_crs)

    green_geoms = green_proj.geometry.to_numpy()
    sindex = green_proj.sindex

    total_edges = len(edge_records)
    report_step = max(1, total_edges // 5)
    for idx, ((data, _), edge_geom) in enumerate(
        zip(edge_records, edges_proj.geometry, strict=False)
    ):
        edge_len = edge_geom.length
        if edge_len <= 0.0:
            data["green_share"] = 0.0
        else:
            candidates = sindex.query(edge_geom, predicate="intersects")
            if len(candidates) == 0:
                data["green_share"] = 0.0
            else:
                local_union = shapely.unary_union(green_geoms[candidates])
                inter_len = edge_geom.intersection(local_union).length
                data["green_share"] = float(min(1.0, max(0.0, inter_len / edge_len)))
        if progress_cb is not None and (idx + 1) % report_step == 0:
            frac = 0.75 + 0.25 * ((idx + 1) / total_edges)
            progress_cb("graph", frac, "Enriching graph with green coverage...")

    elapsed = time.perf_counter() - t0
    logger.info("Surface and green enrichment (%d edges) in %.2fs", total_edges, elapsed)
    if progress_cb is not None:
        progress_cb("graph", 1.0, f"Surface & green enrichment: {elapsed:.1f}s")


def normalize_loaded_graph_types(graph: nx.MultiDiGraph) -> nx.MultiDiGraph:
    """Normalize loaded GraphML edge attribute types (green_share, unpaved, width, length)."""
    for _, _, _, data in graph.edges(keys=True, data=True):
        if "green_share" in data:
            try:
                data["green_share"] = float(data["green_share"])
            except (TypeError, ValueError):
                data["green_share"] = 0.0
        if "unpaved" in data:
            raw = data["unpaved"]
            data["unpaved"] = raw if isinstance(raw, bool) else str(raw).strip().lower() == "true"
        if "soft_surface" in data:
            raw = data["soft_surface"]
            data["soft_surface"] = (
                raw if isinstance(raw, bool) else str(raw).strip().lower() == "true"
            )
        if "width_m" in data:
            try:
                data["width_m"] = float(data["width_m"])
            except (TypeError, ValueError):
                data.pop("width_m", None)
                data.pop("width_source", None)
        if "length" in data:
            data["length"] = float(data["length"])
    return graph


def get_cache_dir(cache_dir: Path | str | None = None) -> Path:
    """Return the platformdirs user cache directory for garmin-routes."""
    if cache_dir is not None:
        return Path(cache_dir)
    return Path(platformdirs.user_cache_dir("garmin-routes"))


def make_cache_key(center: Coordinate, radius_m: int) -> str:
    """Build a deterministic cache key from rounded start coordinates and radius."""
    lat = round(center.lat, 4) + 0.0
    lon = round(center.lon, 4) + 0.0
    return f"map_{lat:.4f}_{lon:.4f}_{int(radius_m)}"


def save_green_geojson(green_gdf: gpd.GeoDataFrame, path: Path) -> Path:
    """Persist green polygon GeoDataFrame as GeoJSON without external driver dependencies."""
    path.parent.mkdir(parents=True, exist_ok=True)
    cleaned = filter_polygon_gdf(green_gdf)
    path.write_text(cleaned.to_json(), encoding="utf-8")
    return path


def load_green_geojson(path: Path) -> gpd.GeoDataFrame:
    """Load green polygon GeoDataFrame from a cached GeoJSON file."""
    payload = json.loads(path.read_text(encoding="utf-8"))
    features = payload.get("features") or []
    if not features:
        return empty_green_gdf()
    gdf = gpd.GeoDataFrame.from_features(features, crs="EPSG:4326")
    return filter_polygon_gdf(gdf)


class OsmGraphLoader:
    """Loads walkable OSMnx graphs with local GraphML caching."""

    def __init__(self, client: OverpassClient | None = None) -> None:
        self._client = client or OverpassClient()

    def load(
        self,
        center: Coordinate,
        radius_m: int,
        cache_path: Path | str | None = None,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> nx.MultiDiGraph:
        """Load the street graph from GraphML cache or fetch it via Overpass."""
        cache = Path(cache_path) if cache_path else None
        if cache and cache.exists():
            logger.info("Nacitam mapu z cache: %s", cache)
            if progress_cb is not None:
                progress_cb("graph", 1.0, "Loaded cached map")
            return ox.load_graphml(cache)

        logger.info("Stahuji pesi sit (okruh %d m), muze trvat az minutu...", radius_m)
        graph = (
            self._client.fetch_walkable_graph(center, radius_m, progress_cb=progress_cb)
            if progress_cb is not None
            else self._client.fetch_walkable_graph(center, radius_m)
        )
        if cache:
            cache.parent.mkdir(parents=True, exist_ok=True)
            ox.save_graphml(graph, filepath=cache)
        return graph

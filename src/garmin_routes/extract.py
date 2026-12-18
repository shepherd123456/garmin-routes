"""Local OSM extract (Geofabrik PBF / OSM XML) reader, tile cache, and map loader."""
from __future__ import annotations

import hashlib
import itertools
import json
import logging
import math
import pickle
import threading
import time
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Collection, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import geopandas as gpd
import networkx as nx
import osmium
import osmnx as ox
import platformdirs
import pyarrow as pa
import pyarrow.parquet as pq
import requests
import shapely
from rich.console import Console
from rich.progress import (
    BarColumn,
    DownloadColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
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
from garmin_routes.naming import Landmark
from garmin_routes.osm import (
    ENRICHMENT_VERSION,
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

TILE_DEG = 0.25
_TILE_CACHE_VERSION = 5  # v2: width tags; v3: context points; v4: named landmarks;
# v5: access and level tags, closed areas, locked barriers.
_WAY_BUFFER_LIMIT = 100_000
_GREEN_BUFFER_LIMIT = 40_000
_ENRICHED_GRAPH_MEMORY_MAX = 2
_ENRICHED_GRAPH_CACHE_LOCK = threading.Lock()
_ENRICHED_GRAPH_MEMORY_CACHE: OrderedDict[
    tuple[str, tuple[tuple[int, int], ...], int],
    tuple[int | None, nx.MultiDiGraph, gpd.GeoDataFrame],
] = OrderedDict()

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
# A way, area or barrier with one of these access values is closed to a runner unless foot says
# otherwise (customers and destination stay open: shops, car parks and the like).
_ACCESS_CLOSED = frozenset({"no", "private", "permit", "delivery", "military"})
_FOOT_CLOSED = frozenset({"no", "private"})
# Ways that join levels on purpose: they may meet a bridge or a tunnel anywhere along it.
_LEVEL_CONNECTORS = frozenset({"steps", "elevator"})
_CLOSED_TOURISM = frozenset({"zoo", "theme_park", "aquarium"})
_CLOSED_LEISURE = frozenset({"water_park"})
_CLOSED_LANDUSE = frozenset({"military"})
# Areas that may carry access=private or fee=yes without being anything a runner would cross
# into by mistake (a gated housing estate, a paid car park).
_OPEN_DESPITE_ACCESS_LANDUSE = frozenset({"residential"})
_OPEN_DESPITE_ACCESS_AMENITY = frozenset({"parking", "parking_space", "bicycle_parking"})
_CLOSED_AREA_KEYS: tuple[str, ...] = ("tourism", "leisure", "landuse", "fee", "access")
_GREEN_TAG_SETS: dict[str, frozenset[str]] = {
    k: frozenset(v) for k, v in GREEN_TAGS.items()
}
_KEEP_WAY_KEYS: tuple[str, ...] = (
    "highway",
    "surface",
    "tracktype",
    "smoothness",
    "sac_scale",
    "footway",
    "sidewalk",
    "name",
    "width",
    "est_width",
    "access",
    "foot",
    "fee",
    "bridge",
    "tunnel",
    "layer",
)

_WAYS_ARROW_SCHEMA = pa.schema(
    [
        pa.field("way_id", pa.int64()),
        pa.field("node_ids", pa.list_(pa.int64())),
        pa.field("lons", pa.list_(pa.float64())),
        pa.field("lats", pa.list_(pa.float64())),
        pa.field("highway", pa.string()),
        pa.field("surface", pa.string()),
        pa.field("tracktype", pa.string()),
        pa.field("smoothness", pa.string()),
        pa.field("sac_scale", pa.string()),
        pa.field("footway", pa.string()),
        pa.field("sidewalk", pa.string()),
        pa.field("name", pa.string()),
        pa.field("width", pa.string()),
        pa.field("est_width", pa.string()),
        pa.field("access", pa.string()),
        pa.field("foot", pa.string()),
        pa.field("fee", pa.string()),
        pa.field("bridge", pa.string()),
        pa.field("tunnel", pa.string()),
        pa.field("layer", pa.string()),
    ]
)
_NODE_ID_SCHEMA = pa.schema([pa.field("node_id", pa.int64())])
_CLOSED_SCHEMA = pa.schema([pa.field("poly_id", pa.int64()), pa.field("wkb", pa.binary())])

_GREEN_PARTS_SCHEMA = pa.schema(
    [
        pa.field("poly_id", pa.int64()),
        pa.field("wkb", pa.binary()),
    ]
)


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
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> Path:
        """Return path to the local .osm.pbf extract, downloading it once if needed."""
        slug = region_path.strip("/").replace("/", "_")
        target = self._data_dir / f"{slug}-latest.osm.pbf"
        if target.exists() and not refresh:
            logger.info("Using cached Geofabrik extract: %s", target)
            if progress_cb is not None:
                progress_cb("data_download", 1.0, f"Using cached extract {target.name}")
            return target

        url = f"{self._base_url}/{region_path.strip('/')}-latest.osm.pbf"
        size_hint = f" ({approx_size})" if approx_size else ""
        logger.info("Downloading Geofabrik extract%s from %s ...", size_hint, url)
        if progress_cb is not None:
            progress_cb(
                "data_download",
                0.0,
                f"Downloading {slug}{size_hint} "
                "(first use of a country builds the cache, ~20 min once)...",
            )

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
            downloaded = 0
            last_reported = 0.0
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
                            downloaded += len(chunk)
                            progress.update(task, advance=len(chunk))
                            if progress_cb is not None and total:
                                frac = min(1.0, downloaded / total)
                                if frac - last_reported >= 0.05:
                                    last_reported = frac
                                    progress_cb(
                                        "data_download",
                                        frac,
                                        f"Downloading {slug}{size_hint} ({frac * 100:.0f}%)...",
                                    )

        tmp_path.replace(target)
        if progress_cb is not None:
            progress_cb("data_download", 1.0, f"Downloaded {slug}")
        return target


def _tag(tags: dict[str, str], key: str) -> str:
    return str(tags.get(key) or "").strip().lower()


def _is_closed_to_foot(tags: dict[str, str]) -> bool:
    """True for a way or barrier a runner may not pass: private, no entry, or paid entry."""
    foot = _tag(tags, "foot")
    if foot in _FOOT_CLOSED:
        return True
    if foot in _FOOT_ALLOWED:
        return False
    return _tag(tags, "access") in _ACCESS_CLOSED or _tag(tags, "fee") == "yes"


def _is_walkable_way(tags: dict[str, str]) -> bool:
    hw = _tag(tags, "highway")
    if not hw:
        return False
    if _is_closed_to_foot(tags):
        return False
    if hw in _NON_WALKABLE_HIGHWAYS and _tag(tags, "foot") not in _FOOT_ALLOWED:
        return False
    return True


def _is_open_through_closed_area(tags: dict[str, str]) -> bool:
    """A way explicitly open to the public, e.g. a footpath crossing a paid area."""
    return _tag(tags, "foot") in ("yes", "designated", "permissive") or _tag(
        tags, "access"
    ) in ("yes", "permissive")


def _is_closed_area(tags: dict[str, str]) -> bool:
    """A zoo, theme park, water park, military area, or any area with paid or private entry."""
    if _tag(tags, "tourism") in _CLOSED_TOURISM:
        return True
    if _tag(tags, "leisure") in _CLOSED_LEISURE or _tag(tags, "landuse") in _CLOSED_LANDUSE:
        return True
    if not (_tag(tags, "fee") == "yes" or _tag(tags, "access") in _ACCESS_CLOSED):
        return False
    if _tag(tags, "foot") in _FOOT_ALLOWED:
        return False
    if _tag(tags, "landuse") in _OPEN_DESPITE_ACCESS_LANDUSE:
        return False
    if _tag(tags, "amenity") in _OPEN_DESPITE_ACCESS_AMENITY or tags.get("parking"):
        return False
    return not tags.get("building")


def _is_locked_barrier(tags: dict[str, str]) -> bool:
    """A gate or other barrier node closed to runners (private, locked or paid)."""
    if not tags.get("barrier"):
        return False
    if _tag(tags, "locked") == "yes" and _tag(tags, "foot") not in _FOOT_ALLOWED:
        return True
    return _is_closed_to_foot(tags)


def _way_level(tags: dict[str, str]) -> int:
    """Vertical level of a way: its layer, else 1 on a bridge, -1 in a tunnel, 0 on the ground."""
    layer = _tag(tags, "layer")
    try:
        return int(float(layer.replace(",", "."))) if layer else _default_level(tags)
    except ValueError:
        return _default_level(tags)


def _default_level(tags: dict[str, str]) -> int:
    if _tag(tags, "bridge") not in ("", "no"):
        return 1
    if _tag(tags, "tunnel") not in ("", "no"):
        return -1
    return 0


def _is_bridge_or_tunnel(tags: dict[str, str]) -> bool:
    return _tag(tags, "bridge") not in ("", "no") or _tag(tags, "tunnel") not in ("", "no")


def _is_green_tags(tags: dict[str, str]) -> bool:
    for key, allowed in _GREEN_TAG_SETS.items():
        val = tags.get(key)
        if val and any(token in allowed for token in normalize_tag_values(val)):
            return True
    return False


class ContextPoint(NamedTuple):
    """An OSM node that explains why a runner stops there (signals, crossing, level crossing)."""

    lat: float
    lon: float
    kind: str  # traffic_signals, crossing, level_crossing or stop


_CONTEXT_SCHEMA = pa.schema(
    [
        pa.field("node_id", pa.int64()),
        pa.field("lon", pa.float64()),
        pa.field("lat", pa.float64()),
        pa.field("kind", pa.string()),
    ]
)


def _context_kind(tags: dict[str, str]) -> str | None:
    """Classify an OSM node by the tags that matter for stops; None if it is irrelevant."""
    highway, railway, crossing = tags.get("highway"), tags.get("railway"), tags.get("crossing")
    if railway in ("level_crossing", "crossing"):
        return "level_crossing"
    if highway == "traffic_signals" or crossing == "traffic_signals":
        return "traffic_signals"
    if highway == "stop":
        return "stop"
    if highway == "crossing" or crossing is not None:
        return "crossing"
    return None


def context_points_from_graph(graph: nx.MultiDiGraph | nx.Graph) -> list[ContextPoint]:
    """Collect context points from node attributes (graphs that came from Overpass/osmnx)."""
    points: list[ContextPoint] = []
    for _, data in graph.nodes(data=True):
        kind = _context_kind(
            {k: str(data[k]) for k in ("highway", "railway", "crossing") if data.get(k) is not None}
        )
        if kind is not None and "x" in data and "y" in data:
            points.append(ContextPoint(lat=float(data["y"]), lon=float(data["x"]), kind=kind))
    return points


_LANDMARK_TAG_KEYS: tuple[str, ...] = (
    "wikidata",
    "wikipedia",
    "tourism",
    "historic",
    "leisure",
    "natural",
    "waterway",
    "place",
)

_AREA_LANDMARK_KEYS: tuple[str, ...] = ("tourism", "historic", "place")

_HISTORIC_LANDMARKS = frozenset(
    {"castle", "monument", "memorial", "ruins", "fort", "manor", "citadel", "church"}
)
_ATTRACTIONS = frozenset(
    {"viewpoint", "attraction", "artwork", "picnic_site", "zoo", "theme_park", "museum"}
)
_PLACE_POINTS = frozenset({"suburb", "neighbourhood", "quarter", "town", "village", "hamlet"})

_LANDMARK_SCHEMA = pa.schema(
    [
        pa.field("lm_id", pa.int64()),
        pa.field("kind", pa.string()),
        pa.field("category", pa.string()),
        pa.field("name", pa.string()),
        pa.field("name_cs", pa.string()),
        *(pa.field(k, pa.string()) for k in _LANDMARK_TAG_KEYS),
        pa.field("wkb", pa.binary()),
    ]
)


def _landmark_category(tags: dict[str, str], kind: str) -> str | None:
    """Classify a tagged OSM feature into a landmark category, or None if it doesn't qualify."""
    leisure = tags.get("leisure")
    landuse = tags.get("landuse")
    natural = tags.get("natural")
    waterway = tags.get("waterway")
    tourism = tags.get("tourism")
    historic = tags.get("historic")
    place = tags.get("place")

    if kind == "line":
        if waterway in ("river", "canal"):
            return "river"
        return None

    if leisure == "park" or landuse == "forest" or natural == "wood":
        return "forest" if (landuse == "forest" or natural == "wood") else "park"
    if natural == "water" or tags.get("water") or leisure == "swimming_area":
        return "water"
    if natural == "peak":
        return "peak"
    if tags.get("highway") == "pedestrian" and tags.get("area") == "yes":
        return "square"
    if place in ("square",):
        return "square"
    if historic in _HISTORIC_LANDMARKS or (historic and historic not in ("", None)):
        return "historic"
    if tourism in _ATTRACTIONS or (tourism and tourism not in ("", None)):
        return "attraction"
    if place in _PLACE_POINTS:
        return "place"
    return None


def _bbox_yx(geom: Any) -> tuple[float, float, float, float]:
    minx, miny, maxx, maxy = geom.bounds
    return miny, maxy, minx, maxx


def _landmark_row(
    lm_id: int, kind: str, category: str, tags: dict[str, str], geom: Any
) -> dict[str, Any]:
    name = tags.get("name") or tags.get("name:cs") or ""
    row: dict[str, Any] = {
        "lm_id": lm_id,
        "kind": kind,
        "category": category,
        "name": name,
        "name_cs": tags.get("name:cs"),
        "wkb": shapely.to_wkb(geom),
    }
    for key in _LANDMARK_TAG_KEYS:
        row[key] = tags.get(key)
    return row


def _tile_indices(lat: float, lon: float, tile_deg: float = TILE_DEG) -> tuple[int, int]:
    return math.floor(lat / tile_deg), math.floor(lon / tile_deg)


def _tiles_for_bbox(
    min_lat: float,
    max_lat: float,
    min_lon: float,
    max_lon: float,
    tile_deg: float = TILE_DEG,
) -> list[tuple[int, int]]:
    ty0, tx0 = _tile_indices(min_lat, min_lon, tile_deg)
    ty1, tx1 = _tile_indices(max_lat, max_lon, tile_deg)
    return [(ty, tx) for ty in range(ty0, ty1 + 1) for tx in range(tx0, tx1 + 1)]


def _extract_area_polygons(area_obj: Any) -> list[shapely.Polygon]:
    polys: list[shapely.Polygon] = []
    for outer in area_obj.outer_rings():
        outer_coords = [(float(n.lon), float(n.lat)) for n in outer]
        if len(outer_coords) < 4:
            continue
        inners: list[list[tuple[float, float]]] = []
        for inner in area_obj.inner_rings(outer):
            inner_coords = [(float(n.lon), float(n.lat)) for n in inner]
            if len(inner_coords) >= 4:
                inners.append(inner_coords)
        poly = shapely.Polygon(outer_coords, inners)
        if not poly.is_valid:
            poly = shapely.make_valid(poly)
        if isinstance(poly, shapely.Polygon) and not poly.is_empty:
            polys.append(poly)
        elif isinstance(poly, shapely.MultiPolygon):
            polys.extend(
                p for p in poly.geoms if isinstance(p, shapely.Polygon) and not p.is_empty
            )
    return polys


def _tile_set_cache_key(
    sorted_tile_ids: tuple[tuple[int, int], ...],
    enrichment_version: int = ENRICHMENT_VERSION,
) -> str:
    payload = json.dumps(
        {"tiles": sorted_tile_ids, "v": enrichment_version},
        separators=(",", ":"),
    )
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"tiles_v{enrichment_version}_{digest}"


def _separate_levels(
    ways: list[tuple[list[tuple[int, float, float]], dict[str, str]]],
) -> list[tuple[list[tuple[int, float, float]], dict[str, str]]]:
    """Keep ways on different levels apart where they share a node in the middle of a bridge.

    A bridge or tunnel joins other ways only at its ends, or wherever a way on its own level
    (another bridge, a sidewalk of the same bridge) or steps and lifts meet it. A ground way
    that shares a node with the middle of a bridge (a common mapping slip, or a path passing
    underneath) gets its own copy of that node, so a route can never jump between the levels.
    """
    level_at: dict[int, int] = {}  # interior node of a bridge or tunnel -> that level
    for nodes, tags in ways:
        if len(nodes) > 2 and _is_bridge_or_tunnel(tags):
            level = _way_level(tags)
            for nid, _, _ in nodes[1:-1]:
                level_at.setdefault(nid, level)
    if not level_at:
        return ways

    separated: list[tuple[list[tuple[int, float, float]], dict[str, str]]] = []
    for nodes, tags in ways:
        if _tag(tags, "highway") in _LEVEL_CONNECTORS:
            separated.append((nodes, tags))
            continue
        level = _way_level(tags)
        moved = False
        new_nodes: list[tuple[int, float, float]] = []
        for nid, lon, lat in nodes:
            other = level_at.get(nid)
            if other is not None and other != level:
                nid = _level_node_id(nid, level)
                moved = True
            new_nodes.append((nid, lon, lat))
        separated.append((new_nodes if moved else nodes, tags))
    return separated


def _level_node_id(node_id: int, level: int) -> int:
    """A stable stand-in id for an OSM node on another level (negative: OSM ids are positive)."""
    return -(node_id * 32 + (level + 16) % 32)


def _build_graph_from_ways(
    ways: list[tuple[list[tuple[int, float, float]], dict[str, str]]],
    center: Coordinate | None = None,
    pad_m: float | None = None,
    closed_areas: Sequence[shapely.Geometry] = (),
    blocked_nodes: Collection[int] = frozenset(),
) -> nx.MultiDiGraph:
    """Walkable graph of the ways: joined only at shared OSM nodes on the same level.

    Edges that run inside a closed area (zoo, paid or private entry) are left out unless the
    way itself is open to the public, and so are edges through a locked barrier node.
    """
    ways = _separate_levels(ways)
    node_counts: Counter[int] = Counter()
    for nodes, _ in ways:
        node_counts[nodes[0][0]] += 2
        node_counts[nodes[-1][0]] += 2
        for nid, _, _ in nodes[1:-1]:
            node_counts[nid] += 2 if nid in blocked_nodes else 1

    segments: list[tuple[list[tuple[int, float, float]], dict[str, Any], bool]] = []
    for nodes, tags in ways:
        split_indices = [0]
        for idx in range(1, len(nodes) - 1):
            if node_counts[nodes[idx][0]] > 1:
                split_indices.append(idx)
        split_indices.append(len(nodes) - 1)

        edge_attrs = {k: tags[k] for k in _KEEP_WAY_KEYS if tags.get(k) is not None}
        if tags.get("way_id") is not None:
            edge_attrs["way_id"] = int(tags["way_id"])
        public = _is_open_through_closed_area(tags)

        for i0, i1 in zip(split_indices, split_indices[1:], strict=False):
            seg = nodes[i0 : i1 + 1]
            if seg[0][0] == seg[-1][0] and len(seg) < 3:
                continue
            if seg[0][0] in blocked_nodes or seg[-1][0] in blocked_nodes:
                continue
            seg_coords = [Coordinate(lat=lat, lon=lon) for _, lon, lat in seg]
            if (
                center is not None
                and pad_m is not None
                and haversine(center, seg_coords[0]) > pad_m
                and haversine(center, seg_coords[-1]) > pad_m
            ):
                continue
            segments.append((seg, edge_attrs, public))

    inside = _segments_inside(segments, closed_areas)
    graph = nx.MultiDiGraph(crs="epsg:4326")
    for (seg, edge_attrs, _), is_inside in zip(segments, inside, strict=True):
        if is_inside:
            continue
        u_id, u_lon, u_lat = seg[0]
        v_id, v_lon, v_lat = seg[-1]
        length_m = sum(
            haversine(Coordinate(lat=a[2], lon=a[1]), Coordinate(lat=b[2], lon=b[1]))
            for a, b in zip(seg, seg[1:], strict=False)
        )
        geom_fwd = shapely.LineString([(lon, lat) for _, lon, lat in seg])
        geom_rev = shapely.LineString([(lon, lat) for _, lon, lat in reversed(seg)])

        graph.add_node(u_id, x=u_lon, y=u_lat)
        graph.add_node(v_id, x=v_lon, y=v_lat)
        graph.add_edge(u_id, v_id, length=length_m, geometry=geom_fwd, **edge_attrs)
        graph.add_edge(v_id, u_id, length=length_m, geometry=geom_rev, **edge_attrs)

    return graph


def _segments_inside(
    segments: list[tuple[list[tuple[int, float, float]], dict[str, Any], bool]],
    closed_areas: Sequence[shapely.Geometry],
) -> list[bool]:
    """For every segment, whether its middle lies in a closed area (public ways never do)."""
    inside = [False] * len(segments)
    if not closed_areas or not segments:
        return inside
    candidates = [k for k, (_, _, public) in enumerate(segments) if not public]
    if not candidates:
        return inside
    lines = [
        shapely.LineString([(lon, lat) for _, lon, lat in segments[k][0]]) for k in candidates
    ]
    middles = shapely.line_interpolate_point(lines, 0.5, normalized=True)
    tree = shapely.STRtree(list(closed_areas))
    hit_idx, _ = tree.query(middles, predicate="within")
    for k in set(hit_idx.tolist()):
        inside[candidates[k]] = True
    return inside


class OsmTileStore:
    """Builds and reads persistent 0.25-degree Parquet/GeoParquet tiles for an OSM extract."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        tile_deg: float = TILE_DEG,
    ) -> None:
        self._data_dir = get_data_dir(data_dir)
        self._tile_deg = tile_deg

    def tile_dir_for(self, osm_path: Path, slug: str | None = None) -> Path:
        """Return the persistent tile directory for a given OSM extract."""
        if slug:
            safe_slug = slug.strip("/").replace("/", "_")
        else:
            digest = hashlib.sha1(str(osm_path.resolve()).encode("utf-8")).hexdigest()[:10]
            safe_slug = f"{osm_path.stem}_{digest}"
        return self._data_dir / "tiles" / safe_slug

    def tile_dir_for_slug(self, slug: str) -> Path:
        """Return the persistent tile directory for a region slug."""
        safe_slug = slug.strip("/").replace("/", "_")
        return self._data_dir / "tiles" / safe_slug

    @staticmethod
    def _manifest_path(tile_dir: Path) -> Path:
        return tile_dir / "manifest.json"

    def has_cache(self, tile_dir: Path) -> bool:
        """Return True if tile_dir has a complete tile cache manifest."""
        manifest_path = self._manifest_path(tile_dir)
        if not manifest_path.is_file():
            return False
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        if (
            manifest.get("version") != _TILE_CACHE_VERSION
            or manifest.get("tile_deg") != self._tile_deg
        ):
            return False
        return any(tile_dir.glob("ways_*.parquet"))

    def is_outdated(self, tile_dir: Path) -> bool:
        """Return True if tile_dir holds a tile cache written with an older tile format."""
        manifest_path = self._manifest_path(tile_dir)
        if not manifest_path.is_file():
            return False
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        return manifest.get("version") != _TILE_CACHE_VERSION

    def find_tile_dir_for_area(self, center: Coordinate, radius_m: int) -> Path | None:
        """Return an existing valid tile directory covering center +/- radius_m, if any."""
        tiles_root = self._data_dir / "tiles"
        if not tiles_root.is_dir():
            return None
        pad_m = radius_m * 1.05
        dlat = pad_m / 111_320.0
        dlon = pad_m / (111_320.0 * max(0.01, math.cos(math.radians(center.lat))))
        tiles = _tiles_for_bbox(
            center.lat - dlat,
            center.lat + dlat,
            center.lon - dlon,
            center.lon + dlon,
            self._tile_deg,
        )
        best_dir: Path | None = None
        best_hits = 0
        for candidate in sorted(tiles_root.iterdir()):
            if not candidate.is_dir() or not self.has_cache(candidate):
                continue
            hits = sum(
                1 for ty, tx in tiles if (candidate / f"ways_{ty}_{tx}.parquet").is_file()
            )
            if hits > best_hits:
                best_hits = hits
                best_dir = candidate
        return best_dir

    def is_valid(self, osm_path: Path, tile_dir: Path) -> bool:
        """Check whether tile_dir has a complete tile cache matching osm_path."""
        manifest_path = self._manifest_path(tile_dir)
        if not osm_path.exists() or not manifest_path.exists():
            return False
        try:
            manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return False
        stat = osm_path.stat()
        return (
            manifest.get("version") == _TILE_CACHE_VERSION
            and manifest.get("tile_deg") == self._tile_deg
            and manifest.get("pbf_size") == stat.st_size
            and manifest.get("pbf_mtime_ns") == stat.st_mtime_ns
        )

    @staticmethod
    def _flush_way_buffers(
        buffers: dict[tuple[int, int], list[dict[str, Any]]],
        part_counts: Counter[tuple[int, int]],
        tile_dir: Path,
    ) -> int:
        written = 0
        for tile, rows in list(buffers.items()):
            if not rows:
                continue
            ty, tx = tile
            part_idx = part_counts[tile]
            part_counts[tile] += 1
            part_path = tile_dir / f"ways_{ty}_{tx}_p{part_idx}.parquet"
            table = pa.Table.from_pylist(rows, schema=_WAYS_ARROW_SCHEMA)
            pq.write_table(table, part_path, compression="zstd")
            written += len(rows)
        buffers.clear()
        return written

    @staticmethod
    def _flush_green_buffers(
        buffers: dict[tuple[int, int], list[dict[str, Any]]],
        part_counts: Counter[tuple[int, int]],
        tile_dir: Path,
    ) -> int:
        written = 0
        for tile, rows in list(buffers.items()):
            if not rows:
                continue
            ty, tx = tile
            part_idx = part_counts[tile]
            part_counts[tile] += 1
            part_path = tile_dir / f"green_{ty}_{tx}_p{part_idx}.parquet"
            table = pa.Table.from_pylist(rows, schema=_GREEN_PARTS_SCHEMA)
            pq.write_table(table, part_path, compression="zstd")
            written += len(rows)
        buffers.clear()
        return written

    def build(
        self,
        osm_path: Path,
        tile_dir: Path,
        region_label: str | None = None,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> Path:
        """Scan osm_path once using osmium.FileProcessor and write 0.25-degree Parquet tiles."""
        if not osm_path.exists():
            raise FileNotFoundError(f"OSM extract not found: {osm_path}")

        tile_dir.mkdir(parents=True, exist_ok=True)
        was_outdated = self.is_outdated(tile_dir)
        for old_file in tile_dir.glob("*.parquet"):
            old_file.unlink()
        manifest_path = self._manifest_path(tile_dir)
        if manifest_path.exists():
            manifest_path.unlink()

        label = region_label or osm_path.name
        console = Console()
        console.print(
            f"[bold cyan]Building tile cache for {label} "
            "(this happens only once per country)...[/bold cyan]"
        )
        if progress_cb is not None and was_outdated:
            progress_cb(
                "tile_build",
                0.0,
                f"Mapová data se jednorázově doplňují o uzavřené areály a mosty "
                f"({label}, asi 20 minut)...",
            )
        elif progress_cb is not None:
            progress_cb(
                "tile_build",
                0.0,
                f"Building tile cache for {label} "
                "(first use of a country takes about 20 minutes, once)...",
            )

        way_buffers: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        way_part_counts: Counter[tuple[int, int]] = Counter()
        green_buffers: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        green_part_counts: Counter[tuple[int, int]] = Counter()
        landmark_rows: list[dict[str, Any]] = []
        lm_seq = itertools.count(1)

        way_count = 0
        green_count = 0
        buffered_ways = 0
        buffered_greens = 0

        with Progress(
            SpinnerColumn(),
            TextColumn("[bold blue]{task.description}"),
            TimeElapsedColumn(),
            console=console,
        ) as progress:
            ways_task = progress.add_task("1/3 Scanning walkable ways (0)...", total=None)
            way_proc = (
                osmium.FileProcessor(str(osm_path))
                .with_locations()
                .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
                .with_filter(osmium.filter.KeyFilter("highway"))
            )
            for w in way_proc:
                tags = {t.k: t.v for t in w.tags}
                if not _is_walkable_way(tags):
                    continue
                nodes = [
                    (int(n.ref), float(n.location.lon), float(n.location.lat))
                    for n in w.nodes
                    if n.location.valid()
                ]
                if len(nodes) < 2:
                    continue

                way_id = int(w.id)
                node_ids = [nid for nid, _, _ in nodes]
                lons = [lon for _, lon, _ in nodes]
                lats = [lat for _, _, lat in nodes]
                touched_tiles = {
                    _tile_indices(lat, lon, self._tile_deg)
                    for _, lon, lat in nodes
                }
                row = {
                    "way_id": way_id,
                    "node_ids": node_ids,
                    "lons": lons,
                    "lats": lats,
                    "highway": tags.get("highway"),
                    "surface": tags.get("surface"),
                    "tracktype": tags.get("tracktype"),
                    "smoothness": tags.get("smoothness"),
                    "sac_scale": tags.get("sac_scale"),
                    "footway": tags.get("footway"),
                    "sidewalk": tags.get("sidewalk"),
                    "name": tags.get("name"),
                    "width": tags.get("width"),
                    "est_width": tags.get("est_width"),
                    "access": tags.get("access"),
                    "foot": tags.get("foot"),
                    "fee": tags.get("fee"),
                    "bridge": tags.get("bridge"),
                    "tunnel": tags.get("tunnel"),
                    "layer": tags.get("layer"),
                }
                for tile in touched_tiles:
                    way_buffers[tile].append(row)
                    buffered_ways += 1

                way_count += 1
                if way_count % 25_000 == 0:
                    progress.update(
                        ways_task,
                        description=f"1/3 Scanning walkable ways ({way_count:,})...",
                    )
                    if progress_cb is not None:
                        progress_cb(
                            "tile_build",
                            0.25,
                            f"Building tile cache for {label}: "
                            f"scanned {way_count:,} ways (~20 min once)...",
                        )
                if buffered_ways >= _WAY_BUFFER_LIMIT:
                    self._flush_way_buffers(way_buffers, way_part_counts, tile_dir)
                    buffered_ways = 0

            self._flush_way_buffers(way_buffers, way_part_counts, tile_dir)
            progress.update(
                ways_task,
                description=f"1/3 Scanned walkable ways ({way_count:,})",
            )

            green_task = progress.add_task("2/3 Scanning green polygons (0)...", total=None)
            poly_id_seq = 0
            closed_seq = 0
            closed_rows: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
            area_keys = set(GREEN_TAGS.keys()) | set(_AREA_LANDMARK_KEYS) | set(_CLOSED_AREA_KEYS)
            area_proc = (
                osmium.FileProcessor(str(osm_path))
                .with_areas()
                .with_filter(osmium.filter.EntityFilter(osmium.osm.AREA))
                .with_filter(osmium.filter.KeyFilter(*area_keys))
            )
            for area in area_proc:
                tags = {t.k: t.v for t in area.tags}
                is_green = _is_green_tags(tags)
                lm_category = _landmark_category(tags, "area") if tags.get("name") else None
                is_closed = _is_closed_area(tags)
                if not is_green and lm_category is None and not is_closed:
                    continue
                for poly in _extract_area_polygons(area):
                    if is_closed:
                        closed_seq += 1
                        minx, miny, maxx, maxy = poly.bounds
                        closed_row = {"poly_id": closed_seq, "wkb": shapely.to_wkb(poly)}
                        for tile in _tiles_for_bbox(miny, maxy, minx, maxx, self._tile_deg):
                            closed_rows[tile].append(closed_row)
                    if is_green:
                        poly_id_seq += 1
                        minx, miny, maxx, maxy = poly.bounds
                        wkb = shapely.to_wkb(poly)
                        row = {"poly_id": poly_id_seq, "wkb": wkb}
                        for tile in _tiles_for_bbox(miny, maxy, minx, maxx, self._tile_deg):
                            green_buffers[tile].append(row)
                            buffered_greens += 1
                        green_count += 1
                        if green_count % 10_000 == 0:
                            progress.update(
                                green_task,
                                description=f"2/3 Scanning green polygons ({green_count:,})...",
                            )
                            if progress_cb is not None:
                                progress_cb(
                                    "tile_build",
                                    0.55,
                                    f"Building tile cache for {label}: "
                                    f"scanned {green_count:,} green areas (~20 min once)...",
                                )
                        if buffered_greens >= _GREEN_BUFFER_LIMIT:
                            self._flush_green_buffers(green_buffers, green_part_counts, tile_dir)
                            buffered_greens = 0
                    if lm_category is not None:
                        landmark_rows.append(
                            _landmark_row(next(lm_seq), "area", lm_category, tags, poly)
                        )

            self._flush_green_buffers(green_buffers, green_part_counts, tile_dir)
            for (ty, tx), rows in closed_rows.items():
                pq.write_table(
                    pa.Table.from_pylist(rows, schema=_CLOSED_SCHEMA),
                    tile_dir / f"closed_{ty}_{tx}.parquet",
                    compression="zstd",
                )
            progress.update(
                green_task,
                description=f"2/3 Scanned green polygons ({green_count:,})",
            )

        context_count = self._scan_context_points(
            osm_path, tile_dir, label, progress_cb, landmark_rows, lm_seq
        )
        landmark_count = self._write_landmarks(landmark_rows, tile_dir)

        all_tiles = sorted(set(way_part_counts) | set(green_part_counts))
        total_tiles = max(1, len(all_tiles))
        tile_report_step = max(1, total_tiles // 10)
        with Progress(
            TextColumn("[bold blue]{task.description}"),
            BarColumn(),
            MofNCompleteColumn(),
            TimeElapsedColumn(),
            TimeRemainingColumn(),
            console=console,
        ) as progress:
            write_task = progress.add_task(
                "3/3 Finalizing Parquet tiles...",
                total=total_tiles,
            )
            for tile_idx, (ty, tx) in enumerate(all_tiles, start=1):
                w_parts = way_part_counts.get((ty, tx), 0)
                if w_parts > 0:
                    way_target = tile_dir / f"ways_{ty}_{tx}.parquet"
                    part_files = [tile_dir / f"ways_{ty}_{tx}_p{i}.parquet" for i in range(w_parts)]
                    if w_parts == 1:
                        part_files[0].replace(way_target)
                    else:
                        tables = [pq.read_table(p) for p in part_files]
                        pq.write_table(pa.concat_tables(tables), way_target, compression="zstd")
                        for p in part_files:
                            p.unlink()

                g_parts = green_part_counts.get((ty, tx), 0)
                if g_parts > 0:
                    green_target = tile_dir / f"green_{ty}_{tx}.parquet"
                    part_files = [
                        tile_dir / f"green_{ty}_{tx}_p{i}.parquet" for i in range(g_parts)
                    ]
                    tables = [pq.read_table(p) for p in part_files]
                    combined = pa.concat_tables(tables)
                    poly_ids = combined["poly_id"].to_pylist()
                    geoms = [shapely.from_wkb(blob) for blob in combined["wkb"].to_pylist()]
                    gdf = gpd.GeoDataFrame(
                        {"poly_id": poly_ids, "geometry": geoms},
                        geometry="geometry",
                        crs="EPSG:4326",
                    )
                    gdf.to_parquet(green_target, compression="zstd")
                    for p in part_files:
                        p.unlink()

                progress.advance(write_task)
                if progress_cb is not None and (
                    tile_idx % tile_report_step == 0 or tile_idx == len(all_tiles)
                ):
                    frac = 0.70 + 0.30 * (tile_idx / total_tiles)
                    progress_cb(
                        "tile_build",
                        frac,
                        f"Finalizing tile cache for {label} ({tile_idx}/{len(all_tiles)})...",
                    )

        stat = osm_path.stat()
        manifest = {
            "version": _TILE_CACHE_VERSION,
            "tile_deg": self._tile_deg,
            "pbf_path": str(osm_path),
            "pbf_size": stat.st_size,
            "pbf_mtime_ns": stat.st_mtime_ns,
            "way_count": way_count,
            "green_count": green_count,
            "context_count": context_count,
            "landmark_count": landmark_count,
            "tile_count": len(all_tiles),
        }
        tmp_manifest = manifest_path.with_suffix(".json.tmp")
        tmp_manifest.write_text(json.dumps(manifest, indent=2), encoding="utf-8")
        tmp_manifest.replace(manifest_path)
        if progress_cb is not None:
            progress_cb("tile_build", 1.0, f"Tile cache ready for {label}")
        return tile_dir

    def _scan_context_points(
        self,
        osm_path: Path,
        tile_dir: Path,
        label: str,
        progress_cb: Callable[[str, float, str], None] | None,
        landmark_rows: list[dict[str, Any]] | None = None,
        lm_seq: itertools.count[int] | None = None,
    ) -> int:
        """Write context_<ty>_<tx>.parquet files (signals, crossings, stops); return the count.

        When `landmark_rows` is given, also collects point landmarks (viewpoints, suburbs, ...)
        into it, tagged with ids from `lm_seq`.
        """
        if progress_cb is not None:
            progress_cb(
                "tile_build", 0.62, f"Building tile cache for {label}: scanning crossings..."
            )
        point_keys = ("highway", "railway", "crossing", "barrier")
        if landmark_rows is not None:
            point_keys = (*point_keys, "tourism", "historic", "natural", "place")
        node_proc = (
            osmium.FileProcessor(str(osm_path))
            .with_filter(osmium.filter.EntityFilter(osmium.osm.NODE))
            .with_filter(osmium.filter.KeyFilter(*point_keys))
        )
        rows_by_tile: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        blocked_by_tile: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        count = 0
        for node in node_proc:
            if not node.location.valid():
                continue
            tags = {t.k: t.v for t in node.tags}
            lon, lat = float(node.location.lon), float(node.location.lat)
            if _is_locked_barrier(tags):
                blocked_by_tile[_tile_indices(lat, lon, self._tile_deg)].append(
                    {"node_id": int(node.id)}
                )
            kind = _context_kind(tags)
            if kind is not None:
                tile = _tile_indices(lat, lon, self._tile_deg)
                rows_by_tile[tile].append(
                    {"node_id": int(node.id), "lon": lon, "lat": lat, "kind": kind}
                )
                count += 1
            if landmark_rows is not None and tags.get("name"):
                lm_category = _landmark_category(tags, "point")
                if lm_category is not None:
                    assert lm_seq is not None
                    landmark_rows.append(
                        _landmark_row(
                            next(lm_seq), "point", lm_category, tags, shapely.Point(lon, lat)
                        )
                    )
        for (ty, tx), rows in rows_by_tile.items():
            table = pa.Table.from_pylist(rows, schema=_CONTEXT_SCHEMA)
            pq.write_table(table, tile_dir / f"context_{ty}_{tx}.parquet", compression="zstd")
        for (ty, tx), rows in blocked_by_tile.items():
            table = pa.Table.from_pylist(rows, schema=_NODE_ID_SCHEMA)
            pq.write_table(table, tile_dir / f"blocked_{ty}_{tx}.parquet", compression="zstd")

        if landmark_rows is not None:
            self._scan_river_ways(osm_path, landmark_rows, lm_seq)
        return count

    @staticmethod
    def _scan_river_ways(
        osm_path: Path,
        landmark_rows: list[dict[str, Any]],
        lm_seq: itertools.count[int] | None,
    ) -> None:
        """Scan named river/canal ways as line landmarks."""
        river_proc = (
            osmium.FileProcessor(str(osm_path))
            .with_locations()
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter("waterway"))
        )
        for w in river_proc:
            tags = {t.k: t.v for t in w.tags}
            if not tags.get("name"):
                continue
            category = _landmark_category(tags, "line")
            if category is None:
                continue
            coords = [
                (float(n.location.lon), float(n.location.lat))
                for n in w.nodes
                if n.location.valid()
            ]
            if len(coords) < 2:
                continue
            assert lm_seq is not None
            landmark_rows.append(
                _landmark_row(next(lm_seq), "line", category, tags, shapely.LineString(coords))
            )

    def _write_landmarks(
        self, landmark_rows: list[dict[str, Any]], tile_dir: Path
    ) -> int:
        """Write landmarks_<ty>_<tx>.parquet files; return the distinct landmark count."""
        if not landmark_rows:
            return 0
        by_tile: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        seen_ids: set[int] = set()
        for row in landmark_rows:
            seen_ids.add(row["lm_id"])
            geom = shapely.from_wkb(row["wkb"])
            miny, maxy, minx, maxx = _bbox_yx(geom)
            for tile in _tiles_for_bbox(miny, maxy, minx, maxx, self._tile_deg):
                by_tile[tile].append(row)
        for (ty, tx), rows in by_tile.items():
            table = pa.Table.from_pylist(rows, schema=_LANDMARK_SCHEMA)
            pq.write_table(
                table, tile_dir / f"landmarks_{ty}_{tx}.parquet", compression="zstd"
            )
        return len(seen_ids)

    def load_landmarks(
        self, tile_dir: Path, center: Coordinate, radius_m: int
    ) -> list[Landmark]:
        """Load named landmarks within radius_m of center from the tile cache."""
        by_id: dict[int, Landmark] = {}
        for ty, tx in self.tile_ids_for_area(center, radius_m):
            landmark_file = tile_dir / f"landmarks_{ty}_{tx}.parquet"
            if not landmark_file.exists():
                continue
            for row in pq.read_table(landmark_file).to_pylist():
                lm_id = row["lm_id"]
                if lm_id in by_id:
                    continue
                geom = shapely.from_wkb(row["wkb"])
                if haversine(center, Coordinate(lat=geom.centroid.y, lon=geom.centroid.x)) > (
                    radius_m * 1.2
                ):
                    continue
                tags = {k: row[k] for k in _LANDMARK_TAG_KEYS if row.get(k) is not None}
                by_id[lm_id] = Landmark(
                    lm_id=lm_id,
                    kind=row["kind"],
                    category=row["category"],
                    name=row["name"] or "",
                    name_cs=row.get("name_cs"),
                    tags=tags,
                    geom=geom,
                )
        return [lm for lm in by_id.values() if lm.name]

    def load_context_points(
        self, tile_dir: Path, center: Coordinate, radius_m: int
    ) -> list[ContextPoint]:
        """Load signal, crossing and stop nodes within radius_m of center from the tile cache."""
        points: list[ContextPoint] = []
        for ty, tx in self.tile_ids_for_area(center, radius_m):
            context_file = tile_dir / f"context_{ty}_{tx}.parquet"
            if not context_file.exists():
                continue
            for row in pq.read_table(context_file).to_pylist():
                point = ContextPoint(lat=row["lat"], lon=row["lon"], kind=row["kind"])
                if haversine(center, Coordinate(lat=point.lat, lon=point.lon)) <= radius_m:
                    points.append(point)
        return points

    def tile_ids_for_area(self, center: Coordinate, radius_m: int) -> tuple[tuple[int, int], ...]:
        """Return sorted unique tile (ty, tx) coordinates covering center +/- radius_m."""
        pad_m = radius_m * 1.05
        dlat = pad_m / 111_320.0
        dlon = pad_m / (111_320.0 * max(0.01, math.cos(math.radians(center.lat))))
        tiles = _tiles_for_bbox(
            center.lat - dlat,
            center.lat + dlat,
            center.lon - dlon,
            center.lon + dlon,
            self._tile_deg,
        )
        return tuple(sorted(set(tiles)))

    def load_tiles_from_dir(
        self,
        tile_dir: Path,
        center: Coordinate,
        radius_m: int,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        """Load full map tiles covering center +/- radius_m without cropping to start."""
        t0 = time.perf_counter()
        tiles = self.tile_ids_for_area(center, radius_m)
        logger.info("Loading %d map tile(s) around %.4f, %.4f", len(tiles), center.lat, center.lon)
        if progress_cb is not None:
            progress_cb("graph", 0.2, f"Loading {len(tiles)} map tile(s)...")

        seen_way_ids: set[int] = set()
        ways: list[tuple[list[tuple[int, float, float]], dict[str, str]]] = []

        for ty, tx in tiles:
            way_file = tile_dir / f"ways_{ty}_{tx}.parquet"
            if not way_file.exists():
                continue
            table = pq.read_table(way_file)
            for row in table.to_pylist():
                way_id = int(row["way_id"])
                if way_id in seen_way_ids:
                    continue
                seen_way_ids.add(way_id)
                nodes = list(zip(row["node_ids"], row["lons"], row["lats"], strict=False))
                tags = {k: row[k] for k in _KEEP_WAY_KEYS if row.get(k) is not None}
                tags["way_id"] = str(way_id)
                ways.append((nodes, tags))

        closed_by_id: dict[int, shapely.Geometry] = {}
        blocked: set[int] = set()
        for ty, tx in tiles:
            closed_file = tile_dir / f"closed_{ty}_{tx}.parquet"
            if closed_file.exists():
                for row in pq.read_table(closed_file).to_pylist():
                    closed_by_id.setdefault(int(row["poly_id"]), shapely.from_wkb(row["wkb"]))
            blocked_file = tile_dir / f"blocked_{ty}_{tx}.parquet"
            if blocked_file.exists():
                blocked.update(pq.read_table(blocked_file).column("node_id").to_pylist())

        graph = _build_graph_from_ways(
            ways, closed_areas=list(closed_by_id.values()), blocked_nodes=blocked
        )

        green_frames: list[gpd.GeoDataFrame] = []
        for ty, tx in tiles:
            green_file = tile_dir / f"green_{ty}_{tx}.parquet"
            if not green_file.exists():
                continue
            gdf = gpd.read_parquet(green_file)
            if len(gdf) > 0:
                green_frames.append(gdf)

        if green_frames:
            merged = gpd.GeoDataFrame(
                gpd.pd.concat(green_frames, ignore_index=True)
                if hasattr(gpd, "pd")
                else _concat_geodataframes(green_frames),
                geometry="geometry",
                crs="EPSG:4326",
            )
            if "poly_id" in merged.columns:
                merged = merged.drop_duplicates(subset=["poly_id"])
            green_gdf = filter_polygon_gdf(merged)
        else:
            green_gdf = empty_green_gdf()

        elapsed = time.perf_counter() - t0
        logger.info(
            "Tiles to graph (%d tile(s), %d nodes, %d edges) in %.2fs",
            len(tiles),
            graph.number_of_nodes(),
            graph.number_of_edges(),
            elapsed,
        )
        if progress_cb is not None:
            progress_cb("graph", 0.7, f"Tiles to graph: {elapsed:.1f}s")

        return graph, green_gdf

    def load_area(
        self,
        osm_path: Path,
        center: Coordinate,
        radius_m: int,
        slug: str | None = None,
        region_label: str | None = None,
        refresh: bool = False,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        """Ensure tiles exist for osm_path, then load only tiles covering center +/- radius_m."""
        tile_dir = self.tile_dir_for(osm_path, slug=slug)
        if refresh or not self.is_valid(osm_path, tile_dir):
            if progress_cb is not None:
                self.build(osm_path, tile_dir, region_label=region_label, progress_cb=progress_cb)
            else:
                self.build(osm_path, tile_dir, region_label=region_label)
        return self.load_tiles_from_dir(tile_dir, center, radius_m, progress_cb=progress_cb)


def _concat_geodataframes(frames: list[gpd.GeoDataFrame]) -> gpd.GeoDataFrame:
    import pandas as pd

    return gpd.GeoDataFrame(
        pd.concat(frames, ignore_index=True), geometry="geometry", crs="EPSG:4326"
    )


class OsmExtractReader:
    """Builds a walkable MultiDiGraph and green polygon GeoDataFrame from a local OSM file."""

    def load(
        self,
        osm_path: Path | str,
        center: Coordinate,
        radius_m: int,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        """Cut out the area within radius_m of center from osm_path using osmium.FileProcessor."""
        path = Path(osm_path)
        if not path.exists():
            raise FileNotFoundError(f"OSM extract not found: {path}")

        pad_m = radius_m * 1.05
        dlat = pad_m / 111_320.0
        dlon = pad_m / (111_320.0 * max(0.01, math.cos(math.radians(center.lat))))
        min_lat, max_lat = center.lat - dlat, center.lat + dlat
        min_lon, max_lon = center.lon - dlon, center.lon + dlon

        ways: list[tuple[list[tuple[int, float, float]], dict[str, str]]] = []
        way_proc = (
            osmium.FileProcessor(str(path))
            .with_locations()
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter("highway"))
        )
        for w in way_proc:
            tags = {t.k: t.v for t in w.tags}
            if not _is_walkable_way(tags):
                continue
            nodes = [
                (int(n.ref), float(n.location.lon), float(n.location.lat))
                for n in w.nodes
                if n.location.valid()
            ]
            if len(nodes) < 2:
                continue
            if any(
                min_lon <= lon <= max_lon and min_lat <= lat <= max_lat for _, lon, lat in nodes
            ):
                ways.append((nodes, {**tags, "way_id": str(int(w.id))}))

        blocked: set[int] = set()
        node_proc = (
            osmium.FileProcessor(str(path))
            .with_filter(osmium.filter.EntityFilter(osmium.osm.NODE))
            .with_filter(osmium.filter.KeyFilter("barrier"))
        )
        for node in node_proc:
            if _is_locked_barrier({t.k: t.v for t in node.tags}):
                blocked.add(int(node.id))

        green_polys: list[shapely.Polygon] = []
        closed_polys: list[shapely.Polygon] = []
        area_proc = (
            osmium.FileProcessor(str(path))
            .with_areas()
            .with_filter(osmium.filter.EntityFilter(osmium.osm.AREA))
            .with_filter(osmium.filter.KeyFilter(*GREEN_TAGS.keys(), *_CLOSED_AREA_KEYS))
        )
        for area in area_proc:
            tags = {t.k: t.v for t in area.tags}
            is_green, is_closed = _is_green_tags(tags), _is_closed_area(tags)
            if not is_green and not is_closed:
                continue
            for poly in _extract_area_polygons(area):
                p_minx, p_miny, p_maxx, p_maxy = poly.bounds
                if not (
                    p_maxx < min_lon
                    or p_minx > max_lon
                    or p_maxy < min_lat
                    or p_miny > max_lat
                ):
                    if is_green:
                        green_polys.append(poly)
                    if is_closed:
                        closed_polys.append(poly)

        graph = _build_graph_from_ways(
            ways, center, pad_m, closed_areas=closed_polys, blocked_nodes=blocked
        )
        if green_polys:
            green_gdf = filter_polygon_gdf(
                gpd.GeoDataFrame({"geometry": green_polys}, geometry="geometry", crs="EPSG:4326")
            )
        else:
            green_gdf = empty_green_gdf()

        return graph, green_gdf


class LoopMapLoader:
    """Loads walkable graph and green areas using cache, tiled local OSM extract, or Overpass."""

    def __init__(
        self,
        overpass_client: OverpassClient | None = None,
        downloader: GeofabrikDownloader | None = None,
        extract_reader: OsmExtractReader | None = None,
        cache_dir: Path | str | None = None,
        data_dir: Path | str | None = None,
        tile_store: OsmTileStore | None = None,
    ) -> None:
        self._overpass = overpass_client or OverpassClient()
        self._data_dir = get_data_dir(data_dir)
        self._downloader = downloader or GeofabrikDownloader(data_dir=self._data_dir)
        self._extract_reader = extract_reader
        self._tile_store = tile_store or OsmTileStore(data_dir=self._data_dir)
        self._cache_dir = get_cache_dir(cache_dir)

    def _tile_graph_cache_path(
        self,
        sorted_tile_ids: tuple[tuple[int, int], ...],
    ) -> Path:
        key = _tile_set_cache_key(sorted_tile_ids, ENRICHMENT_VERSION)
        return self._cache_dir / f"{key}.pkl"

    @staticmethod
    def _manifest_mtime_ns(tile_dir: Path) -> int | None:
        manifest_path = tile_dir / "manifest.json"
        try:
            return manifest_path.stat().st_mtime_ns
        except OSError:
            return None

    def _memory_cache_key(
        self,
        sorted_tile_ids: tuple[tuple[int, int], ...],
    ) -> tuple[str, tuple[tuple[int, int], ...], int]:
        return (str(self._cache_dir.resolve()), sorted_tile_ids, ENRICHMENT_VERSION)

    def _load_cached_tile_graph(
        self,
        tile_dir: Path,
        sorted_tile_ids: tuple[tuple[int, int], ...],
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame] | None:
        disk_path = self._tile_graph_cache_path(sorted_tile_ids)
        mem_key = self._memory_cache_key(sorted_tile_ids)
        manifest_mtime_ns = self._manifest_mtime_ns(tile_dir)

        if not disk_path.is_file():
            with _ENRICHED_GRAPH_CACHE_LOCK:
                _ENRICHED_GRAPH_MEMORY_CACHE.pop(mem_key, None)
            return None

        t0 = time.perf_counter()
        with _ENRICHED_GRAPH_CACHE_LOCK:
            cached = _ENRICHED_GRAPH_MEMORY_CACHE.get(mem_key)
            if cached is not None:
                cached_mtime_ns, graph, green_gdf = cached
                if cached_mtime_ns == manifest_mtime_ns:
                    _ENRICHED_GRAPH_MEMORY_CACHE.move_to_end(mem_key)
                    logger.info(
                        "Loaded cached enriched graph from memory (%d tile(s)) in %.3fs",
                        len(sorted_tile_ids),
                        time.perf_counter() - t0,
                    )
                    return graph, green_gdf
                _ENRICHED_GRAPH_MEMORY_CACHE.pop(mem_key, None)

        try:
            payload = pickle.loads(disk_path.read_bytes())
        except (OSError, pickle.UnpicklingError, EOFError, ValueError, TypeError) as exc:
            logger.warning("Ignoring unreadable tile graph cache %s: %s", disk_path, exc)
            return None

        if not isinstance(payload, dict):
            return None
        if (
            payload.get("enrichment_version") != ENRICHMENT_VERSION
            or tuple(tuple(t) for t in payload.get("tile_ids", ())) != sorted_tile_ids
            or payload.get("manifest_mtime_ns") != manifest_mtime_ns
        ):
            return None

        graph = payload.get("graph")
        green_gdf = payload.get("green_gdf")
        if not isinstance(graph, nx.MultiDiGraph) or not isinstance(green_gdf, gpd.GeoDataFrame):
            return None

        with _ENRICHED_GRAPH_CACHE_LOCK:
            _ENRICHED_GRAPH_MEMORY_CACHE[mem_key] = (manifest_mtime_ns, graph, green_gdf)
            _ENRICHED_GRAPH_MEMORY_CACHE.move_to_end(mem_key)
            while len(_ENRICHED_GRAPH_MEMORY_CACHE) > _ENRICHED_GRAPH_MEMORY_MAX:
                _ENRICHED_GRAPH_MEMORY_CACHE.popitem(last=False)

        logger.info(
            "Loaded cached enriched graph from disk %s (%d tile(s)) in %.2fs",
            disk_path.name,
            len(sorted_tile_ids),
            time.perf_counter() - t0,
        )
        return graph, green_gdf

    def _save_cached_tile_graph(
        self,
        tile_dir: Path,
        sorted_tile_ids: tuple[tuple[int, int], ...],
        graph: nx.MultiDiGraph,
        green_gdf: gpd.GeoDataFrame,
    ) -> None:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        disk_path = self._tile_graph_cache_path(sorted_tile_ids)
        mem_key = self._memory_cache_key(sorted_tile_ids)
        manifest_mtime_ns = self._manifest_mtime_ns(tile_dir)
        payload = {
            "enrichment_version": ENRICHMENT_VERSION,
            "tile_ids": sorted_tile_ids,
            "manifest_mtime_ns": manifest_mtime_ns,
            "graph": graph,
            "green_gdf": green_gdf,
        }
        tmp_path = disk_path.with_suffix(".pkl.tmp")
        try:
            tmp_path.write_bytes(pickle.dumps(payload, protocol=pickle.HIGHEST_PROTOCOL))
            tmp_path.replace(disk_path)
        except Exception:  # noqa: BLE001
            if tmp_path.exists():
                tmp_path.unlink(missing_ok=True)
            raise

        with _ENRICHED_GRAPH_CACHE_LOCK:
            _ENRICHED_GRAPH_MEMORY_CACHE[mem_key] = (manifest_mtime_ns, graph, green_gdf)
            _ENRICHED_GRAPH_MEMORY_CACHE.move_to_end(mem_key)
            while len(_ENRICHED_GRAPH_MEMORY_CACHE) > _ENRICHED_GRAPH_MEMORY_MAX:
                _ENRICHED_GRAPH_MEMORY_CACHE.popitem(last=False)

    def _invalidate_cached_tile_graph(
        self,
        sorted_tile_ids: tuple[tuple[int, int], ...],
    ) -> None:
        disk_path = self._tile_graph_cache_path(sorted_tile_ids)
        mem_key = self._memory_cache_key(sorted_tile_ids)
        with _ENRICHED_GRAPH_CACHE_LOCK:
            _ENRICHED_GRAPH_MEMORY_CACHE.pop(mem_key, None)
        if disk_path.exists():
            disk_path.unlink(missing_ok=True)

    def load(
        self,
        center: Coordinate,
        radius_m: int,
        source: str = "auto",
        osm_file: Path | str | None = None,
        country_code: str | None = None,
        region: str | None = None,
        refresh_data: bool = False,
        progress_cb: Callable[[str, float, str], None] | None = None,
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
                if (
                    "green_share" not in sample_edge
                    or "unpaved" not in sample_edge
                    or "width_m" not in sample_edge
                ):
                    if progress_cb is not None:
                        enrich_graph_attributes(graph, green_gdf, progress_cb=progress_cb)
                    else:
                        enrich_graph_attributes(graph, green_gdf)
            if progress_cb is not None:
                progress_cb("graph", 1.0, "Mapa okolí byla už připravená")
            return graph, green_gdf

        graph: nx.MultiDiGraph | None = None
        green_gdf: gpd.GeoDataFrame | None = None

        if source in ("auto", "extract"):
            extract_path: Path | None = Path(osm_file) if osm_file else None
            region_slug: str | None = None
            region_label: str | None = None
            tile_dir: Path | None = None
            tiles_rebuilt = False

            if extract_path is None and self._extract_reader is None and not refresh_data:
                try:
                    reg_path, _ = resolve_geofabrik_region(country_code, region)
                    region_slug = reg_path.strip("/").replace("/", "_")
                    region_label = reg_path
                    candidate_dir = self._tile_store.tile_dir_for_slug(region_slug)
                    if self._tile_store.has_cache(candidate_dir):
                        tile_dir = candidate_dir
                except ValueError:
                    tile_dir = self._tile_store.find_tile_dir_for_area(center, radius_m)

            if tile_dir is None and extract_path is None:
                try:
                    reg_path, approx_size = resolve_geofabrik_region(country_code, region)
                    region_slug = reg_path.strip("/").replace("/", "_")
                    region_label = reg_path
                    if progress_cb is not None:
                        extract_path = self._downloader.ensure_extract(
                            reg_path,
                            approx_size=approx_size,
                            refresh=refresh_data,
                            progress_cb=progress_cb,
                        )
                    else:
                        extract_path = self._downloader.ensure_extract(
                            reg_path,
                            approx_size=approx_size,
                            refresh=refresh_data,
                        )
                except Exception as exc:  # noqa: BLE001
                    if source == "extract":
                        raise OverpassError(f"Local extract failed: {exc}") from exc
                    logger.info("Skipping local extract (%s); falling back to Overpass.", exc)

            if tile_dir is None and extract_path is not None:
                if self._extract_reader is not None:
                    logger.info(
                        "Building graph and green areas from local extract: %s", extract_path
                    )
                    if progress_cb is not None:
                        progress_cb("graph", 0.3, f"Reading local extract {extract_path.name}...")
                    graph, green_gdf = self._extract_reader.load(extract_path, center, radius_m)
                else:
                    tile_dir = self._tile_store.tile_dir_for(extract_path, slug=region_slug)
                    if refresh_data or not self._tile_store.is_valid(extract_path, tile_dir):
                        if progress_cb is not None:
                            self._tile_store.build(
                                extract_path,
                                tile_dir,
                                region_label=region_label or extract_path.name,
                                progress_cb=progress_cb,
                            )
                        else:
                            self._tile_store.build(
                                extract_path,
                                tile_dir,
                                region_label=region_label or extract_path.name,
                            )
                        tiles_rebuilt = True

            if tile_dir is not None:
                sorted_tile_ids = self._tile_store.tile_ids_for_area(center, radius_m)
                if tiles_rebuilt:
                    self._invalidate_cached_tile_graph(sorted_tile_ids)
                else:
                    cached = self._load_cached_tile_graph(tile_dir, sorted_tile_ids)
                    if cached is not None:
                        if progress_cb is not None:
                            progress_cb("graph", 1.0, "Mapa okolí byla už připravená")
                        return cached

                graph, green_gdf = self._tile_store.load_tiles_from_dir(
                    tile_dir,
                    center,
                    radius_m,
                    progress_cb=progress_cb,
                )
                assert green_gdf is not None
                if progress_cb is not None:
                    enrich_graph_attributes(graph, green_gdf, progress_cb=progress_cb)
                else:
                    enrich_graph_attributes(graph, green_gdf)
                self._save_cached_tile_graph(tile_dir, sorted_tile_ids, graph, green_gdf)
                return graph, green_gdf

        if graph is None:
            if source == "extract":
                raise OverpassError("No local OSM extract available for --source extract.")
            logger.info(
                "Overpass fallback: fetching walkable network and green areas (radius %d m)...",
                radius_m,
            )
            if progress_cb is not None:
                progress_cb(
                    "graph",
                    0.0,
                    f"Overpass fallback: fetching walkable network (radius {radius_m} m)...",
                )
                graph = self._overpass.fetch_walkable_graph(
                    center, radius_m, progress_cb=progress_cb
                )
                green_gdf = self._overpass.fetch_green_areas(
                    center, radius_m, progress_cb=progress_cb
                )
            else:
                graph = self._overpass.fetch_walkable_graph(center, radius_m)
                green_gdf = self._overpass.fetch_green_areas(center, radius_m)

        assert green_gdf is not None
        if progress_cb is not None:
            enrich_graph_attributes(graph, green_gdf, progress_cb=progress_cb)
        else:
            enrich_graph_attributes(graph, green_gdf)

        self._cache_dir.mkdir(parents=True, exist_ok=True)
        ox.save_graphml(graph, filepath=graph_cache)
        save_green_geojson(green_gdf, green_cache)
        return graph, green_gdf

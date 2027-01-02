"""Local OSM extract (Geofabrik PBF / OSM XML) reader, tile cache, and map loader."""
from __future__ import annotations

import atexit
import contextlib
import gc
import hashlib
import itertools
import json
import logging
import math
import os
import pickle
import tempfile
import threading
import time
from collections import Counter, OrderedDict, defaultdict
from collections.abc import Callable, Iterator, Sequence
from pathlib import Path
from typing import Any, NamedTuple

import geopandas as gpd
import networkx as nx
import osmium
import platformdirs
import pyarrow as pa
import pyarrow.parquet as pq
import shapely
from app_kit.files import sha256_file
from polite_fetch import FetchError
from rich.console import Console
from rich.progress import (
    BarColumn,
    MofNCompleteColumn,
    Progress,
    SpinnerColumn,
    TextColumn,
    TimeElapsedColumn,
    TimeRemainingColumn,
)

from garmin_routes import net, rules
from garmin_routes.config import (
    GEOFABRIK_BASE_URL,
    GEOFABRIK_REGIONS,
    GREEN_TAGS,
    normalize_tag_values,
)
from garmin_routes.exceptions import OverpassError
from garmin_routes.geometry import haversine
from garmin_routes.graph_build import (
    KEEP_WAY_KEYS,
    Area,
    MapFeatures,
    MotorNode,
    build_graph,
    motor_nodes_of_way,
)
from garmin_routes.models import Coordinate
from garmin_routes.naming import Landmark
from garmin_routes.osm import (
    ENRICHMENT_VERSION,
    OverpassClient,
    empty_green_gdf,
    enrich_graph_attributes,
    filter_polygon_gdf,
    get_cache_dir,
    load_graph,
    load_green_geojson,
    make_cache_key,
    save_graph,
    save_green_geojson,
)

logger = logging.getLogger(__name__)

TILE_DEG = 0.25
_TILE_CACHE_VERSION = 7  # v2: width tags; v3: context points; v4: named landmarks;
# v5-6: raw access and level tags, tagged areas, barriers and motor-road nodes for rules.py;
# v7: marked trails on ways, ponds and lakes among the areas.
# Cached graphs depend on how they are enriched and on the rules they were built under.
_GRAPH_VERSION = ENRICHMENT_VERSION * 1000 + rules.RULES_VERSION
_AREA_BUFFER_LIMIT = 20_000
_WAY_BUFFER_LIMIT = 100_000
_GREEN_BUFFER_LIMIT = 40_000
_ENRICHED_GRAPH_MEMORY_MAX = 2
_ENRICHED_GRAPH_CACHE_LOCK = threading.Lock()
_ENRICHED_GRAPH_MEMORY_CACHE: OrderedDict[
    tuple[str, tuple[tuple[int, int], ...], int, str],
    tuple[int | tuple[int | None, ...] | None, nx.MultiDiGraph, gpd.GeoDataFrame],
] = OrderedDict()

_GREEN_TAG_SETS: dict[str, frozenset[str]] = {
    k: frozenset(v) for k, v in GREEN_TAGS.items()
}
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
        # Added without a new tile version: older tiles lack it and the rule waits for a rebuild.
        pa.field("motorroad", pa.string()),
        pa.field("marked_trail", pa.string()),
    ]
)
_TAGGED_POLYGON_SCHEMA = pa.schema(
    [pa.field("poly_id", pa.int64()), pa.field("wkb", pa.binary()), pa.field("tags", pa.string())]
)
_TAGGED_NODE_SCHEMA = pa.schema([pa.field("node_id", pa.int64()), pa.field("tags", pa.string())])
_MOTOR_SCHEMA = pa.schema(
    [
        pa.field("node_id", pa.int64()),
        pa.field("lon", pa.float64()),
        pa.field("lat", pa.float64()),
        pa.field("kind", pa.string()),
        pa.field("level", pa.int32()),
        pa.field("ends", pa.int32()),
    ]
)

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
        return cleaned, "velikost neznámá"

    if country_code:
        key = country_code.strip().lower()
        if key in GEOFABRIK_REGIONS:
            return GEOFABRIK_REGIONS[key]

    supported = ", ".join(sorted(GEOFABRIK_REGIONS))
    raise ValueError(
        f"Cannot determine Geofabrik region for country_code={country_code!r}. "
        f"Built-in codes: {supported}. Pass --region (e.g. 'europe/france') or --osm-file."
    )


_MAX_EXTRACT_BYTES = 64 * 1024**3  # sanity limit; the biggest regional extracts are tens of GB


class GeofabrikDownloader:
    """Downloads and caches Geofabrik .osm.pbf extracts in the user data directory."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        base_url: str = GEOFABRIK_BASE_URL,
    ) -> None:
        self._data_dir = get_data_dir(data_dir)
        self._base_url = base_url.rstrip("/")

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
                progress_cb("data_download", 1.0, f"Data země {slug} už jsou stažená")
            return target

        url = f"{self._base_url}/{region_path.strip('/')}-latest.osm.pbf"
        size_hint = f" ({approx_size})" if approx_size else ""
        logger.info("Downloading Geofabrik extract%s from %s ...", size_hint, url)
        if progress_cb is not None:
            progress_cb(
                "data_download",
                0.0,
                f"Stahuji data země {slug}{size_hint}, mapa se z nich připraví jen jednou "
                "(asi 20 minut)…",
            )

        self._data_dir.mkdir(parents=True, exist_ok=True)
        last_reported = 0.0

        def on_progress(done: int, total: int) -> None:
            nonlocal last_reported
            if progress_cb is None:
                return
            if total:
                frac = min(1.0, done / total)
                if frac - last_reported >= 0.05:
                    last_reported = frac
                    progress_cb(
                        "data_download",
                        frac,
                        f"Stahuji data země {slug}{size_hint}: {frac * 100:.0f} %…",
                    )

        try:
            # refresh: the server is asked (ETag), a 304 keeps the file; else the file is the cache.
            net.fetcher().download(
                url, target, max_bytes=_MAX_EXTRACT_BYTES, on_progress=on_progress
            )
        except FetchError as exc:
            raise RuntimeError(_download_error_message(slug, exc)) from exc
        if progress_cb is not None:
            progress_cb("data_download", 1.0, f"Data země {slug} jsou stažená")
        return target


def _download_record(extract: Path) -> dict[str, Any]:
    """What polite-fetch wrote about its download of `extract` ({} when it did not download it)."""
    try:
        record = json.loads(extract.with_name(extract.name + ".meta.json").read_text("utf-8"))
        size = extract.stat().st_size
    except (OSError, ValueError):
        return {}
    # Another file put in the place of the downloaded one is not ours.
    ours = (
        isinstance(record, dict)
        and record.get("size") == size
        and str(record.get("url")).replace("/", "_").endswith(f"_{extract.name}")
    )
    return record if ours else {}


def discard_built_extract(extract: Path, tile_dir: Path) -> bool:
    """Delete a downloaded extract once its tiles are complete; True when it is gone.

    Hundreds of MB that nothing reads again: the manifest keeps its date, size and checksum.
    A file the app did not download stays (--osm-file, or an extract somebody copied into the
    data folder), and so does one whose checksum the manifest does not keep. Call it only under
    the country's build lock: another process may be reading the file.
    """
    try:
        manifest = json.loads((tile_dir / "manifest.json").read_text(encoding="utf-8"))
        stat = extract.stat()
    except (OSError, ValueError):
        return False
    if (
        not _download_record(extract)
        or not manifest.get("pbf_sha256")
        or manifest.get("pbf_size") != stat.st_size
        or manifest.get("pbf_mtime_ns") != stat.st_mtime_ns
    ):
        return False
    try:
        extract.unlink()
        extract.with_name(extract.name + ".meta.json").unlink(missing_ok=True)
    except OSError:
        # Held open by another program: the map is ready all the same, the next build tries again.
        logger.warning("The extract %s could not be deleted", extract, exc_info=True)
        return False
    logger.info("Deleted the extract %s, its tiles are built", extract)
    return True


@contextlib.contextmanager
def _build_turn(
    tiles_dir: Path, slug: str, progress_cb: Callable[[str, float, str], None] | None
) -> Iterator[None]:
    """Hold the country's build lock; says so when another process has it and we wait."""
    # Here, not at the top: garmin_routes.api imports this module.
    from garmin_routes.api.locks import build_lock_free, country_build_lock

    if not build_lock_free(tiles_dir, slug):
        logger.info("Another process is preparing the map of %s, waiting for it...", slug)
        if progress_cb is not None:
            progress_cb("graph", 0.0, "Mapu země právě připravuje jiný běh, čekám na něj…")
    with country_build_lock(tiles_dir, slug):
        yield


def _download_error_message(slug: str, exc: FetchError) -> str:
    """A reason for the user (Czech) instead of the library's technical text."""
    reasons = {
        "robots": "server Geofabrik neumožňuje automatické stahování (robots.txt)",
        "dns": "adresa serveru Geofabrik se nedá přeložit, zkontrolujte připojení k internetu",
        "timeout": "server Geofabrik neodpověděl včas",
        "network": "spojení se serverem Geofabrik se přerušilo",
        "rate_limited": "server Geofabrik chce chvíli počkat, zkuste to za chvíli",
        "too_large": "soubor je větší, než je rozumné stahovat",
    }
    return f"Mapu {slug} se nepodařilo stáhnout: {reasons.get(exc.kind, str(exc))}."


def _grouped(count: int) -> str:
    """A number as Czech writes it: 25 000 (with a no-break space)."""
    return f"{count:,}".replace(",", "\u00a0")


def _is_green_tags(tags: dict[str, str]) -> bool:
    for key, allowed in _GREEN_TAG_SETS.items():
        val = tags.get(key)
        if val and any(token in allowed for token in normalize_tag_values(val)):
            return True
    return False


def _trail_way_ids(osm_path: Path) -> set[int]:
    """Ids of the ways of marked hiking and walking trails (route relations) in the file."""
    found: set[int] = set()
    relations = (
        osmium.FileProcessor(str(osm_path))
        .with_filter(osmium.filter.EntityFilter(osmium.osm.RELATION))
        .with_filter(osmium.filter.KeyFilter("route"))
    )
    for relation in relations:
        if rules.is_trail_relation({t.k: t.v for t in relation.tags}):
            found.update(int(m.ref) for m in relation.members if m.type == "w")
    return found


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


_CROSSING_KINDS = frozenset({"crossing", "traffic_signals"})


_NODE_INDEX_PREFIX = "garmin-routes-node-index-"


def _remove_quietly(*paths: Path) -> None:
    """Delete temporary files; one still held open (Windows) stays until the next build."""
    for path in paths:
        try:
            path.unlink(missing_ok=True)
        except OSError:
            logger.debug("Temporary file %s could not be removed yet", path)


def _rule_tags_json(tags: dict[str, str], keys: tuple[str, ...]) -> str:
    return json.dumps({k: tags[k] for k in keys if tags.get(k)}, ensure_ascii=False)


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


def _polygon_parts(geom: Any) -> list[shapely.Polygon]:
    """The polygons of a geometry; make_valid may leave lines and points beside them."""
    if isinstance(geom, shapely.Polygon):
        return [] if geom.is_empty else [geom]
    return [p for part in getattr(geom, "geoms", ()) for p in _polygon_parts(part)]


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
        polys.extend(_polygon_parts(poly))
    return polys


def _tile_set_cache_key(
    sorted_tile_ids: tuple[tuple[int, int], ...],
    enrichment_version: int = _GRAPH_VERSION,
    source: str | None = None,
) -> str:
    """Name of the cached graph of these tiles; `source` says whose tiles (a border runs through
    some of them, and each country has its own). None: the name used before that was told."""
    parts: dict[str, Any] = {"tiles": sorted_tile_ids, "v": enrichment_version}
    if source is not None:
        parts["source"] = source
    payload = json.dumps(parts, separators=(",", ":"))
    digest = hashlib.sha256(payload.encode("utf-8")).hexdigest()[:16]
    return f"tiles_v{enrichment_version}_{digest}"


class OsmTileStore:
    """Builds and reads persistent 0.25-degree Parquet/GeoParquet tiles for an OSM extract."""

    def __init__(
        self,
        data_dir: Path | str | None = None,
        tile_deg: float = TILE_DEG,
    ) -> None:
        self._data_dir = get_data_dir(data_dir)
        self._tile_deg = tile_deg
        # Node indexes of a finished build that could not be removed while it ran.
        _remove_quietly(*Path(tempfile.gettempdir()).glob(f"{_NODE_INDEX_PREFIX}*.idx"))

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
        """Return the valid tile directory covering center +/- radius_m best, if any."""
        found = self.tile_dirs_for_area(center, radius_m)
        return found[0] if found else None

    def tile_dirs_for_area(self, center: Coordinate, radius_m: int) -> list[Path]:
        """Every valid tile directory with ways near center, the one with most tiles first."""
        tiles_root = self._data_dir / "tiles"
        if not tiles_root.is_dir():
            return []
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
        found: list[tuple[int, Path]] = []
        for candidate in sorted(tiles_root.iterdir()):
            if not candidate.is_dir() or not self.has_cache(candidate):
                continue
            hits = sum(
                1 for ty, tx in tiles if (candidate / f"ways_{ty}_{tx}.parquet").is_file()
            )
            if hits:
                found.append((hits, candidate))
        return [tile_dir for _, tile_dir in sorted(found, key=lambda row: -row[0])]

    def is_valid(self, osm_path: Path, tile_dir: Path) -> bool:
        """Check whether tile_dir has a complete tile cache matching osm_path.

        An extract deleted after the build (discard_built_extract) cannot be newer than its
        tiles, so they are judged by themselves.
        """
        manifest_path = self._manifest_path(tile_dir)
        if not manifest_path.exists():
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
        try:
            stat = osm_path.stat()
        except FileNotFoundError:
            return self.has_cache(tile_dir)
        return (
            manifest.get("pbf_size") == stat.st_size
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
                f"({label}, asi 20 minut)…",
            )
        elif progress_cb is not None:
            progress_cb(
                "tile_build",
                0.0,
                f"Stavím mapu {label} (jen při prvním použití země, asi 20 minut)…",
            )

        way_buffers: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        way_part_counts: Counter[tuple[int, int]] = Counter()
        green_buffers: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        green_part_counts: Counter[tuple[int, int]] = Counter()
        landmark_rows: list[dict[str, Any]] = []
        lm_seq = itertools.count(1)

        motor_rows: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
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
            trail_ways = _trail_way_ids(osm_path)
            ways_task = progress.add_task("1/3 Scanning walkable ways (0)...", total=None)
            # Node locations of a whole country take gigabytes: keep them in a file, not in RAM.
            # The reader of areas keeps its file open until the program ends (Windows will not
            # delete it before), so the files live in the temporary folder, are removed when
            # the program exits, and what an earlier run left behind is removed here.
            index_dir = Path(tempfile.gettempdir())
            _remove_quietly(*index_dir.glob(f"{_NODE_INDEX_PREFIX}*.idx"))
            stamp = f"{os.getpid()}-{time.monotonic_ns()}"
            node_index = index_dir / f"{_NODE_INDEX_PREFIX}{stamp}-ways.idx"
            area_index = index_dir / f"{_NODE_INDEX_PREFIX}{stamp}-areas.idx"
            atexit.register(_remove_quietly, node_index, area_index)
            way_proc = (
                osmium.FileProcessor(str(osm_path))
                .with_locations(f"sparse_file_array,{node_index}")
                .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
                .with_filter(osmium.filter.KeyFilter("highway"))
            )
            for w in way_proc:
                tags = {t.k: t.v for t in w.tags}
                walkable = rules.could_be_walkable(tags)
                if not walkable and rules.motor_road_kind(tags) is None:
                    continue
                nodes = [
                    (int(n.ref), float(n.location.lon), float(n.location.lat))
                    for n in w.nodes
                    if n.location.valid()
                ]
                if len(nodes) < 2:
                    continue
                for m in motor_nodes_of_way(nodes, tags):
                    motor_rows[_tile_indices(m.lat, m.lon, self._tile_deg)].append(
                        {"node_id": m.node_id, "lon": m.lon, "lat": m.lat,
                         "kind": m.kind, "level": m.level, "ends": m.ends}
                    )
                if not walkable:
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
                    "motorroad": tags.get("motorroad"),
                    "marked_trail": "yes" if way_id in trail_ways else None,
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
                            f"Stavím mapu {label}: zpracováno {_grouped(way_count)} cest "
                            "(celkem asi 20 minut)…",
                        )
                if buffered_ways >= _WAY_BUFFER_LIMIT:
                    self._flush_way_buffers(way_buffers, way_part_counts, tile_dir)
                    buffered_ways = 0

            self._flush_way_buffers(way_buffers, way_part_counts, tile_dir)
            for (ty, tx), rows in motor_rows.items():
                pq.write_table(
                    pa.Table.from_pylist(rows, schema=_MOTOR_SCHEMA),
                    tile_dir / f"motor_{ty}_{tx}.parquet",
                    compression="zstd",
                )
            motor_rows.clear()
            progress.update(
                ways_task,
                description=f"1/3 Scanned walkable ways ({way_count:,})",
            )

            green_task = progress.add_task("2/3 Scanning green polygons (0)...", total=None)
            poly_id_seq = 0
            area_seq = 0
            area_parts = 0
            area_rows: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
            buffered_areas = 0
            area_keys = (
                set(GREEN_TAGS.keys()) | set(_AREA_LANDMARK_KEYS) | set(rules.AREA_FILTER_KEYS)
            )
            del way_proc
            _remove_quietly(node_index)
            area_proc = (
                osmium.FileProcessor(str(osm_path))
                .with_locations(f"sparse_file_array,{area_index}")
                .with_areas()
                .with_filter(osmium.filter.EntityFilter(osmium.osm.AREA))
                .with_filter(osmium.filter.KeyFilter(*area_keys))
            )
            for area in area_proc:
                tags = {t.k: t.v for t in area.tags}
                is_green = _is_green_tags(tags)
                lm_category = _landmark_category(tags, "area") if tags.get("name") else None
                is_ruled = rules.area_candidate(tags)
                if not is_green and lm_category is None and not is_ruled:
                    continue
                for poly in _extract_area_polygons(area):
                    if is_ruled:
                        area_seq += 1
                        minx, miny, maxx, maxy = poly.bounds
                        area_row = {
                            "poly_id": area_seq,
                            "wkb": shapely.to_wkb(poly),
                            "tags": _rule_tags_json(tags, rules.AREA_RULE_KEYS),
                        }
                        for tile in _tiles_for_bbox(miny, maxy, minx, maxx, self._tile_deg):
                            area_rows[tile].append(area_row)
                            buffered_areas += 1
                        if buffered_areas >= _AREA_BUFFER_LIMIT:
                            self._write_area_parts(area_rows, area_parts, tile_dir)
                            area_parts += 1
                            buffered_areas = 0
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
                                    f"Stavím mapu {label}: zpracováno {_grouped(green_count)} "
                                    "zelených ploch (celkem asi 20 minut)…",
                                )
                        if buffered_greens >= _GREEN_BUFFER_LIMIT:
                            self._flush_green_buffers(green_buffers, green_part_counts, tile_dir)
                            buffered_greens = 0
                    if lm_category is not None:
                        landmark_rows.append(
                            _landmark_row(next(lm_seq), "area", lm_category, tags, poly)
                        )

            self._flush_green_buffers(green_buffers, green_part_counts, tile_dir)
            self._write_area_parts(area_rows, area_parts, tile_dir)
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
        del area_proc
        gc.collect()
        _remove_quietly(node_index, area_index)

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
                        f"Dokončuji mapu {label} ({tile_idx} z {len(all_tiles)} dílů)…",
                    )

        stat = osm_path.stat()
        manifest = {
            "version": _TILE_CACHE_VERSION,
            "tile_deg": self._tile_deg,
            "pbf_path": str(osm_path),
            "pbf_size": stat.st_size,
            "pbf_mtime_ns": stat.st_mtime_ns,
            # The extract may be deleted after the build: this is what stays of it.
            "pbf_sha256": sha256_file(osm_path),
            "pbf_date": _download_record(osm_path).get("last_modified"),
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
            progress_cb("tile_build", 1.0, f"Mapa {label} je hotová")
        return tile_dir

    @staticmethod
    def _write_area_parts(
        area_rows: dict[tuple[int, int], list[dict[str, Any]]], part: int, tile_dir: Path
    ) -> None:
        """Write the buffered rule areas as areas_<ty>_<tx>_p<part>.parquet and empty the buffer."""
        for (ty, tx), rows in area_rows.items():
            pq.write_table(
                pa.Table.from_pylist(rows, schema=_TAGGED_POLYGON_SCHEMA),
                tile_dir / f"areas_{ty}_{tx}_p{part}.parquet",
                compression="zstd",
            )
        area_rows.clear()

    def load_features(self, tile_dir: Path, tiles: Sequence[tuple[int, int]]) -> MapFeatures:
        """What the rules need besides the ways: areas, barriers, motor roads, crossings."""
        features = MapFeatures()
        seen_areas: set[int] = set()
        for ty, tx in tiles:
            for area_file in sorted(tile_dir.glob(f"areas_{ty}_{tx}_p*.parquet")):
                for row in pq.read_table(area_file).to_pylist():
                    if row["poly_id"] not in seen_areas:
                        seen_areas.add(row["poly_id"])
                        features.areas.append(
                            Area(shapely.from_wkb(row["wkb"]), json.loads(row["tags"]))
                        )
            barrier_file = tile_dir / f"barriers_{ty}_{tx}.parquet"
            if barrier_file.exists():
                for row in pq.read_table(barrier_file).to_pylist():
                    features.barriers[int(row["node_id"])] = json.loads(row["tags"])
            motor_file = tile_dir / f"motor_{ty}_{tx}.parquet"
            if motor_file.exists():
                features.motor_nodes.extend(
                    MotorNode(**row) for row in pq.read_table(motor_file).to_pylist()
                )
            context_file = tile_dir / f"context_{ty}_{tx}.parquet"
            if context_file.exists():
                features.crossings.extend(
                    (int(row["node_id"]), row["lon"], row["lat"])
                    for row in pq.read_table(context_file).to_pylist()
                    if row["kind"] in _CROSSING_KINDS
                )
        return features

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
                "tile_build", 0.62, f"Stavím mapu {label}: hledám přechody a křížení…"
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
        barriers_by_tile: dict[tuple[int, int], list[dict[str, Any]]] = defaultdict(list)
        count = 0
        for node in node_proc:
            if not node.location.valid():
                continue
            tags = {t.k: t.v for t in node.tags}
            lon, lat = float(node.location.lon), float(node.location.lat)
            if rules.barrier_candidate(tags):
                barriers_by_tile[_tile_indices(lat, lon, self._tile_deg)].append(
                    {
                        "node_id": int(node.id),
                        "tags": _rule_tags_json(tags, rules.BARRIER_RULE_KEYS),
                    }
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
        for (ty, tx), rows in barriers_by_tile.items():
            table = pa.Table.from_pylist(rows, schema=_TAGGED_NODE_SCHEMA)
            pq.write_table(table, tile_dir / f"barriers_{ty}_{tx}.parquet", compression="zstd")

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
        return self.load_tiles_from_dirs([tile_dir], center, radius_m, progress_cb)

    def load_tiles_from_dirs(
        self,
        tile_dirs: Sequence[Path],
        center: Coordinate,
        radius_m: int,
        progress_cb: Callable[[str, float, str], None] | None = None,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        """One map from the tiles of several countries.

        A way over the border, and what lies just behind it, is in the tiles of both countries
        (whole, with the same ids): it is taken once.
        """
        t0 = time.perf_counter()
        tiles = self.tile_ids_for_area(center, radius_m)
        logger.info("Loading %d map tile(s) around %.4f, %.4f", len(tiles), center.lat, center.lon)
        if progress_cb is not None:
            progress_cb("graph", 0.2, f"Načítám mapu okolí (počet dílů: {len(tiles)})…")

        seen_way_ids: set[int] = set()
        ways: list[tuple[list[tuple[int, float, float]], dict[str, str]]] = []

        for tile_dir, (ty, tx) in itertools.product(tile_dirs, tiles):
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
                tags = {k: row[k] for k in KEEP_WAY_KEYS if row.get(k) is not None}
                tags["way_id"] = str(way_id)
                ways.append((nodes, tags))

        features = _merge_features([self.load_features(d, tiles) for d in tile_dirs])
        graph = build_graph(ways, features=features)

        green_frames: list[gpd.GeoDataFrame] = []
        for tile_dir, (ty, tx) in itertools.product(tile_dirs, tiles):
            green_file = tile_dir / f"green_{ty}_{tx}.parquet"
            if not green_file.exists():
                continue
            gdf = gpd.read_parquet(green_file)
            if len(gdf) > 0:
                if "poly_id" in gdf.columns:  # numbered from one in every country
                    gdf["poly_id"] = [f"{tile_dir.name}:{pid}" for pid in gdf["poly_id"]]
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
            progress_cb("graph", 0.7, f"Mapa okolí sestavená za {elapsed:.0f} s")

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


def _merge_features(parts: Sequence[MapFeatures]) -> MapFeatures:
    """What the rules look at, from several countries: what is in more than one counts once."""
    if len(parts) == 1:
        return parts[0]
    merged = MapFeatures()
    areas: dict[tuple[bytes, str], Area] = {}
    motor: dict[tuple[int, str, int], list[MotorNode]] = {}
    for part in parts:
        for area in part.areas:
            key = (shapely.to_wkb(area.geom), json.dumps(area.tags, sort_keys=True))
            areas.setdefault(key, area)
        merged.barriers.update(part.barriers)
        here: dict[tuple[int, str, int], list[MotorNode]] = defaultdict(list)
        for node in part.motor_nodes:
            here[(node.node_id, node.kind, node.level)].append(node)
        for node_key, nodes in here.items():
            # The ends at a node are added up: a country that knows only some of its roads
            # must not add to the one that knows them all.
            if sum(n.ends for n in nodes) > sum(n.ends for n in motor.get(node_key, ())):
                motor[node_key] = nodes
    merged.areas = list(areas.values())
    merged.motor_nodes = [node for nodes in motor.values() for node in nodes]
    merged.crossings = list(dict.fromkeys(c for part in parts for c in part.crossings))
    return merged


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

        features = MapFeatures()
        ways: list[tuple[list[tuple[int, float, float]], dict[str, str]]] = []
        trail_ways = _trail_way_ids(path)
        way_proc = (
            osmium.FileProcessor(str(path))
            .with_locations()
            .with_filter(osmium.filter.EntityFilter(osmium.osm.WAY))
            .with_filter(osmium.filter.KeyFilter("highway"))
        )
        for w in way_proc:
            tags = {t.k: t.v for t in w.tags}
            walkable = rules.could_be_walkable(tags)
            if not walkable and rules.motor_road_kind(tags) is None:
                continue
            nodes = [
                (int(n.ref), float(n.location.lon), float(n.location.lat))
                for n in w.nodes
                if n.location.valid()
            ]
            if len(nodes) < 2:
                continue
            features.motor_nodes.extend(motor_nodes_of_way(nodes, tags))
            if walkable and any(
                min_lon <= lon <= max_lon and min_lat <= lat <= max_lat for _, lon, lat in nodes
            ):
                if int(w.id) in trail_ways:
                    tags["marked_trail"] = "yes"
                ways.append((nodes, {**tags, "way_id": str(int(w.id))}))

        node_proc = (
            osmium.FileProcessor(str(path))
            .with_filter(osmium.filter.EntityFilter(osmium.osm.NODE))
            .with_filter(osmium.filter.KeyFilter("barrier", "highway", "crossing"))
        )
        for node in node_proc:
            tags = {t.k: t.v for t in node.tags}
            if rules.barrier_candidate(tags):
                features.barriers[int(node.id)] = tags
            if _context_kind(tags) in _CROSSING_KINDS and node.location.valid():
                features.crossings.append(
                    (int(node.id), float(node.location.lon), float(node.location.lat))
                )

        green_polys: list[shapely.Polygon] = []
        area_proc = (
            osmium.FileProcessor(str(path))
            .with_areas()
            .with_filter(osmium.filter.EntityFilter(osmium.osm.AREA))
            .with_filter(osmium.filter.KeyFilter(*GREEN_TAGS.keys(), *rules.AREA_FILTER_KEYS))
        )
        for area in area_proc:
            tags = {t.k: t.v for t in area.tags}
            is_green, is_ruled = _is_green_tags(tags), rules.area_candidate(tags)
            if not is_green and not is_ruled:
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
                    if is_ruled:
                        features.areas.append(Area(poly, tags))

        graph = build_graph(ways, center, pad_m, features=features)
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

    def tiles_ready(self, country_code: str | None) -> bool:
        """True when the country's tile cache is built, so a load needs no long build first."""
        try:
            region_path, _ = resolve_geofabrik_region(country_code, None)
        except ValueError:
            return False
        slug = region_path.strip("/").replace("/", "_")
        return self._tile_store.has_cache(self._tile_store.tile_dir_for_slug(slug))

    def _tile_graph_cache_path(
        self,
        sorted_tile_ids: tuple[tuple[int, int], ...],
        source: str | None,
    ) -> Path:
        key = _tile_set_cache_key(sorted_tile_ids, _GRAPH_VERSION, source)
        return self._cache_dir / f"{key}.pkl"

    @staticmethod
    def _manifest_mtime_ns(tile_dirs: Sequence[Path]) -> int | tuple[int | None, ...] | None:
        """When the tiles were built; one number for one country."""

        def built(tile_dir: Path) -> int | None:
            try:
                return (tile_dir / "manifest.json").stat().st_mtime_ns
            except OSError:
                return None

        return built(tile_dirs[0]) if len(tile_dirs) == 1 else tuple(map(built, tile_dirs))

    @staticmethod
    def _source_name(tile_dirs: Sequence[Path]) -> str:
        return "+".join(tile_dir.name for tile_dir in tile_dirs)

    def _memory_cache_key(
        self,
        sorted_tile_ids: tuple[tuple[int, int], ...],
        source: str,
    ) -> tuple[str, tuple[tuple[int, int], ...], int, str]:
        return (str(self._cache_dir.resolve()), sorted_tile_ids, _GRAPH_VERSION, source)

    def _load_cached_tile_graph(
        self,
        tile_dirs: Sequence[Path],
        sorted_tile_ids: tuple[tuple[int, int], ...],
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame] | None:
        named_path = self._tile_graph_cache_path(sorted_tile_ids, self._source_name(tile_dirs))
        disk_path = named_path
        if not disk_path.is_file() and len(tile_dirs) == 1:
            # Saved before the country was in the name: the build time of its tiles says whose
            # it is.
            disk_path = self._tile_graph_cache_path(sorted_tile_ids, None)
        mem_key = self._memory_cache_key(sorted_tile_ids, self._source_name(tile_dirs))
        manifest_mtime_ns = self._manifest_mtime_ns(tile_dirs)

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
            payload.get("enrichment_version") != _GRAPH_VERSION
            or tuple(tuple(t) for t in payload.get("tile_ids", ())) != sorted_tile_ids
            or payload.get("manifest_mtime_ns") != manifest_mtime_ns
        ):
            return None

        graph = payload.get("graph")
        green_gdf = payload.get("green_gdf")
        if not isinstance(graph, nx.MultiDiGraph) or not isinstance(green_gdf, gpd.GeoDataFrame):
            return None
        if disk_path != named_path:
            with contextlib.suppress(OSError):  # it is found under the old name next time too
                disk_path.replace(named_path)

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
        tile_dirs: Sequence[Path],
        sorted_tile_ids: tuple[tuple[int, int], ...],
        graph: nx.MultiDiGraph,
        green_gdf: gpd.GeoDataFrame,
    ) -> None:
        self._cache_dir.mkdir(parents=True, exist_ok=True)
        disk_path = self._tile_graph_cache_path(sorted_tile_ids, self._source_name(tile_dirs))
        mem_key = self._memory_cache_key(sorted_tile_ids, self._source_name(tile_dirs))
        manifest_mtime_ns = self._manifest_mtime_ns(tile_dirs)
        payload = {
            "enrichment_version": _GRAPH_VERSION,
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
        tile_dirs: Sequence[Path],
        sorted_tile_ids: tuple[tuple[int, int], ...],
    ) -> None:
        disk_path = self._tile_graph_cache_path(sorted_tile_ids, self._source_name(tile_dirs))
        mem_key = self._memory_cache_key(sorted_tile_ids, self._source_name(tile_dirs))
        with _ENRICHED_GRAPH_CACHE_LOCK:
            _ENRICHED_GRAPH_MEMORY_CACHE.pop(mem_key, None)
        if disk_path.exists():
            disk_path.unlink(missing_ok=True)

    def _overpass_cache_paths(
        self, center: Coordinate, radius_m: int, named: bool = True
    ) -> tuple[Path, Path]:
        """Files of a map from Overpass: (graph, green areas).

        named=False: as they were called before the source was in the name. Only maps from
        Overpass were ever saved this way.
        """
        # Graphs built under older routing rules are never reused.
        key = f"{make_cache_key(center, radius_m)}_r{rules.RULES_VERSION}"
        key += "_overpass" if named else ""
        return self._cache_dir / f"{key}.graphml", self._cache_dir / f"{key}_green.geojson"

    def _load_overpass_map(
        self,
        center: Coordinate,
        radius_m: int,
        progress_cb: Callable[[str, float, str], None] | None,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame] | None:
        """The map Overpass gave for this start and radius before, or None."""
        for named in (True, False):
            graph_cache, green_cache = self._overpass_cache_paths(center, radius_m, named)
            if graph_cache.exists() and green_cache.exists():
                break
        else:
            return None
        logger.info("Loading cached map: %s", graph_cache)
        graph = load_graph(graph_cache)
        green_gdf = load_green_geojson(green_cache)
        if graph.number_of_edges() > 0:
            sample_edge = next(iter(graph.edges(data=True)))[2]
            if (
                "green_share" not in sample_edge
                or "unpaved" not in sample_edge
                or "width_m" not in sample_edge
            ):
                enrich_graph_attributes(graph, green_gdf, progress_cb=progress_cb)
        if progress_cb is not None:
            progress_cb("graph", 1.0, "Mapa okolí byla už připravená")
        return graph, green_gdf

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
        neighbours: bool = False,
    ) -> tuple[nx.MultiDiGraph, gpd.GeoDataFrame]:
        """Load and enrich graph + green areas according to the selected source strategy.

        neighbours: where the area reaches into other countries whose tiles are ready, their
        side belongs to the map too (only together with the tiles of a country).
        """
        if source == "overpass" and not refresh_data:
            cached_map = self._load_overpass_map(center, radius_m, progress_cb)
            if cached_map is not None:
                return cached_map

        graph: nx.MultiDiGraph | None = None
        green_gdf: gpd.GeoDataFrame | None = None

        if source in ("auto", "extract"):
            extract_path: Path | None = Path(osm_file) if osm_file else None
            region_slug: str | None = None
            region_label: str | None = None
            tile_dir: Path | None = None
            tiles_rebuilt = False
            if extract_path is not None and not extract_path.exists():
                # Tiles outlive a downloaded extract; a file the user names has to be there.
                raise FileNotFoundError(f"OSM extract not found: {extract_path}")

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

            if source == "auto" and tile_dir is None and extract_path is None and not refresh_data:
                # No country map at hand: what Overpass once gave is better than a long build.
                cached_map = self._load_overpass_map(center, radius_m, progress_cb)
                if cached_map is not None:
                    return cached_map

            # From the download to the tiles nobody else may build this country: whoever finishes
            # deletes the extract (discard_built_extract). A caller may hold the lock already.
            with contextlib.ExitStack() as lock:
                if extract_path is not None and _download_record(extract_path):
                    slug = extract_path.name.removesuffix("-latest.osm.pbf")
                    lock.enter_context(
                        _build_turn(extract_path.parent / "tiles", slug, progress_cb)
                    )
                    if not extract_path.exists():
                        raise FileNotFoundError(f"OSM extract not found: {extract_path}")

                if tile_dir is None and extract_path is None:
                    try:
                        reg_path, approx_size = resolve_geofabrik_region(country_code, region)
                        region_slug = reg_path.strip("/").replace("/", "_")
                        region_label = reg_path
                        tiles = self._tile_store.tile_dir_for_slug(region_slug)
                        lock.enter_context(_build_turn(tiles.parent, region_slug, progress_cb))
                        if (
                            self._extract_reader is None
                            and not refresh_data
                            and self._tile_store.has_cache(tiles)
                        ):
                            tile_dir = tiles  # built while this process waited
                        elif progress_cb is not None:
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
                            progress_cb("graph", 0.3, f"Čtu mapový soubor {extract_path.name}…")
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
                            if osm_file is None:
                                discard_built_extract(extract_path, tile_dir)

            if tile_dir is not None:
                sorted_tile_ids = self._tile_store.tile_ids_for_area(center, radius_m)
                tile_dirs = [tile_dir]
                if neighbours and osm_file is None:
                    countries = {path.strip("/").replace("/", "_")
                                 for path, _ in GEOFABRIK_REGIONS.values()}  # fmt: skip
                    tile_dirs += sorted(
                        d
                        for d in self._tile_store.tile_dirs_for_area(center, radius_m)
                        if d != tile_dir and d.name in countries
                    )
                if tiles_rebuilt:
                    self._invalidate_cached_tile_graph(tile_dirs, sorted_tile_ids)
                else:
                    cached = self._load_cached_tile_graph(tile_dirs, sorted_tile_ids)
                    if cached is not None:
                        if progress_cb is not None:
                            progress_cb("graph", 1.0, "Mapa okolí byla už připravená")
                        return cached

                graph, green_gdf = self._tile_store.load_tiles_from_dirs(
                    tile_dirs,
                    center,
                    radius_m,
                    progress_cb=progress_cb,
                )
                assert green_gdf is not None
                if progress_cb is not None:
                    enrich_graph_attributes(graph, green_gdf, progress_cb=progress_cb)
                else:
                    enrich_graph_attributes(graph, green_gdf)
                self._save_cached_tile_graph(tile_dirs, sorted_tile_ids, graph, green_gdf)
                return graph, green_gdf

        from_overpass = graph is None
        if graph is None:
            if source == "extract":
                raise OverpassError("No local OSM extract available for --source extract.")
            logger.info(
                "Overpass fallback: fetching walkable network and green areas (radius %d m)...",
                radius_m,
            )
            graph, green_gdf = self._overpass.fetch_map(center, radius_m, progress_cb=progress_cb)

        assert green_gdf is not None
        if progress_cb is not None:
            enrich_graph_attributes(graph, green_gdf, progress_cb=progress_cb)
        else:
            enrich_graph_attributes(graph, green_gdf)

        if from_overpass:
            self._cache_dir.mkdir(parents=True, exist_ok=True)
            graph_cache, green_cache = self._overpass_cache_paths(center, radius_m)
            save_graph(graph, graph_cache)
            save_green_geojson(green_gdf, green_cache)
        return graph, green_gdf

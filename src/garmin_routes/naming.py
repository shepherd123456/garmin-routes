"""Route codes, titles and landmark-based naming for generated loops."""
from __future__ import annotations

import hashlib
import re
import unicodedata
from collections.abc import Callable, Sequence
from dataclasses import dataclass, field
from typing import Any

import networkx as nx
import shapely

# Visually-unambiguous alphabet: no 0/O, 1/I/L, or U/V confusion issues.
CODE_ALPHABET = "23456789ABCDEFGHJKMNPQRSTVWXYZ"
CODE_LENGTH = 4
TITLE_LIMIT = 40
LANDMARK_MIN_M = 150.0
POINT_RADIUS_M = 50.0
LONG_ROUTE_KM = 18.0
WIKI_BONUS = 1.5
TOURISM_HISTORIC_BONUS = 1.5
NAME_LIMIT = 40

LANDMARK_CATEGORIES: tuple[str, ...] = (
    "park",
    "forest",
    "water",
    "river",
    "square",
    "attraction",
    "historic",
    "peak",
)


@dataclass
class Landmark:
    """A named OSM feature that can be used to title a route."""

    lm_id: int
    kind: str  # "area", "line", "point"
    category: str
    name: str
    geom: Any
    name_cs: str | None = None
    tags: dict[str, str] = field(default_factory=dict)

    @property
    def display_name(self) -> str:
        return self.name_cs or self.name

    @property
    def bonus(self) -> float:
        bonus = 1.0
        if self.tags.get("wikidata") or self.tags.get("wikipedia"):
            bonus *= WIKI_BONUS
        if self.tags.get("tourism") or self.tags.get("historic"):
            bonus *= TOURISM_HISTORIC_BONUS
        return bonus


@dataclass
class RouteNaming:
    """The generated identity of a single route."""

    code: str
    title: str
    landmarks: list[str]
    gpx_filename: str


def slugify_ascii(text: str, fallback: str = "trasa", max_length: int = 48) -> str:
    """Convert text into a lowercase plain-ASCII slug."""
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-z0-9]+", "-", normalized.lower()).strip("-")
    if max_length > 0 and len(slug) > max_length:
        slug = slug[:max_length].rstrip("-")
    return slug or fallback


def make_code(job_id: str, index: int, taken: Callable[[str], bool] | None = None) -> str:
    """Derive a deterministic, collision-checked 4-character code for a route."""
    base = max(1, len(CODE_ALPHABET))
    for salt in range(10_000):
        digest = hashlib.sha256(f"{job_id}:{index}:{salt}".encode()).digest()
        value = int.from_bytes(digest[:8], "big")
        chars = []
        remaining = value
        for _ in range(CODE_LENGTH):
            chars.append(CODE_ALPHABET[remaining % base])
            remaining //= base
        code = "".join(chars)
        if taken is None or not taken(code):
            return code
    # Extremely unlikely fallback: a longer deterministic code.
    digest = hashlib.sha256(f"{job_id}:{index}:fallback".encode()).hexdigest()
    return digest[:CODE_LENGTH].upper()


def _project(lon: float, lat: float, origin_lon: float, origin_lat: float) -> tuple[float, float]:
    """Project lon/lat to local metres around an origin (equirectangular, fine for short routes)."""
    import math

    r = 6_371_000.0
    x = math.radians(lon - origin_lon) * r * math.cos(math.radians(origin_lat))
    y = math.radians(lat - origin_lat) * r
    return x, y


def _project_geom(geom: Any, origin_lon: float, origin_lat: float) -> Any:
    def _xy(arr: Any) -> Any:
        return [list(_project(lon, lat, origin_lon, origin_lat)) for lon, lat in arr]

    return shapely.transform(geom, _xy)


def _shorten_name(name: str, limit: int = NAME_LIMIT) -> str:
    clean = " ".join(name.split())
    if len(clean) <= limit:
        return clean
    return clean[: max(1, limit - 1)].rstrip() + "…"


def pick_landmarks(
    route_lonlat: Sequence[tuple[float, float]],
    landmarks: Sequence[Landmark],
    length_km: float,
) -> list[str]:
    """Pick up to 2 (or 3 for long routes) landmark names, ordered by first visit."""
    if not route_lonlat or len(route_lonlat) < 2 or not landmarks:
        return []

    origin_lon, origin_lat = route_lonlat[0]
    route = shapely.LineString(
        [_project(lon, lat, origin_lon, origin_lat) for lon, lat in route_lonlat]
    )

    scored: list[tuple[float, float, str]] = []  # (score desc key, first_pos, name)
    for lm in landmarks:
        if lm.category not in LANDMARK_CATEGORIES:
            continue
        geom = _project_geom(lm.geom, origin_lon, origin_lat)

        if lm.kind == "point":
            if route.distance(geom) > POINT_RADIUS_M:
                continue
            inside = LANDMARK_MIN_M
            first = float(route.project(geom))
        else:
            region = geom if lm.kind == "area" else geom.buffer(POINT_RADIUS_M)
            shared = route.intersection(region)
            inside = float(shared.length)
            if inside < LANDMARK_MIN_M or shared.is_empty:
                continue
            first = min(
                float(route.project(shapely.points(c))) for c in shapely.get_coordinates(shared)
            )

        score = inside * lm.bonus
        scored.append((-score, first, lm.display_name))

    if not scored:
        return []

    # Rank by score, drop duplicate/substring names, then re-order survivors by first visit.
    scored.sort(key=lambda t: (t[0], t[1]))
    limit = 3 if length_km >= LONG_ROUTE_KM else 2

    chosen: list[tuple[float, str]] = []
    seen_lower: list[str] = []
    for _, first, name in scored:
        name_norm = " ".join(name.split()).lower()
        if any(name_norm == s or name_norm in s or s in name_norm for s in seen_lower):
            continue
        seen_lower.append(name_norm)
        chosen.append((first, _shorten_name(name)))
        if len(chosen) >= limit:
            break

    chosen.sort(key=lambda t: t[0])
    return [name for _, name in chosen]


def longest_street(street_lengths: dict[str, float]) -> str | None:
    """Return the name of the street with the most route metres, if any."""
    if not street_lengths:
        return None
    name = max(street_lengths, key=lambda k: street_lengths[k])
    return _shorten_name(name) if street_lengths[name] > 0 else None


def nearest_place(
    route_lonlat: Sequence[tuple[float, float]], places: Sequence[Landmark]
) -> str | None:
    """Return the name of the place (suburb/neighbourhood) landmark closest to the route."""
    if not route_lonlat or not places:
        return None
    origin_lon, origin_lat = route_lonlat[0]
    route = shapely.LineString(
        [_project(lon, lat, origin_lon, origin_lat) for lon, lat in route_lonlat]
    )
    best: tuple[float, str] | None = None
    for lm in places:
        geom = _project_geom(lm.geom, origin_lon, origin_lat)
        dist = route.distance(geom)
        if best is None or dist < best[0]:
            best = (dist, lm.display_name)
    return _shorten_name(best[1]) if best else None


def format_km(length_km: float) -> str:
    """Format a km length with a comma decimal separator, e.g. '10,2'."""
    return f"{length_km:.1f}".replace(".", ",")


def make_title(landmark_names: Sequence[str], length_km: float, code: str) -> str:
    """Build a route title, e.g. 'Park – Řeka · 10,2 km · AB3C'."""
    km = format_km(length_km)
    if landmark_names:
        names_part = " – ".join(landmark_names)
        return f"{names_part} · {km} km · {code}"
    return f"{km} km · {code}"


def shorten_title(title: str, code: str, limit: int = TITLE_LIMIT) -> str:
    """Truncate a title to `limit` chars while always preserving the ' · CODE' suffix."""
    suffix = f" · {code}"
    if len(title) <= limit:
        return title
    if title.endswith(suffix):
        head = title[: -len(suffix)]
        budget = max(1, limit - len(suffix) - 1)
        if len(head) > budget:
            head = head[:budget].rstrip(" ·–-") + "…"
        return f"{head}{suffix}"
    # No matching suffix found (shouldn't normally happen); hard-truncate.
    return title[: max(1, limit - 1)].rstrip() + "…"


def gpx_filename(
    landmark_names: Sequence[str],
    fallback: str,
    length_km: float,
    code: str,
) -> str:
    """Build an ASCII GPX filename, e.g. 'park_reka_10.2km_AB3C.gpx'."""
    base = "_".join(landmark_names) if landmark_names else fallback
    slug = slugify_ascii(base, fallback="trasa")
    return f"{slug}_{length_km:.1f}km_{code}.gpx"


def build_naming(
    job_id: str,
    index: int,
    length_km: float,
    landmark_names: Sequence[str],
    fallback_name: str,
    taken: Callable[[str], bool] | None = None,
) -> RouteNaming:
    """Build the full RouteNaming (code, title, landmarks, filename) for one route."""
    code = make_code(job_id, index, taken)
    title_names = list(landmark_names) if landmark_names else (
        [fallback_name] if fallback_name else []
    )
    title = shorten_title(make_title(title_names, length_km, code), code)
    filename = gpx_filename(landmark_names, fallback_name or "trasa", length_km, code)
    return RouteNaming(
        code=code,
        title=title,
        landmarks=list(landmark_names),
        gpx_filename=filename,
    )


def street_lengths(graph: nx.MultiDiGraph, node_ids: Sequence[int]) -> dict[str, float]:
    """Sum route length (metres) per named street along a node path."""
    totals: dict[str, float] = {}
    for u, v in zip(node_ids, node_ids[1:], strict=False):
        if not graph.has_edge(u, v):
            continue
        edges = graph[u][v]
        # MultiDiGraph: pick the shortest parallel edge (matches routing behaviour).
        best_data = min(edges.values(), key=lambda d: d.get("length", float("inf")))
        name = best_data.get("name")
        length = float(best_data.get("length", 0.0))
        if not name or length <= 0:
            continue
        clean = " ".join(str(name).split())
        totals[clean] = totals.get(clean, 0.0) + length
    return totals

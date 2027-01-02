"""Analysis pipeline: activity file -> matched run -> events and metrics."""

from __future__ import annotations

import json
import logging
import math
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import networkx as nx
import numpy as np

from garmin_routes.config import GEOFABRIK_REGIONS
from garmin_routes.diagnostics import say
from garmin_routes.extract import (
    ContextPoint,
    LoopMapLoader,
    OsmTileStore,
    context_points_from_graph,
    get_data_dir,
)
from garmin_routes.learning.context import ContextIndex
from garmin_routes.learning.events import detect_events
from garmin_routes.learning.importer import load_trace
from garmin_routes.learning.matcher import (
    _edge_coords,
    best_edges,
    match_trace,
    plan_edges_from_nodes,
    plan_edges_from_polyline,
)
from garmin_routes.learning.metrics import compute_edge_stats, compute_metrics
from garmin_routes.learning.models import AnalysisError, Edge, EdgeStat, Event, Trace
from garmin_routes.models import Coordinate
from garmin_routes.osm import get_cache_dir

logger = logging.getLogger(__name__)
ProgressCb = Callable[[str, float, str], None]

AREA_MARGIN_M = 500
MAX_AREA_RADIUS_M = 30_000
MAX_GEOJSON_POINTS = 4000


@dataclass(slots=True)
class PlanRef:
    """The planned route a run is compared with (None fields = not available)."""

    route_id: str
    polyline: list[tuple[float, float]]  # (lon, lat)
    node_ids: list[int] | None = None
    country_code: str | None = None


@dataclass(slots=True)
class AnalysisResult:
    started_at: str
    metrics: dict[str, Any]
    events: list[Event]
    edge_stats: list[EdgeStat]
    plan_geojson: dict[str, Any] | None
    actual_geojson: dict[str, Any]
    matched_geojson: dict[str, Any]
    plan_edges: list[Edge] = field(default_factory=list)


def _noop(_phase: str, _frac: float, _msg: str) -> None:
    return None


def load_plan_ref(jobs_dir: Path, route_id: str) -> PlanRef:
    """Find the stored route (GeoJSON, node ids, country) of a planned route id."""
    # Imported here: the api package imports the worker, which imports this module.
    from garmin_routes.api.storage import find_route_gpx

    try:
        job_dir = find_route_gpx(jobs_dir, route_id).parent.parent
    except Exception as exc:  # HTTPException from the storage helper
        raise AnalysisError(
            "Plánovanou trasu se nepodařilo najít (úlohy se po několika dnech mažou)."
        ) from exc
    geojson_path = job_dir / "routes.geojson"
    if not geojson_path.is_file():
        raise AnalysisError("K plánované trase chybí soubor s geometrií.")
    features = json.loads(geojson_path.read_text(encoding="utf-8")).get("features", [])
    coords = next(
        (
            [(float(x), float(y)) for x, y in f["geometry"]["coordinates"]]
            for f in features
            if f.get("properties", {}).get("id") == route_id
            and f["geometry"]["type"] == "LineString"
        ),
        None,
    )
    if not coords:
        raise AnalysisError("Plánovaná trasa nemá uloženou geometrii.")
    node_ids = None
    paths_file = job_dir / "paths.json"
    if paths_file.is_file():
        node_ids = json.loads(paths_file.read_text(encoding="utf-8")).get(route_id)
    country = None
    request_file = job_dir / "request.json"
    if request_file.is_file():
        country = (
            json.loads(request_file.read_text(encoding="utf-8"))
            .get("start", {})
            .get("country_code")
        )
    return PlanRef(route_id, coords, node_ids, country)


def plan_from_geojson(route_id: str, feature: dict[str, Any] | None) -> PlanRef | None:
    """The plan stored with an analysed run (its line only), for when the job is gone."""
    geometry = (feature or {}).get("geometry") or {}
    if geometry.get("type") != "LineString" or len(geometry.get("coordinates") or []) < 2:
        return None
    return PlanRef(route_id, [(float(x), float(y)) for x, y in geometry["coordinates"]])


def line_geojson(coords: list[tuple[float, float]]) -> dict[str, Any]:
    if len(coords) > MAX_GEOJSON_POINTS:
        idx = np.linspace(0, len(coords) - 1, MAX_GEOJSON_POINTS).astype(int)
        coords = [coords[i] for i in idx]
    return {
        "type": "Feature",
        "properties": {},
        "geometry": {"type": "LineString", "coordinates": [[x, y] for x, y in coords]},
    }


MARK_EDGE_POINTS = 8  # enough to snap a click to the right edge, small enough to store


def mark_edges(graph: nx.MultiDiGraph, edges: list[Edge]) -> list[list[Any]]:
    """Every edge of the run once, as [u, v, way_id, [[lon, lat], ...]].

    Stored with the matched line, so the runner can later mark a place on the run (liked,
    unpleasant) and the app knows which edge it is without loading the map again.
    """
    data = best_edges(graph)
    seen: set[Edge] = set()
    out: list[list[Any]] = []
    for u, v in edges:
        key = (min(u, v), max(u, v))
        if key in seen or (u, v) not in data:
            continue
        seen.add(key)
        coords = _edge_coords(graph, u, v, data[(u, v)])
        if len(coords) > MARK_EDGE_POINTS:
            idx = np.linspace(0, len(coords) - 1, MARK_EDGE_POINTS).astype(int)
            coords = [coords[i] for i in idx]
        way = data[(u, v)].get("way_id")
        out.append(
            [
                int(u),
                int(v),
                None if way is None else int(way),
                [[round(float(x), 6), round(float(y), 6)] for x, y in coords],
            ]
        )
    return out


def _edges_line(graph: nx.MultiDiGraph, edges: list[Edge]) -> list[tuple[float, float]]:
    data = best_edges(graph)
    line: list[tuple[float, float]] = []
    for u, v in edges:
        if (u, v) not in data:
            continue
        coords = _edge_coords(graph, u, v, data[(u, v)])
        line.extend(coords[1:] if line else coords)
    return line


def analyse_trace(
    trace: Trace,
    graph: nx.MultiDiGraph,
    plan: PlanRef | None,
    context_points: list[ContextPoint],
    progress_cb: ProgressCb = _noop,
) -> AnalysisResult:
    """Run matching, event detection and metrics for an already loaded trace and graph."""
    started = time.perf_counter()
    progress_cb("match", 0.40, "Přiřazuji záznam k mapě…")
    match = match_trace(graph, trace)
    matched = time.perf_counter()

    plan_edges: list[Edge] = []
    if plan is not None:
        progress_cb("plan", 0.60, "Přiřazuji plánovanou trasu…")
        if plan.node_ids:
            plan_edges = plan_edges_from_nodes(graph, plan.node_ids)
            if len(plan_edges) < 0.5 * (len(plan.node_ids) - 1):
                plan_edges = []  # the graph does not cover the stored nodes
        if not plan_edges:
            plan_edges = plan_edges_from_polyline(graph, plan.polyline)

    progress_cb("events", 0.75, "Hledám zastávky a odchylky…")
    context = ContextIndex([*context_points, *context_points_from_graph(graph)])
    events, _ = detect_events(trace, match, plan_edges or None, graph, context)

    progress_cb("metrics", 0.90, "Počítám statistiky…")
    metrics = compute_metrics(trace, events, match, plan_edges or None, graph)
    edge_stats = compute_edge_stats(trace, match, graph)
    say(
        f"Analýza běhu: přiřazení k mapě {matched - started:.1f} s, "
        f"události a statistiky {time.perf_counter() - matched:.1f} s"
    )
    return AnalysisResult(
        started_at=trace.start_time.isoformat(timespec="seconds"),
        metrics=metrics,
        events=events,
        edge_stats=edge_stats,
        plan_geojson=line_geojson(_edges_line(graph, plan_edges)) if plan_edges else None,
        actual_geojson=line_geojson(
            list(zip(trace.lon.tolist(), trace.lat.tolist(), strict=True))
        ),
        matched_geojson=_matched_geojson(graph, match.edge_path),
        plan_edges=plan_edges,
    )


def _matched_geojson(graph: nx.MultiDiGraph, edge_path: list[Edge]) -> dict[str, Any]:
    feature = line_geojson(_edges_line(graph, edge_path))
    feature["properties"]["edges"] = mark_edges(graph, edge_path)
    return feature


def _area_for(trace: Trace, plan: PlanRef | None) -> tuple[Coordinate, int]:
    lats = list(trace.lat)
    lons = list(trace.lon)
    if plan is not None:
        lats += [y for _, y in plan.polyline]
        lons += [x for x, _ in plan.polyline]
    center = Coordinate(lat=(min(lats) + max(lats)) / 2, lon=(min(lons) + max(lons)) / 2)
    kx = 111_320.0 * math.cos(math.radians(center.lat))
    reach = max(
        math.hypot((lon - center.lon) * kx, (lat - center.lat) * 110_540.0)
        for lat, lon in zip(
            lats[:: max(1, len(lats) // 800)], lons[:: max(1, len(lons) // 800)], strict=False
        )
    )
    return center, int(min(MAX_AREA_RADIUS_M, reach + AREA_MARGIN_M))


def run_analysis(
    *,
    data: bytes,
    filename: str,
    route_id: str | None,
    data_dir: Path,
    jobs_dir: Path,
    progress_cb: ProgressCb = _noop,
    loader_factory: Callable[[Path], Any] | None = None,
    graph: nx.MultiDiGraph | None = None,
    context_points: list[ContextPoint] | None = None,
    map_data_dir: Path | None = None,
    stored_plan: PlanRef | None = None,
) -> AnalysisResult:
    """Full pipeline from file bytes; graph/context_points can be injected (tests).

    stored_plan: the plan saved with an earlier analysis of this run, used when its job is gone.
    """
    from garmin_routes.api.locks import country_build_lock
    from garmin_routes.api.storage import write_tile_status

    run_started = time.perf_counter()
    progress_cb("read", 0.05, "Čtu záznam aktivity…")
    trace = load_trace(data, filename)
    plan = None
    if route_id:
        try:
            plan = load_plan_ref(jobs_dir, route_id)
        except AnalysisError:
            if stored_plan is None:
                raise
            plan = stored_plan

    map_dir = map_data_dir or (data_dir if loader_factory is not None else get_data_dir())
    if graph is None:
        progress_cb("graph", 0.15, "Načítám mapu v okolí trasy…")
        center, radius_m = _area_for(trace, plan)
        loader = (
            loader_factory(map_dir)
            if loader_factory is not None
            else LoopMapLoader(data_dir=map_dir, cache_dir=get_cache_dir())
        )

        def on_progress(phase: str, frac: float, msg: str) -> None:
            progress_cb("graph", 0.15 + 0.2 * max(0.0, min(1.0, frac)), msg)

        code = plan.country_code if plan else None
        entry = GEOFABRIK_REGIONS.get(code.strip().lower()) if code else None
        if entry is not None:
            slug = entry[0].strip("/").replace("/", "_")
            with country_build_lock(map_dir / "tiles", slug, blocking=True):
                graph, _ = loader.load(
                    center=center,
                    radius_m=radius_m,
                    source="auto",
                    country_code=code,
                    progress_cb=on_progress,
                    neighbours=True,
                )
                write_tile_status(map_dir / "tiles", slug, "ready", None)
        else:
            graph, _ = loader.load(
                center=center,
                radius_m=radius_m,
                source="auto",
                country_code=code,
                progress_cb=on_progress,
                neighbours=True,
            )
        if context_points is None:
            store = OsmTileStore(data_dir=map_dir)
            # A run may cross a border; what both countries know counts once.
            context_points = list(
                dict.fromkeys(
                    point
                    for tile_dir in store.tile_dirs_for_area(center, radius_m)
                    for point in store.load_context_points(tile_dir, center, radius_m)
                )
            )
    say(f"Analýza běhu: mapa načtena za {time.perf_counter() - run_started:.1f} s")
    result = analyse_trace(trace, graph, plan, context_points or [], progress_cb)
    progress_cb("done", 1.0, "Hotovo")
    return result

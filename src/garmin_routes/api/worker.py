"""Top-level picklable worker functions for ProcessPoolExecutor jobs and tile builds."""
from __future__ import annotations

import json
import logging
import threading
import time
from collections.abc import Callable, Sequence
from pathlib import Path
from typing import Any

from app_kit.awake import keep_awake

from garmin_routes.api.locks import country_build_lock
from garmin_routes.api.schemas import (
    ElevationProfile,
    JobCreateRequest,
    JobStatus,
    LineStringGeometry,
    PointGeometry,
    RouteFeature,
    RouteFeatureProperties,
    RoutesGeoJson,
    StartFeature,
    StartFeatureProperties,
    SteepStretch,
    SurfaceStretch,
)
from garmin_routes.api.storage import (
    load_or_build_routes_zip,
    write_routes_geojson,
    write_status,
    write_tile_status,
)
from garmin_routes.borders import (
    BORDERS_UNKNOWN,
    BorderSource,
    apply_borders,
    load_map,
    missing_crossing_warnings,
    query_radius_m,
    require_known,
)
from garmin_routes.borders import enabled as borders_enabled
from garmin_routes.config import GEOFABRIK_REGIONS, LoopProfile
from garmin_routes.diagnostics import say
from garmin_routes.elevation import ElevationSource, route_climb
from garmin_routes.elevation import enabled as elevation_enabled
from garmin_routes.exceptions import RoutingError
from garmin_routes.extract import (
    GeofabrikDownloader,
    LoopMapLoader,
    OsmTileStore,
    discard_built_extract,
    get_data_dir,
)
from garmin_routes.gpx import GpxExporter
from garmin_routes.hints import route_with_hints
from garmin_routes.learning.analysis import plan_from_geojson, run_analysis
from garmin_routes.learning.model import LearnedModel, build_learned_model
from garmin_routes.learning.models import AnalysisError
from garmin_routes.learning.registry import RouteRegistry
from garmin_routes.learning.store import LearningStore
from garmin_routes.loops import LoopPlanner, LoopResult, width_limit_hint
from garmin_routes.models import Coordinate
from garmin_routes.naming import (
    RouteNaming,
    build_naming,
    longest_street,
    nearest_place,
    pick_landmarks,
    shorten_title,
    street_lengths,
)
from garmin_routes.osm import get_cache_dir
from garmin_routes.route_portrait import Relief, RoutePortrait, route_portrait
from garmin_routes.route_story import tell_story

logger = logging.getLogger(__name__)


def _load_learned_model(data_dir: Path) -> LearnedModel | None:
    """Read the learned penalties, or None when there is no usable learning database."""
    db_path = data_dir / "learning.sqlite"
    if not db_path.is_file():
        return None
    try:
        return build_learned_model(LearningStore(db_path))
    except Exception:  # noqa: BLE001 - planning must never fail because of learned data
        logger.warning("Failed to build the learned model from %s", db_path, exc_info=True)
        return None


def _compute_target_lengths(min_km: float, max_km: float, steps: int) -> list[float]:
    if steps <= 1:
        return [round(min_km, 2)]
    delta = (max_km - min_km) / (steps - 1)
    return [round(min_km + i * delta, 2) for i in range(steps)]


def _warm_elevation(source: ElevationSource, start: Coordinate) -> None:
    try:
        source.at(start.lat, start.lon)
    except Exception:  # noqa: BLE001 - the climb is computed (or skipped) later anyway
        logger.debug("Elevation warm-up failed", exc_info=True)


def warm_worker() -> None:
    """Does nothing: submitting it makes the worker process start and import the planner."""


def _country_slug_for(country_code: str | None) -> str | None:
    if not country_code:
        return None
    entry = GEOFABRIK_REGIONS.get(country_code.strip().lower())
    if entry is None:
        return None
    return entry[0].strip("/").replace("/", "_")


def _name_routes(
    job_id: str,
    request: JobCreateRequest,
    results: list[LoopResult],
    graph: Any,
    landmarks: list[Any],
    registry: RouteRegistry | None,
) -> dict[str, RouteNaming]:
    """Compute a RouteNaming (code/title/landmarks/filename) for each result."""
    places = [lm for lm in landmarks if lm.category == "place"]
    used: set[str] = set()

    def taken(code: str) -> bool:
        return code in used or (registry is not None and registry.code_taken(code))

    namings: dict[str, RouteNaming] = {}
    for idx, res in enumerate(results, start=1):
        route_id = f"{job_id}-{res.profile.value}-{idx}"
        lonlat = [(pt.lon, pt.lat) for pt in res.route.track]
        names = pick_landmarks(lonlat, landmarks, res.length_km)
        fallback = ""
        if not names:
            fallback = (
                longest_street(street_lengths(graph, res.node_ids))
                or nearest_place(lonlat, places)
                or request.start.label
            )
        naming = build_naming(job_id, idx, res.length_km, names, fallback, taken)
        used.add(naming.code)
        namings[route_id] = naming
    return namings


def _route_portraits(
    results: list[LoopResult],
    graph: Any,
    landmarks: list[Any],
    source: ElevationSource | None,
) -> list[RoutePortrait | None]:
    """Relief, surfaces and passed places of every loop; None where they cannot be told."""
    portraits: list[RoutePortrait | None] = []
    for res in results:
        try:
            coords = [(pt.lon, pt.lat) for pt in res.route.track]
            portraits.append(
                route_portrait(coords, res.length_km, res.node_ids, graph, landmarks, source)
            )
        except Exception:  # noqa: BLE001 - the portrait is a nicety, never a failed job
            logger.warning("The portrait of a loop failed", exc_info=True)
            portraits.append(None)
    return portraits


def _route_story(res: LoopResult, portrait: RoutePortrait) -> str | None:
    try:
        return tell_story(
            portrait,
            green_pct=res.green_share_pct,
            unpaved_pct=res.unpaved_share_pct,
            overlap_pct=res.overlap_pct,
        )
    except Exception:  # noqa: BLE001 - see _route_portraits
        logger.warning("The story of a loop failed", exc_info=True)
        return None


def _elevation_profile(relief: Relief) -> ElevationProfile:
    steepest = relief.steepest
    return ElevationProfile(
        heights_m=[round(h, 1) for h in relief.heights_m],
        steepest=(
            SteepStretch(
                from_km=round(steepest.from_km, 2),
                to_km=round(steepest.to_km, 2),
                grade_pct=round(steepest.grade_pct, 1),
            )
            if steepest
            else None
        ),
    )


def _ascent_of(source: ElevationSource | None) -> Callable[[Sequence[Coordinate]], float | None]:
    """The planner's terrain measure: total ascent of a track, None without elevation data."""

    def ascent(track: Sequence[Coordinate]) -> float | None:
        if source is None:
            return None
        climbed = route_climb(source, [(pt.lon, pt.lat) for pt in track])
        return None if climbed is None else climbed[0]

    return ascent


def _best_per_profile(results: list[LoopResult]) -> set[int]:
    """Indexes of the planner's best-scored loop of each profile (empty without scores)."""
    best: dict[str, int] = {}
    for idx, res in enumerate(results):
        if res.score is None:
            return set()
        key = res.profile.value
        current = best.get(key)
        score = results[current].score if current is not None else None
        if current is None or (score is not None and res.score > score):
            best[key] = idx
    return set(best.values())


def _build_routes_geojson(
    job_id: str,
    request: JobCreateRequest,
    results: list[LoopResult],
    namings: dict[str, RouteNaming] | None = None,
    portraits: list[RoutePortrait | None] | None = None,
    warnings: Sequence[str] = (),
) -> RoutesGeoJson:
    start_feature = StartFeature(
        geometry=PointGeometry(coordinates=[request.start.lon, request.start.lat]),
        properties=StartFeatureProperties(label=request.start.label),
    )
    features: list[RouteFeature | StartFeature] = [start_feature]
    best = _best_per_profile(results)
    for idx, res in enumerate(results, start=1):
        route_id = f"{job_id}-{res.profile.value}-{idx}"
        naming = namings.get(route_id) if namings else None
        portrait = portraits[idx - 1] if portraits else None
        relief = portrait.relief if portrait else None
        features.append(
            RouteFeature(
                geometry=LineStringGeometry(
                    coordinates=[[pt.lon, pt.lat] for pt in res.route.track]
                ),
                properties=RouteFeatureProperties(
                    id=route_id,
                    profile=res.profile.value,  # type: ignore[arg-type]
                    length_km=round(res.length_km, 2),
                    green_pct=round(res.green_share_pct, 1),
                    unpaved_pct=round(res.unpaved_share_pct, 1),
                    max_dist_km=round(res.max_distance_from_start_km, 2),
                    overlap_pct=round(res.overlap_pct, 1),
                    hotspots_used=res.hotspots_used,
                    narrowest_m=(
                        round(res.narrowest_m, 2) if res.narrowest_m is not None else None
                    ),
                    width_estimated_pct=(
                        round(res.width_estimated_pct, 1)
                        if res.width_estimated_pct is not None
                        else None
                    ),
                    turns_per_km=(
                        round(res.turns_per_km, 2) if res.turns_per_km is not None else None
                    ),
                    sharp_turns_per_km=(
                        round(res.sharp_turns_per_km, 2)
                        if res.sharp_turns_per_km is not None
                        else None
                    ),
                    small_loops=res.small_loops,
                    expected_stop_s=round(res.expected_stop_s, 1),
                    learned_items_used=res.learned_items_used,
                    recommended=(idx - 1 in best) if best else None,
                    ascent_m=round(relief.ascent_m) if relief else None,
                    descent_m=round(relief.descent_m) if relief else None,
                    elevation=_elevation_profile(relief) if relief else None,
                    surfaces=[
                        SurfaceStretch(
                            from_km=round(s.from_km, 3), to_km=round(s.to_km, 3), unpaved=s.unpaved
                        )
                        for s in (portrait.surfaces if portrait else ())
                    ]
                    or None,
                    story=_route_story(res, portrait) if portrait else None,
                    crosses_border=res.crosses_border,
                    code=naming.code if naming else None,
                    title=naming.title if naming else None,
                    landmarks=naming.landmarks if naming else [],
                    gpx_filename=naming.gpx_filename if naming else None,
                ),
            )
        )
    min_width = float(request.min_path_width_m or 0.0)
    return RoutesGeoJson(
        features=features,
        min_path_width_m=min_width if min_width > 0 else None,
        warnings=list(warnings),
    )


def _timing_line(job_id: str, started: float, marks: dict[str, float], total_s: float) -> str:
    """One console line saying where a job spent its time (map, routing, the rest)."""
    graph_s = marks.get("graph", started) - started
    routing_s = marks.get("routing", marks.get("graph", started)) - marks.get("graph", started)
    rest_s = total_s - graph_s - routing_s
    return (
        f"Úloha {job_id[:8]}: mapa {graph_s:.1f} s, hledání tras {routing_s:.1f} s, "
        f"GPX a ukládání {rest_s:.1f} s, celkem {total_s:.1f} s"
    )


def execute_job(
    job_id: str,
    request: JobCreateRequest,
    job_dir: Path,
    data_dir: Path,
    loader_factory: Callable[[Path], Any] | None = None,
    planner_factory: Callable[[Any], Any] | None = None,
    exporter_factory: Callable[[], Any] | None = None,
    map_data_dir: Path | None = None,
    cache_dir: Path | None = None,
    elevation_factory: Callable[[Path], ElevationSource | None] | None = None,
    border_factory: Callable[[Path], BorderSource | None] | None = None,
    register_routes: bool = True,
) -> None:
    """Execute a route-generation job and persist status, GPX, GeoJSON, and ZIP artifacts.

    `register_routes=False` (public mode) keeps strangers' loops out of the owner's "Moje trasy".
    """
    resolved_map_data_dir = (
        map_data_dir
        if map_data_dir is not None
        else (data_dir if loader_factory is not None else get_data_dir())
    )
    resolved_cache_dir = cache_dir if cache_dir is not None else get_cache_dir()
    tiles_dir = resolved_map_data_dir / "tiles"
    country_slug = _country_slug_for(request.start.country_code)

    def report(phase: str, progress: float, message: str) -> None:
        try:
            write_status(
                job_dir,
                JobStatus(
                    state="running",
                    phase=phase,
                    progress=max(0.0, min(0.99, progress)),
                    message=message,
                ),
            )
        except Exception:  # noqa: BLE001
            logger.warning(
                "Failed to write progress status for job %s (phase=%s)",
                job_id,
                phase,
                exc_info=True,
            )

    def on_core_progress(phase: str, frac: float, msg: str) -> None:
        clamped = max(0.0, min(1.0, frac))
        if phase == "data_download":
            report("tile_build", 0.05 + 0.15 * clamped, msg)
        elif phase == "tile_build":
            if country_slug is not None:
                try:
                    write_tile_status(tiles_dir, country_slug, "building", msg)
                except Exception:  # noqa: BLE001
                    logger.warning(
                        "Failed to write tile status for %s during job %s",
                        country_slug,
                        job_id,
                        exc_info=True,
                    )
            report("tile_build", 0.20 + 0.35 * clamped, msg)
        elif phase == "graph":
            report("graph", 0.55 + 0.15 * clamped, msg)
        else:
            report("routing", 0.70 + 0.20 * clamped, msg)

    job_t0 = time.perf_counter()
    marks: dict[str, float] = {}
    try:
        report("graph", 0.05, "Načítám mapu…")
        radius_m = (
            request.radius_m
            if request.radius_m is not None
            else int(round(0.6 * request.max_km * 1000))
        )
        start_coord = Coordinate(lat=request.start.lat, lon=request.start.lon)
        elevation_source = (
            elevation_factory(resolved_cache_dir)
            if elevation_factory is not None
            else (ElevationSource(resolved_cache_dir) if elevation_enabled() else None)
        )
        if elevation_source is not None:
            # A new area's elevation tile takes a while to download: fetch it while the map loads.
            threading.Thread(
                target=_warm_elevation, args=(elevation_source, start_coord), daemon=True
            ).start()
        loader = (
            loader_factory(resolved_map_data_dir)
            if loader_factory is not None
            else LoopMapLoader(data_dir=resolved_map_data_dir, cache_dir=resolved_cache_dir)
        )

        border_source = (
            border_factory(resolved_cache_dir)
            if border_factory is not None
            else (BorderSource(resolved_cache_dir) if borders_enabled() else None)
        )
        borders = None
        if border_source is not None:
            borders = border_source.load(
                start_coord, query_radius_m(radius_m, request.max_km, request.tolerance)
            )
            require_known(borders, request.start.country_code, start_coord)
        borders_failed = border_source is not None and borders is None
        # A country's tiles end at its border: a loop over it needs the map of both sides.
        border_reach_m = 0.5 * request.max_km * 1000.0 * (1.0 + request.tolerance)
        both_sides_wanted = borders is not None and borders.crossable(start_coord, border_reach_m)

        graph = None
        both_sides = False
        tiles_ready = getattr(loader, "tiles_ready", None)
        tiles_missing = (
            country_slug is not None
            and tiles_ready is not None
            and not tiles_ready(request.start.country_code)
        )
        if both_sides_wanted and not tiles_missing:
            # From the tiles of both countries when they are built, else from Overpass.
            report("graph", 0.08, "Načítám mapu obou stran hranice…")
            graph, both_sides = load_map(
                loader,
                borders,
                start_coord,
                radius_m,
                border_reach_m,
                request.start.country_code,
                on_core_progress,
            )
        elif tiles_missing:
            # The country's map is not built yet (about 20 minutes, once): the runner does not
            # wait for it. The surroundings come straight from Overpass (the same rules), the
            # country is built in the background by the runner (ProcessJobRunner.submit).
            try:
                report(
                    "graph",
                    0.08,
                    "Stahuji mapu okolí startu (mapa celé země se chystá)…",
                )
                graph, _ = loader.load(
                    center=start_coord,
                    radius_m=radius_m,
                    source="overpass",
                    country_code=request.start.country_code,
                    progress_cb=on_core_progress,
                )
                both_sides = True
            except Exception:  # noqa: BLE001 - the slow way below still works
                logger.warning("Quick map failed; waiting for the tiles", exc_info=True)
                graph = None

        if graph is not None:
            pass
        elif country_slug is not None:
            with country_build_lock(tiles_dir, country_slug, blocking=True):
                graph, _ = loader.load(
                    center=start_coord,
                    radius_m=radius_m,
                    source="auto",
                    country_code=request.start.country_code,
                    progress_cb=on_core_progress,
                )
                tile_dir = tiles_dir / country_slug
                if (tile_dir / "manifest.json").is_file():
                    write_tile_status(tiles_dir, country_slug, "ready", None)
        else:
            graph, _ = loader.load(
                center=start_coord,
                radius_m=radius_m,
                source="auto",
                country_code=request.start.country_code,
                progress_cb=on_core_progress,
            )

        if borders:
            graph = apply_borders(graph, borders, request.start.country_code)
        marks["graph"] = time.perf_counter()
        registry: RouteRegistry | None = None
        if register_routes:
            try:
                registry = RouteRegistry(LearningStore(data_dir / "learning.sqlite"))
            except Exception:  # noqa: BLE001
                logger.warning("Failed to open route registry for job %s", job_id, exc_info=True)

        landmarks: list[Any] = []
        try:
            tile_store = OsmTileStore(data_dir=resolved_map_data_dir)
            landmark_tile_dir = tile_store.find_tile_dir_for_area(start_coord, radius_m)
            if landmark_tile_dir is not None:
                landmarks = tile_store.load_landmarks(landmark_tile_dir, start_coord, radius_m)
        except Exception:  # noqa: BLE001
            logger.warning("Failed to load landmarks for job %s", job_id, exc_info=True)

        targets_km = _compute_target_lengths(request.min_km, request.max_km, request.steps)
        profiles = [LoopProfile(p) for p in request.profiles]
        planner = planner_factory(graph) if planner_factory else LoopPlanner(graph)
        # Optional planner settings are passed only when they differ from the planner defaults,
        # so planners without them keep working.
        width_kwargs: dict[str, Any] = {}
        if request.min_path_width_m > 0.0:
            width_kwargs["min_path_width_m"] = request.min_path_width_m
        if request.avoid_soft_surfaces:
            width_kwargs["avoid_soft_surfaces"] = True
        extra_kwargs: dict[str, Any] = dict(width_kwargs)
        if request.straightness != 1:
            extra_kwargs["straightness"] = request.straightness
        learned: LearnedModel | None = None
        if request.use_learning or request.hints:
            learned = _load_learned_model(data_dir)
            if learned is not None and learned.is_empty:
                learned = None
        if request.use_learning and learned is not None:
            # Applied at routing time only: nothing learned ever enters a graph cache key.
            extra_kwargs["learned"] = learned
        if request.terrain != "any":
            extra_kwargs["terrain"] = request.terrain
            extra_kwargs["climb_of"] = _ascent_of(elevation_source)
        results = planner.build_loops(
            start=start_coord,
            targets_km=targets_km,
            profiles=profiles,
            variants=request.variants,
            tolerance=request.tolerance,
            min_reach_ratio=request.min_reach_ratio,
            progress_cb=on_core_progress,
            **extra_kwargs,
        )
        marks["routing"] = time.perf_counter()
        if not results:
            if width_kwargs:
                raise RoutingError(
                    width_limit_hint(request.min_path_width_m, request.avoid_soft_surfaces)
                )
            raise RoutingError("No loops could be generated within the requested tolerance.")

        warnings = [BORDERS_UNKNOWN] if borders_failed else []
        warnings += getattr(planner, "notes", [])
        far = [r for r in results if r.profile == LoopProfile.FAR]
        if borders and LoopProfile.FAR in profiles and not any(r.crosses_border for r in far):
            reach_m = 0.5 * request.max_km * 1000.0 * (1.0 + request.tolerance)
            warnings += missing_crossing_warnings(
                graph, start_coord, reach_m, both_sides=both_sides or not both_sides_wanted
            )

        report("export", 0.92, "Ukládám trasy…")
        gpx_dir = job_dir / "gpx"
        gpx_dir.mkdir(parents=True, exist_ok=True)
        exporter = exporter_factory() if exporter_factory else GpxExporter()

        paths = {
            f"{job_id}-{res.profile.value}-{idx}": list(res.node_ids)
            for idx, res in enumerate(results, start=1)
            if res.node_ids
        }
        if paths:
            (job_dir / "paths.json").write_text(json.dumps(paths), encoding="utf-8")

        namings = _name_routes(job_id, request, results, graph, landmarks, registry)

        title_counts: dict[tuple[str, int], int] = {}
        for idx, res in enumerate(results, start=1):
            route_id = f"{job_id}-{res.profile.value}-{idx}"
            km_rounded = int(round(round(res.length_km, 2)))
            key = (res.profile.value, km_rounded)
            title_counts[key] = title_counts.get(key, 0) + 1
            desc = (
                f"Profile: {res.profile.value} | "
                f"Length: {res.length_km:.2f} km | "
                f"Green: {res.green_share_pct:.1f}% | "
                f"Unpaved: {res.unpaved_share_pct:.1f}% | "
                f"Max distance: {res.max_distance_from_start_km:.2f} km | "
                f"Overlap: {res.overlap_pct:.1f}%"
            )
            if res.narrowest_m is not None:
                desc += (
                    f" | Narrowest: {res.narrowest_m:.1f} m"
                    f" | Width estimated: {res.width_estimated_pct or 0.0:.0f}%"
                )
            if res.turns_per_km is not None:
                desc += (
                    f" | Turns/km: {res.turns_per_km:.1f}"
                    f" | Sharp turns/km: {res.sharp_turns_per_km or 0.0:.1f}"
                )
            if res.learned_items_used:
                desc += (
                    f" | Expected stops: {res.expected_stop_s:.0f} s"
                    f" | Learned items: {res.learned_items_used}"
                )
            route_naming = namings[route_id]
            exporter.write(
                gpx_dir / f"{route_id}.gpx",
                name=shorten_title(route_naming.title, route_naming.code),
                route=(
                    route_with_hints(res.route, res.node_ids, graph, learned)
                    if request.hints
                    else res.route
                ),
                description=desc,
            )

        if elevation_source is not None:
            report("export", 0.95, "Počítám převýšení…")
        portraits = _route_portraits(results, graph, landmarks, elevation_source)
        geojson = _build_routes_geojson(job_id, request, results, namings, portraits, warnings)
        write_routes_geojson(job_dir, geojson)

        if registry is not None:
            for idx, res in enumerate(results, start=1):
                route_id = f"{job_id}-{res.profile.value}-{idx}"
                naming = namings[route_id]
                try:
                    registry.add_route(
                        route_id=route_id,
                        code=naming.code,
                        title=naming.title,
                        landmarks=naming.landmarks,
                        job_id=job_id,
                        profile=res.profile.value,
                        length_km=round(res.length_km, 2),
                        start_label=request.start.label,
                        start_lat=request.start.lat,
                        start_lon=request.start.lon,
                        gpx_filename=naming.gpx_filename,
                        geojson_path=str(job_dir / "routes.geojson"),
                    )
                except Exception:  # noqa: BLE001
                    logger.warning(
                        "Failed to register route %s for job %s", route_id, job_id, exc_info=True
                    )

        total_elapsed = time.perf_counter() - job_t0
        logger.info("Job %s completed %d loop(s) in %.2fs", job_id, len(results), total_elapsed)
        say(_timing_line(job_id, job_t0, marks, total_elapsed))
        try:
            write_status(
                job_dir,
                JobStatus(
                    state="done",
                    phase="done",
                    progress=1.0,
                    message=f"Hotovo, počet tras: {len(results)}",
                ),
            )
        except Exception:  # noqa: BLE001
            logger.exception("Failed to write final done status for job %s", job_id)
        (job_dir / "routes.zip").write_bytes(load_or_build_routes_zip(job_dir))
    except Exception as exc:  # noqa: BLE001
        logger.exception("Job %s failed", job_id)
        try:
            write_status(
                job_dir,
                JobStatus(
                    state="error",
                    phase="error",
                    progress=0.0,
                    message="Trasy se nepodařilo vytvořit",
                    error=str(exc),
                ),
            )
        except Exception:  # noqa: BLE001
            logger.exception("Failed to write final error status for job %s", job_id)


def run_job_task(
    job_id: str,
    request_dict: dict[str, Any],
    job_dir_str: str,
    data_dir_str: str,
    public: bool = False,
) -> None:
    """Picklable ProcessPoolExecutor entrypoint for a route generation job."""
    request = JobCreateRequest.model_validate(request_dict)
    data_dir = Path(data_dir_str)
    # The computer must not fall asleep while the job runs (the flag is per thread: set it here).
    keep_awake(True)
    try:
        # Map tiles come from the same data folder the data builds and /api/data/status use.
        execute_job(
            job_id,
            request,
            Path(job_dir_str),
            data_dir,
            map_data_dir=data_dir,
            register_routes=not public,
        )
    finally:
        keep_awake(False)


def execute_data_build(
    country_slug: str,
    region_path: str,
    approx_size: str,
    data_dir: Path,
    tiles_dir: Path,
    downloader_factory: Callable[[Path], Any] | None = None,
    tile_store_factory: Callable[[Path], Any] | None = None,
) -> bool:
    """Download Geofabrik extract and rebuild Parquet tile cache under per-country lock.

    False when the build failed; the reason is in the status file and the log.
    """
    with country_build_lock(tiles_dir, country_slug, blocking=True):
        try:
            write_tile_status(
                tiles_dir,
                country_slug,
                "building",
                f"Připravuji stavbu mapy {region_path} (asi 20 minut, jen jednou)…",
            )

            def on_progress(_phase: str, _frac: float, msg: str) -> None:
                write_tile_status(tiles_dir, country_slug, "building", msg)

            downloader = (
                downloader_factory(data_dir)
                if downloader_factory
                else GeofabrikDownloader(data_dir=data_dir)
            )
            tile_store = (
                tile_store_factory(data_dir)
                if tile_store_factory
                else OsmTileStore(data_dir=data_dir)
            )
            extract_path = downloader.ensure_extract(
                region_path,
                approx_size=approx_size,
                refresh=True,
                progress_cb=on_progress,
            )
            tile_dir = tile_store.tile_dir_for(extract_path, slug=country_slug)
            tile_store.build(
                extract_path,
                tile_dir,
                region_label=region_path,
                progress_cb=on_progress,
            )
            discard_built_extract(extract_path, tile_dir)
            write_tile_status(tiles_dir, country_slug, "ready", "Mapa je připravená")
            return True
        except Exception as exc:  # noqa: BLE001
            logger.exception("Tile build failed for %s", country_slug)
            write_tile_status(tiles_dir, country_slug, "error", str(exc))
            return False


def run_data_build_task(
    country_slug: str,
    region_path: str,
    approx_size: str,
    data_dir_str: str,
    tiles_dir_str: str,
) -> None:
    """Picklable ProcessPoolExecutor entrypoint for a country tile-cache build."""
    keep_awake(True)
    try:
        execute_data_build(
            country_slug=country_slug,
            region_path=region_path,
            approx_size=approx_size,
            data_dir=Path(data_dir_str),
            tiles_dir=Path(tiles_dir_str),
        )
    finally:
        keep_awake(False)


def execute_run_analysis(
    run_id: str,
    run_dir: Path,
    data_dir: Path,
    filename: str,
    route_id: str | None,
    loader_factory: Callable[[Path], Any] | None = None,
    graph: Any = None,
    context_points: list[Any] | None = None,
    map_data_dir: Path | None = None,
) -> None:
    """Analyse an uploaded activity and persist the result; status goes to status.json."""
    store = LearningStore(data_dir / "learning.sqlite")

    def report(phase: str, progress: float, message: str) -> None:
        try:
            write_status(
                run_dir,
                JobStatus(
                    state="running",
                    phase=phase,
                    progress=max(0.0, min(0.99, progress)),
                    message=message,
                ),
            )
        except Exception:  # noqa: BLE001
            logger.warning("Failed to write progress for run %s", run_id, exc_info=True)

    # A re-analysis that fails keeps the earlier analysis instead of losing the run to an error.
    try:
        analysed_before = store.get_run(run_id).get("metrics") is not None
    except Exception:  # noqa: BLE001 - a missing run fails below with its own message
        analysed_before = False

    def fail(message: str) -> None:
        if analysed_before:
            message = f"Přepočet se nepodařil, zůstává předchozí rozbor. {message}"
            store.set_state(run_id, "done", message)
        else:
            store.set_state(run_id, "error", message)
        write_status(
            run_dir,
            JobStatus(state="error", phase="error", progress=0.0, message=message, error=message),
        )

    try:
        store.set_state(run_id, "running")
        report("read", 0.02, "Čtu záznam aktivity…")
        data = (run_dir / "activity.bin").read_bytes()
        # A re-analysis of a run whose job was cleaned up compares with the plan saved before.
        stored_plan = (
            plan_from_geojson(route_id, store.get_run(run_id).get("plan")) if route_id else None
        )
        result = run_analysis(
            data=data,
            filename=filename,
            route_id=route_id,
            data_dir=data_dir,
            jobs_dir=data_dir / "jobs",
            progress_cb=report,
            loader_factory=loader_factory,
            graph=graph,
            context_points=context_points,
            map_data_dir=map_data_dir,
            stored_plan=stored_plan,
        )
        store.save_analysis(
            run_id,
            started_at=result.started_at,
            metrics=result.metrics,
            events=result.events,
            edge_stats=result.edge_stats,
            plan_geojson=result.plan_geojson,
            actual_geojson=result.actual_geojson,
            matched_geojson=result.matched_geojson,
        )
        write_status(
            run_dir,
            JobStatus(state="done", phase="done", progress=1.0, message="Hotovo"),
        )
        if route_id:
            try:
                RouteRegistry(store).set_status(route_id, "ran")
            except Exception:  # noqa: BLE001
                logger.warning(
                    "Failed to mark route %s as ran after run %s", route_id, run_id, exc_info=True
                )
    except AnalysisError as exc:
        fail(str(exc))
    except Exception:  # noqa: BLE001
        logger.exception("Run analysis %s failed", run_id)
        fail("Analýza záznamu selhala. Podrobnosti jsou v logu.")


def run_analysis_task(
    run_id: str, run_dir: str, data_dir: str, filename: str, route_id: str | None
) -> None:
    """Picklable ProcessPoolExecutor entry point for a run analysis."""
    execute_run_analysis(run_id, Path(run_dir), Path(data_dir), filename, route_id)

"""What a runner meets along one loop, place by place: relief, surface, greenery, landmarks.

Everything is measured along the route in kilometres from the start. The numbers below without a
source are this project's own judgement: they decide what is worth showing, not what is true.
"""
from __future__ import annotations

import logging
import math
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from typing import Any

import networkx as nx
import numpy as np
import shapely

from garmin_routes import elevation
from garmin_routes.elevation import ElevationSource
from garmin_routes.naming import Landmark, _shorten_name

logger = logging.getLogger(__name__)

LonLat = tuple[float, float]

PROFILE_POINTS = 240  # heights sent to the web: about one for every two pixels of the chart
STEEP_WINDOW_M = 200.0  # a slope is measured over this much; shorter ones are mostly SRTM noise
STEEP_MIN_PCT = 3.0
CLIMB_BREAK_M = 10.0  # going down this much ends a climb
CLIMB_EDGE_M = 2.0  # a climb starts and ends where the height leaves its ends by this much ...
CLIMB_EDGE_SHARE = 0.05  # ... or by this share of the gain, whichever is more
SURFACE_MIN_M = 30.0  # a shorter stretch (a crossing of a street) joins the one before it
WATER_NEAR_M = 50.0
POINT_NEAR_M = 50.0
PASSAGE_MIN_M = 200.0
PASSAGE_GAP_M = 75.0  # leaving the park for this long does not end the passage


@dataclass(frozen=True, slots=True)
class Climb:
    from_km: float
    to_km: float
    gain_m: float


@dataclass(frozen=True, slots=True)
class Steepest:
    from_km: float
    to_km: float
    grade_pct: float


@dataclass(frozen=True, slots=True)
class Relief:
    heights_m: tuple[float, ...]  # evenly spaced from the start to the end
    ascent_m: float
    descent_m: float
    climb: Climb | None = None  # the one with the biggest gain
    steepest: Steepest | None = None


@dataclass(frozen=True, slots=True)
class Surface:
    from_km: float
    to_km: float
    unpaved: bool


@dataclass(frozen=True, slots=True)
class Greenery:
    from_km: float
    to_km: float
    share: float  # 0-1 of the stretch inside greenery


@dataclass(frozen=True, slots=True)
class Passage:
    """The route running by water, through a park or a forest, or past a single place."""

    kind: str  # water, park, forest, square, historic, peak, viewpoint or museum
    name: str | None
    from_km: float
    to_km: float


@dataclass(frozen=True, slots=True)
class RoutePortrait:
    length_km: float
    farthest_at_km: float  # where the route is farthest from the start
    farthest_km: float  # and how far that is as the crow flies
    relief: Relief | None = None
    surfaces: tuple[Surface, ...] = ()
    greenery: tuple[Greenery, ...] = ()
    passages: tuple[Passage, ...] = ()


def biggest_climb(at_km: np.ndarray, heights: np.ndarray) -> Climb | None:
    """The climb with the biggest gain; small dips on the way up do not end it."""
    best: tuple[float, int, int] | None = None
    low = high = 0
    for i in range(1, heights.size):
        if heights[i] > heights[high]:
            high = i
            gain = float(heights[high] - heights[low])
            if best is None or gain > best[0]:
                best = (gain, low, high)
        elif heights[high] - heights[i] >= CLIMB_BREAK_M or heights[i] < heights[low]:
            low = high = i
    if best is None:
        return None
    _, low, high = best
    span = heights[low : high + 1]
    # The flat run-up and the flat top belong to the climb only on paper.
    edge = max(CLIMB_EDGE_M, CLIMB_EDGE_SHARE * float(span[-1] - span[0]))
    first = low + int(np.flatnonzero(span <= span[0] + edge)[-1])
    last = low + int(np.flatnonzero(span >= span[-1] - edge)[0])
    if last <= first:
        return None
    gain = float(heights[last] - heights[first])
    return Climb(float(at_km[first]), float(at_km[last]), gain)


def steepest_way_up(at_km: np.ndarray, heights: np.ndarray, step_m: float) -> Steepest | None:
    """The biggest average slope over STEEP_WINDOW_M."""
    window = round(STEEP_WINDOW_M / step_m)
    if heights.size <= window:
        return None
    run_m = (at_km[window:] - at_km[:-window]) * 1000.0
    grades = (heights[window:] - heights[:-window]) / np.maximum(run_m, 1.0) * 100.0
    i = int(np.argmax(grades))
    if grades[i] < STEEP_MIN_PCT:
        return None
    return Steepest(float(at_km[i]), float(at_km[i + window]), float(grades[i]))


def relief_of(raw_heights: Sequence[float], at_km: np.ndarray) -> Relief | None:
    """Relief from the heights of the resample() points at the given kilometres."""
    if len(raw_heights) < 2 or at_km[-1] <= 0:
        return None
    heights = elevation.smoothed(raw_heights)
    ascent, descent = elevation.climb(raw_heights)
    places = np.linspace(0.0, at_km[-1], min(PROFILE_POINTS, heights.size))
    return Relief(
        heights_m=tuple(float(h) for h in np.interp(places, at_km, heights)),
        ascent_m=ascent,
        descent_m=descent,
        climb=biggest_climb(at_km, heights),
        steepest=steepest_way_up(at_km, heights, elevation.SAMPLE_STEP_M),
    )


def ways_of(
    graph: nx.MultiDiGraph, node_ids: Sequence[int], length_km: float
) -> tuple[tuple[Surface, ...], tuple[Greenery, ...]]:
    """Surface and greenery along a node path; nothing when the graph does not know all of it."""
    legs: list[tuple[float, bool, float]] = []
    for u, v in zip(node_ids, node_ids[1:], strict=False):
        if not graph.has_edge(u, v):
            return (), ()
        # Parallel edges: the shortest one, as the planner takes it.
        data = min(graph[u][v].values(), key=lambda d: d.get("length", math.inf))
        legs.append(
            (
                float(data.get("length", 0.0)),
                bool(data.get("unpaved", False)),
                min(1.0, max(0.0, float(data.get("green_share", 0.0)))),
            )
        )
    total_m = sum(length for length, _, _ in legs)
    if total_m <= 0:
        return (), ()
    scale = length_km / total_m
    greenery: list[Greenery] = []
    joined: list[Surface] = []
    at = 0.0
    for length, unpaved, green in legs:
        begin, at = at, at + length
        greenery.append(Greenery(begin * scale, at * scale, green))
        if joined and joined[-1].unpaved == unpaved:
            joined[-1] = Surface(joined[-1].from_km, at * scale, unpaved)
        else:
            joined.append(Surface(begin * scale, at * scale, unpaved))
    surfaces: list[Surface] = []
    for part in joined:
        short = (part.to_km - part.from_km) * 1000.0 < SURFACE_MIN_M
        if surfaces and (short or surfaces[-1].unpaved == part.unpaved):
            surfaces[-1] = Surface(surfaces[-1].from_km, part.to_km, surfaces[-1].unpaved)
        else:
            surfaces.append(part)
    return tuple(surfaces), tuple(greenery)


def _passage_kind(landmark: Landmark) -> str | None:
    if landmark.category == "river":
        return "water"
    if landmark.category == "attraction":
        # Any tourism=* counts as an attraction (hotels too); only these can be named for sure.
        tourism = landmark.tags.get("tourism")
        return tourism if tourism in ("viewpoint", "museum") else None
    return None if landmark.category == "place" else landmark.category


def _runs(mask: np.ndarray, max_gap: int) -> list[tuple[int, int]]:
    """(first, last) index of every run of True; gaps of up to max_gap do not split a run."""
    runs: list[tuple[int, int]] = []
    for i in np.flatnonzero(mask).tolist():
        if runs and i - runs[-1][1] <= max_gap + 1:
            runs[-1] = (runs[-1][0], i)
        else:
            runs.append((i, i))
    return runs


def passages_of(
    points: Sequence[LonLat],
    at_km: np.ndarray,
    landmarks: Iterable[Landmark],
    water_areas: Iterable[Any] = (),
) -> tuple[Passage, ...]:
    """Landmarks and nameless ponds the route passes, in the order of their beginnings."""
    lon0, lat0 = points[0]
    scale = np.array([111_320.0 * max(0.01, math.cos(math.radians(lat0))), 110_540.0])

    def local(geom: Any) -> Any:
        return shapely.transform(geom, lambda xy: (xy - [lon0, lat0]) * scale)

    xy = (np.asarray(points, dtype=float) - [lon0, lat0]) * scale
    spots = shapely.points(xy)
    margin = max(WATER_NEAR_M, POINT_NEAR_M)
    around = shapely.box(*(xy.min(axis=0) - margin), *(xy.max(axis=0) + margin))

    wanted = [(kind, lm.display_name, lm.geom) for lm in landmarks if (kind := _passage_kind(lm))]
    wanted += [("water", None, geom) for geom in water_areas]
    max_gap = int(PASSAGE_GAP_M / elevation.SAMPLE_STEP_M)
    found: list[Passage] = []
    for kind, name, lonlat_geom in wanted:
        geom = local(lonlat_geom)
        if not shapely.intersects(around, geom):
            continue
        shapely.prepare(geom)
        if kind == "water":
            mask = shapely.dwithin(geom, spots, WATER_NEAR_M)
        elif geom.geom_type == "Point":
            mask = shapely.dwithin(geom, spots, POINT_NEAR_M)
        else:
            mask = shapely.intersects(geom, spots)
        single_place = kind not in ("water", "park", "forest")
        for first, last in _runs(mask, max_gap):
            begin, end = float(at_km[first]), float(at_km[last])
            if single_place or (end - begin) * 1000.0 >= PASSAGE_MIN_M:
                found.append(Passage(kind, _shorten_name(name) if name else None, begin, end))
    return tuple(sorted(found, key=lambda p: (p.from_km, p.to_km, p.kind, p.name or "")))


def route_portrait(
    coords: Sequence[LonLat],
    length_km: float,
    node_ids: Sequence[int],
    graph: nx.MultiDiGraph,
    landmarks: Sequence[Landmark],
    source: ElevationSource | None,
) -> RoutePortrait:
    """The portrait of a loop; a part whose data are missing or broken is left out."""
    points = elevation.resample(coords)
    line_m = elevation.line_length_m(coords)
    if len(points) < 2 or line_m <= 0 or length_km <= 0:
        return RoutePortrait(length_km, 0.0, 0.0)
    along_m = np.minimum(np.arange(len(points)) * elevation.SAMPLE_STEP_M, line_m)
    along_m[-1] = line_m
    # The track is a little thinned, the planned length is not: kilometres follow the plan.
    at_km = along_m / line_m * length_km

    relief = None
    if source is not None:
        try:
            heights = elevation.route_heights(source, coords)
            relief = relief_of(heights, at_km) if heights else None
        except Exception:  # noqa: BLE001 - elevation is a nicety
            logger.warning("Elevation of a loop failed", exc_info=True)
    try:
        passages = passages_of(points, at_km, landmarks, graph.graph.get("water_areas") or ())
    except Exception:  # noqa: BLE001 - one broken outline must not take the profile away
        logger.warning("Places along a loop failed", exc_info=True)
        passages = ()
    surfaces, greenery = ways_of(graph, node_ids, length_km)

    away_m = np.array([elevation.line_length_m([points[0], p]) for p in points])
    far = int(np.argmax(away_m))
    return RoutePortrait(
        length_km=length_km,
        farthest_at_km=float(at_km[far]),
        farthest_km=float(away_m[far]) / 1000.0,
        relief=relief,
        surfaces=surfaces,
        greenery=greenery,
        passages=passages,
    )

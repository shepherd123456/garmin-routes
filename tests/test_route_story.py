"""The portrait of a loop (relief, surface, places) and the story told from it: synthetic data."""

from __future__ import annotations

import gzip
import json
import math
import re
from pathlib import Path

import networkx as nx
import numpy as np
import pytest
import shapely

from garmin_routes.ai.review import route_facts
from garmin_routes.elevation import ElevationSource
from garmin_routes.naming import Landmark
from garmin_routes.route_portrait import (
    Climb,
    Greenery,
    Passage,
    Relief,
    RoutePortrait,
    Steepest,
    Surface,
    biggest_climb,
    passages_of,
    relief_of,
    route_portrait,
    steepest_way_up,
    ways_of,
)
from garmin_routes.route_story import tell_story

LAT0, LON0 = 10.5, 20.5  # nowhere near anybody's home
KX = 111_320.0 * math.cos(math.radians(LAT0))


def _at(x_m: float, y_m: float) -> tuple[float, float]:
    return LON0 + x_m / KX, LAT0 + y_m / 110_540.0


def _km(n: int, step_m: float = 25.0) -> np.ndarray:
    return np.arange(n) * step_m / 1000.0


def _story(portrait: RoutePortrait, **shares: float) -> str:
    values = {"green_pct": 40.0, "unpaved_pct": 30.0, "overlap_pct": 5.0, **shares}
    return tell_story(portrait, **values).replace("\u00a0", " ")


def _sentences(story: str) -> list[str]:
    return re.split(r"(?<=[^\d]\.) (?=[A-ZČŘŠŽ])", story)


def _relief(points_km_m: list[tuple[float, float]], **more: object) -> Relief:
    km, metres = zip(*points_km_m, strict=True)
    heights = np.interp(np.linspace(0, km[-1], 200), km, metres)
    ups = np.diff(heights)
    return Relief(
        heights_m=tuple(heights),
        ascent_m=float(ups[ups > 0].sum()),
        descent_m=float(-ups[ups < 0].sum()),
        **more,  # type: ignore[arg-type]
    )


# --- relief -------------------------------------------------------------------------------------


def test_the_biggest_climb_starts_where_the_hill_does() -> None:
    flat, up, top = np.full(80, 200.0), np.linspace(200, 250, 41), np.full(40, 250.0)
    down = np.linspace(250, 200, 41)
    heights = np.concatenate([flat, up, top, down])
    climb = biggest_climb(_km(heights.size), heights)
    assert climb is not None
    assert climb.from_km == pytest.approx(2.0, abs=0.1)  # not at the start of the plain
    assert climb.to_km == pytest.approx(3.0, abs=0.1)
    assert climb.gain_m == pytest.approx(50, abs=5)


def test_a_dip_does_not_split_a_climb_but_a_valley_does() -> None:
    dip = np.concatenate([np.linspace(0, 40, 40), np.linspace(40, 35, 10), np.linspace(35, 70, 40)])
    climb = biggest_climb(_km(dip.size), dip)
    assert climb is not None and climb.gain_m > 60
    ups_and_down = [np.linspace(0, 40, 40), np.linspace(40, 5, 40), np.linspace(5, 50, 40)]
    valley = np.concatenate(ups_and_down)
    climb = biggest_climb(_km(valley.size), valley)
    assert climb is not None and climb.from_km > 1.5 and climb.gain_m < 46


def test_no_climb_on_the_way_down_and_no_steep_stretch_on_a_plain() -> None:
    down = np.linspace(300, 200, 100)
    assert biggest_climb(_km(100), down) is None
    assert steepest_way_up(_km(100), down, 25.0) is None
    assert steepest_way_up(_km(100), np.full(100, 200.0), 25.0) is None
    assert steepest_way_up(_km(5), np.linspace(0, 50, 5), 25.0) is None  # shorter than the window


def test_the_steepest_stretch_is_an_average_over_200_metres() -> None:
    heights = np.concatenate([np.full(40, 100.0), np.linspace(102.5, 120, 8), np.full(40, 120.0)])
    steep = steepest_way_up(_km(heights.size), heights, 25.0)
    assert steep is not None
    assert steep.grade_pct == pytest.approx(10.0)
    assert steep.from_km == pytest.approx(0.975) and steep.to_km == pytest.approx(1.175)


def test_a_long_route_sends_a_limited_number_of_heights() -> None:
    relief = relief_of([200.0] * 2000, _km(2000))
    assert relief is not None and len(relief.heights_m) == 240
    assert relief.climb is None and relief.steepest is None and relief.ascent_m == 0
    assert relief_of([200.0], _km(1)) is None


# --- surface and places -------------------------------------------------------------------------


def _path_graph(edges: list[tuple[float, bool, float]]) -> nx.MultiDiGraph:
    graph = nx.MultiDiGraph()
    for i, (length, unpaved, green) in enumerate(edges):
        graph.add_edge(i, i + 1, length=length, unpaved=unpaved, green_share=green)
    return graph


def test_surfaces_follow_each_other_and_slivers_join_the_stretch_before() -> None:
    graph = _path_graph(
        [(400, False, 0), (100, False, 0), (12, True, 0), (88, False, 0), (600, True, 1)]
    )
    surfaces, greenery = ways_of(graph, [0, 1, 2, 3, 4, 5], 2.4)  # the plan says twice as long
    assert [(s.from_km, s.to_km, s.unpaved) for s in surfaces] == [
        (0.0, pytest.approx(1.2), False),
        (pytest.approx(1.2), pytest.approx(2.4), True),
    ]
    assert greenery[-1].share == 1.0 and greenery[-1].to_km == pytest.approx(2.4)


def test_an_unknown_edge_means_no_surface_at_all() -> None:
    assert ways_of(_path_graph([(400, False, 0)]), [0, 1, 7], 1.0) == ((), ())
    assert ways_of(nx.MultiDiGraph(), [], 1.0) == ((), ())


def test_passages_by_kind_length_and_distance() -> None:
    points = [_at(x, 0) for x in range(0, 3001, 25)]
    at_km = _km(len(points))
    river = shapely.LineString([_at(0, 30), _at(1000, 30)])
    far_river = shapely.LineString([_at(0, 300), _at(3000, 300)])
    crossed = shapely.LineString([_at(2500, -500), _at(2500, 500)])
    park = shapely.box(*_at(1500, -50), *_at(2200, 50))
    pond = shapely.box(*_at(2600, 20), *_at(2900, 200))
    landmarks = [
        Landmark(1, "line", "river", "Smyslená", river),
        Landmark(2, "line", "river", "Daleká", far_river),
        Landmark(3, "line", "river", "Křížená", crossed),  # only a bridge over it
        Landmark(4, "area", "park", "Zkušební sad", park),
        Landmark(5, "point", "historic", "Kamenný sloup", shapely.Point(_at(1200, 20))),
        Landmark(6, "point", "attraction", "Hotel", shapely.Point(_at(1300, 0)), None,
                 {"tourism": "hotel"}),
        Landmark(7, "point", "place", "Čtvrť", shapely.Point(_at(1300, 0))),
    ]
    found = passages_of(points, at_km, landmarks, [pond])
    assert [(p.kind, p.name) for p in found] == [
        ("water", "Smyslená"),
        ("historic", "Kamenný sloup"),
        ("park", "Zkušební sad"),
        ("water", None),
    ]
    assert found[2].from_km == pytest.approx(1.5, abs=0.03)
    assert found[2].to_km == pytest.approx(2.2, abs=0.03)


def test_there_and_back_passes_the_park_twice() -> None:
    xs = [*range(0, 2001, 25), *range(1975, -1, -25)]
    points = [_at(x, 0) for x in xs]
    park = Landmark(1, "area", "park", "Sad", shapely.box(*_at(300, -50), *_at(800, 50)))
    assert len(passages_of(points, _km(len(points)), [park])) == 2


def test_a_portrait_from_a_graph_a_tile_and_landmarks(tmp_path: Path) -> None:
    ramp = np.tile(np.arange(121, dtype=np.int16) * 40 + 200, (121, 1))  # rises eastwards
    tile = gzip.compress(ramp.astype(">i2").tobytes())
    source = ElevationSource(tmp_path, fetch=lambda _name: tile)
    coords = [_at(0, 0), _at(2000, 0), _at(2000, 200), _at(0, 200), _at(0, 0)]
    graph = nx.MultiDiGraph()
    for i, length in enumerate([2000, 200, 2000, 200]):
        graph.add_edge(i, i + 1, length=length, unpaved=i == 2, green_share=0.0)
    broken = Landmark(1, "area", "park", "Bez obrysu", None)
    portrait = route_portrait(coords, 4.4, [0, 1, 2, 3, 4], graph, [broken], source)
    assert portrait.passages == ()  # a broken outline costs only the places
    assert portrait.relief is not None and portrait.relief.climb is not None
    assert portrait.relief.climb.from_km < 0.3 and portrait.relief.climb.to_km > 1.7
    assert portrait.farthest_at_km == pytest.approx(2.2, abs=0.05)
    assert portrait.farthest_km == pytest.approx(2.01, abs=0.02)
    assert [s.unpaved for s in portrait.surfaces] == [False, True, False]
    no_heights = route_portrait(coords, 4.4, [], nx.MultiDiGraph(), [], None)
    assert no_heights.relief is None and no_heights.surfaces == ()


# --- the story ----------------------------------------------------------------------------------

HILLY = RoutePortrait(
    length_km=10.0,
    farthest_at_km=6.0,
    farthest_km=3.24,
    relief=_relief(
        [(0, 200), (3.6, 202), (5.0, 262), (7, 230), (8.5, 222), (10, 200)],
        climb=Climb(3.6, 5.0, 60.0),
        steepest=Steepest(4.2, 4.4, 8.3),
    ),
    passages=(
        Passage("water", "Smyslená", 0.1, 1.6),
        Passage("historic", "Kamenný sloup", 4.9, 5.0),
        Passage("park", "Zkušební sad", 8.4, 9.9),
    ),
)


def test_a_hilly_loop_is_told_in_the_order_of_the_run() -> None:
    story = _story(HILLY)
    assert _sentences(story) == [
        "Na rozehřátí je rovina podél vody (Smyslená).",
        "Hlavní stoupání začíná kolem 4. km: 60 m výš na 1,4 km, "
        "v nejprudších 200 metrech má sklon 8 %.",
        "Kolem 6. km jsi nejdál od startu, 3,2 km vzdušnou čarou.",
        "Domů to jde z kopce parkem (Zkušební sad).",
    ]


def test_numbers_do_not_part_from_their_units() -> None:
    story = tell_story(HILLY, green_pct=40, unpaved_pct=30, overlap_pct=5)
    for part in ("4.\u00a0km", "60\u00a0m výš", "1,4\u00a0km", "8\u00a0%", "3,2\u00a0km"):
        assert part in story
    assert "200 metrech" in story


def test_without_elevation_the_story_says_nothing_about_hills() -> None:
    portrait = RoutePortrait(
        10.2, 5.1, 3.0, surfaces=(Surface(0, 9.0, False), Surface(9.0, 10.2, True))
    )
    story = _story(portrait)
    assert 2 <= len(_sentences(story)) <= 4
    assert "po zpevněných cestách" in story
    for word in ("kopc", "stoup", "rovin", "nejvýš", "výš"):
        assert word not in story


def test_a_bare_loop_still_gets_two_sentences() -> None:
    story = _story(RoutePortrait(7.0, 3.5, 2.0), green_pct=72)
    assert _sentences(story)[0] == "Okruh měří 7,0 km a 72 % vede zelení."
    assert len(_sentences(story)) == 2
    tiny = _story(RoutePortrait(3.0, 1.0, 0.1), green_pct=10)
    assert len(_sentences(tiny)) == 2


def test_a_flat_loop_through_one_park_names_it_once() -> None:
    relief = _relief([(0, 210), (4, 213), (8, 210)])
    passages = tuple(Passage("park", "Zkušební sad", a, a + 1.5) for a in (0.0, 6.5))
    story = _story(RoutePortrait(8.0, 4.0, 2.5, relief=relief, passages=passages))
    assert story.count("Zkušební sad") == 1
    assert "znovu parkem" in story
    assert "prakticky rovná" in story


def test_rolling_country_is_not_called_flat() -> None:
    relief = Relief(heights_m=(200.0, 210.0) * 50, ascent_m=180.0, descent_m=180.0)
    assert "trasa se vlní: dohromady nastoupáš 180 m" in _story(
        RoutePortrait(10.0, 5.0, 3.0, relief=relief)
    )


def test_a_short_walk_through_a_park_does_not_stand_for_the_start() -> None:
    greenery = (Greenery(0.0, 10.0, 0.3),)
    passages = (Passage("park", "Kousek", 0.0, 0.3),)
    story = _story(RoutePortrait(10.0, 5.0, 3.0, greenery=greenery, passages=passages))
    assert "Kousek" not in story and "zelení" not in story


def test_a_place_on_the_way_fills_a_free_sentence() -> None:
    passages = (Passage("viewpoint", "Skalka", 2.9, 3.0),)
    story = _story(RoutePortrait(10.0, 5.0, 3.0, passages=passages))
    assert "Kolem 3. km mineš vyhlídku (Skalka)." in story
    assert story.index("Skalka") < story.index("5. km")


def test_running_the_same_way_twice_is_said() -> None:
    assert "Asi 45 % trasy běžíš po stejné cestě podruhé." in _story(
        RoutePortrait(10.0, 5.0, 4.0), overlap_pct=45
    )


def test_stories_differ_by_the_facts_and_stay_put() -> None:
    lengths = (9.97, 9.98, 9.99, 10.0, 10.01, 10.02)
    stories = {
        _story(
            RoutePortrait(km, HILLY.farthest_at_km, 3.24, HILLY.relief, passages=HILLY.passages)
        )
        for km in lengths
    }
    assert len(stories) == 6
    assert _story(HILLY) == _story(HILLY)


def test_the_model_never_sees_the_story_or_the_profile() -> None:
    props = {
        "profile": "nature",
        "length_km": 10.0,
        "ascent_m": 60,
        "story": "Začátek vede podél vody (Smyslená).",
        "elevation": {"heights_m": [200.0, 201.0]},
        "surfaces": [{"from_km": 0, "to_km": 10, "unpaved": True}],
    }
    sent = json.dumps(route_facts(props), ensure_ascii=False)
    assert "Smyslená" not in sent and "heights_m" not in sent and "surfaces" not in sent

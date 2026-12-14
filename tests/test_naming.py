from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import networkx as nx
import pytest
import shapely
from fastapi.testclient import TestClient

from garmin_routes.api.app import create_app
from garmin_routes.api.schemas import JobCreateRequest, StartPoint
from garmin_routes.api.settings import Settings
from garmin_routes.api.worker import _name_routes, execute_job
from garmin_routes.config import LoopProfile
from garmin_routes.extract import OsmTileStore
from garmin_routes.learning.registry import (
    InvalidStatusError,
    RouteNotFoundError,
    RouteRegistry,
)
from garmin_routes.learning.store import LearningStore
from garmin_routes.loops import LoopResult
from garmin_routes.models import Coordinate, Route, Waypoint
from garmin_routes.naming import (
    CODE_ALPHABET,
    CODE_LENGTH,
    Landmark,
    build_naming,
    format_km,
    gpx_filename,
    make_code,
    make_title,
    pick_landmarks,
    shorten_title,
    slugify_ascii,
    street_lengths,
)

# ---------------------------------------------------------------------------
# Codes
# ---------------------------------------------------------------------------


def test_make_code_uses_safe_alphabet_and_length() -> None:
    code = make_code("job1", 1)
    assert len(code) == CODE_LENGTH
    assert all(ch in CODE_ALPHABET for ch in code)
    for ambiguous in "01ILOU":
        assert ambiguous not in code or ambiguous in CODE_ALPHABET  # alphabet excludes them


def test_code_alphabet_excludes_ambiguous_characters() -> None:
    for ch in "01ILOU":
        assert ch not in CODE_ALPHABET


def test_make_code_is_deterministic() -> None:
    assert make_code("job1", 1) == make_code("job1", 1)
    assert make_code("job1", 1) != make_code("job1", 2)
    assert make_code("job1", 1) != make_code("job2", 1)


def test_make_code_avoids_taken_codes() -> None:
    first = make_code("jobX", 1)
    taken = {first}
    second = make_code("jobX", 1, taken=lambda c: c in taken)
    assert second != first
    assert len(second) == CODE_LENGTH


def test_make_code_handles_always_taken_gracefully() -> None:
    code = make_code("jobY", 1, taken=lambda c: True)
    assert len(code) == CODE_LENGTH


# ---------------------------------------------------------------------------
# Titles, filenames
# ---------------------------------------------------------------------------


def test_format_km_uses_comma_decimal() -> None:
    assert format_km(10.2) == "10,2"
    assert format_km(9.96) == "10,0"


def test_make_title_with_and_without_landmarks() -> None:
    assert make_title(["Bezruč Park"], 10.2, "AB3C") == "Bezruč Park · 10,2 km · AB3C"
    assert make_title(["Park", "Řeka"], 10.2, "AB3C") == "Park – Řeka · 10,2 km · AB3C"
    assert make_title([], 10.2, "AB3C") == "10,2 km · AB3C"


def test_shorten_title_preserves_code_suffix() -> None:
    long_title = "Velmi dlouhý název parku co nebude cely – Jina Lokace · 10,2 km · AB3C"
    short = shorten_title(long_title, "AB3C", limit=40)
    assert len(short) <= 40
    assert short.endswith(" · AB3C")


def test_shorten_title_noop_when_already_short() -> None:
    title = "Park · 10,2 km · AB3C"
    assert shorten_title(title, "AB3C", limit=40) == title


def test_slugify_ascii_strips_diacritics() -> None:
    assert slugify_ascii("Bezruč Park") == "bezruc-park"
    assert slugify_ascii("") == "trasa"


def test_gpx_filename_format() -> None:
    name = gpx_filename(["Bezruč Park"], "Olomouc", 10.24, "AB3C")
    assert name == "bezruc-park_10.2km_AB3C.gpx"
    name2 = gpx_filename([], "Olomouc", 10.24, "AB3C")
    assert name2 == "olomouc_10.2km_AB3C.gpx"


def test_build_naming_falls_back_to_start_label_in_title_and_filename() -> None:
    naming = build_naming("job1", 1, 10.0, [], "Olomouc")
    assert naming.title.startswith("Olomouc · 10,0 km · ")
    assert naming.gpx_filename.startswith("olomouc_10.0km_")
    assert naming.landmarks == []


def test_build_naming_with_landmarks() -> None:
    naming = build_naming("job1", 1, 10.0, ["Bezruč Park"], "Olomouc")
    assert naming.title.startswith("Bezruč Park · 10,0 km · ")
    assert naming.landmarks == ["Bezruč Park"]


# ---------------------------------------------------------------------------
# pick_landmarks
# ---------------------------------------------------------------------------


def _square_route(center_lon: float, center_lat: float, half: float) -> list[tuple[float, float]]:
    return [
        (center_lon - half, center_lat - half),
        (center_lon + half, center_lat - half),
        (center_lon + half, center_lat + half),
        (center_lon - half, center_lat + half),
        (center_lon - half, center_lat - half),
    ]


def _through_route(
    lat: float = 49.59, lon_from: float = 17.0, lon_to: float = 17.5
) -> list[tuple[float, float]]:
    """A straight east-west route at `lat`, crossing through any landmark centred on it."""
    return [(lon_from, lat), (lon_to, lat)]


def _park_at(lon_center: float, lon_width: float, name: str, **kwargs: Any) -> Landmark:
    half = lon_width / 2
    return Landmark(
        lm_id=hash(name) & 0xFFFF,
        kind="area",
        category="park",
        name=name,
        geom=shapely.Polygon(
            [
                (lon_center - half, 49.588),
                (lon_center + half, 49.588),
                (lon_center + half, 49.592),
                (lon_center - half, 49.592),
            ]
        ),
        **kwargs,
    )


def test_pick_landmarks_selects_containing_park() -> None:
    route = _through_route()
    park = _park_at(17.25, 0.004, "Bezruč Park")  # ~290m overlap
    names = pick_landmarks(route, [park], length_km=10.0)
    assert names == ["Bezruč Park"]


def test_pick_landmarks_skips_barely_touching_area() -> None:
    route = [(17.0, 49.0), (17.001, 49.0)]  # very short, won't overlap much
    park = Landmark(
        lm_id=1,
        kind="area",
        category="park",
        name="Far Park",
        geom=shapely.Polygon([(18.0, 50.0), (18.001, 50.0), (18.001, 50.001), (18.0, 50.001)]),
    )
    assert pick_landmarks(route, [park], length_km=10.0) == []


def test_pick_landmarks_point_within_radius() -> None:
    route = _through_route()
    viewpoint = Landmark(
        lm_id=2,
        kind="point",
        category="attraction",
        name="Vyhlídka",
        geom=shapely.Point(17.25, 49.59),
    )
    names = pick_landmarks(route, [viewpoint], length_km=10.0)
    assert names == ["Vyhlídka"]


def test_pick_landmarks_point_outside_radius_is_dropped() -> None:
    route = _through_route()
    far_point = Landmark(
        lm_id=2,
        kind="point",
        category="attraction",
        name="Daleko",
        geom=shapely.Point(17.30, 49.65),
    )
    assert pick_landmarks(route, [far_point], length_km=10.0) == []


def test_pick_landmarks_limits_to_two_for_short_routes() -> None:
    route = _through_route(lon_from=17.19, lon_to=17.30)
    landmarks = [
        _park_at(17.20 + i * 0.01, 0.004, f"Park {i}") for i in range(3)
    ]
    names = pick_landmarks(route, landmarks, length_km=10.0)
    assert len(names) == 2


def test_pick_landmarks_allows_three_for_long_routes() -> None:
    route = _through_route(lon_from=17.19, lon_to=17.30)
    landmarks = [
        _park_at(17.20 + i * 0.01, 0.004, f"Park {i}") for i in range(3)
    ]
    names = pick_landmarks(route, landmarks, length_km=20.0)
    assert len(names) == 3


def test_pick_landmarks_drops_duplicate_and_substring_names() -> None:
    route = _through_route()
    a = _park_at(17.25, 0.004, "Smetanovy sady")
    b = _park_at(17.2501, 0.004, "sady")  # substring of "Smetanovy sady", overlapping area
    names = pick_landmarks(route, [a, b], length_km=10.0)
    assert len(names) == 1


def test_pick_landmarks_prefers_czech_name_and_shortens() -> None:
    long_name = "A" * 60
    lm = _park_at(17.25, 0.004, long_name, name_cs="Krátký park")
    names = pick_landmarks(_through_route(), [lm], length_km=10.0)
    assert names == ["Krátký park"]


def test_pick_landmarks_wiki_bonus_outranks_plain_landmark_of_similar_size() -> None:
    route = _through_route(lon_from=17.19, lon_to=17.30)
    # plain_large has the biggest raw overlap; plain_small and famous have (near-)identical
    # raw overlap, but famous carries a wikidata tag, which should promote it above both.
    plain_large = _park_at(17.20, 0.0042, "Plain Large")  # ~300m
    plain_small = _park_at(17.22, 0.0021, "Plain Small")  # ~150m
    famous = _park_at(17.24, 0.0021, "Famous Park", tags={"wikidata": "Q123"})  # ~150m * 2.25 bonus
    names = pick_landmarks(route, [plain_large, plain_small, famous], length_km=10.0)
    assert len(names) == 2
    assert "Famous Park" in names
    assert "Plain Small" not in names


def test_pick_landmarks_matches_river_line() -> None:
    river = Landmark(
        lm_id=1,
        kind="line",
        category="river",
        name="Řeka Morava",
        geom=shapely.LineString([(17.20, 49.59), (17.30, 49.59)]),
    )
    route = _through_route(lon_from=17.22, lon_to=17.28)
    names = pick_landmarks(route, [river], length_km=10.0)
    assert names == ["Řeka Morava"]


def test_pick_landmarks_empty_inputs() -> None:
    assert pick_landmarks([], [], length_km=10.0) == []
    assert pick_landmarks(_square_route(17.25, 49.59, 0.01), [], length_km=10.0) == []


# ---------------------------------------------------------------------------
# street_lengths / _name_routes fallback chain
# ---------------------------------------------------------------------------


def test_street_lengths_sums_named_edges_along_path() -> None:
    graph = nx.MultiDiGraph()
    graph.add_edge(1, 2, length=100.0, name="Hlavní")
    graph.add_edge(2, 3, length=50.0, name="Hlavní")
    graph.add_edge(3, 4, length=30.0, name="Vedlejší")
    totals = street_lengths(graph, [1, 2, 3, 4])
    assert totals["Hlavní"] == pytest.approx(150.0)
    assert totals["Vedlejší"] == pytest.approx(30.0)


def test_street_lengths_ignores_unnamed_and_missing_edges() -> None:
    graph = nx.MultiDiGraph()
    graph.add_edge(1, 2, length=100.0)
    totals = street_lengths(graph, [1, 2, 99])
    assert totals == {}


def _loop_result(node_ids: tuple[int, ...] = ()) -> LoopResult:
    start = Coordinate(lat=49.59, lon=17.25)
    route = Route(
        track=[start, Coordinate(lat=start.lat + 0.001, lon=start.lon + 0.001), start],
        waypoints=[Waypoint("Start/Finish", start)],
        length_m=1000.0,
    )
    return LoopResult(
        file_name="x.gpx",
        profile=LoopProfile.NATURE,
        target_km=1.0,
        variant_index=1,
        route=route,
        length_km=1.0,
        green_share_pct=10.0,
        unpaved_share_pct=10.0,
        max_distance_from_start_km=0.3,
        overlap_pct=0.0,
        hotspots_used=0,
        node_ids=node_ids,
    )


def test_name_routes_falls_back_to_street_then_place_then_start_label() -> None:
    req = JobCreateRequest(
        start=StartPoint(lat=49.59, lon=17.25, label="Olomouc"),
        profiles=["nature"],
    )
    graph = nx.MultiDiGraph()
    graph.add_edge(1, 2, length=500.0, name="Dlouhá ulice")

    # With a matching street in the graph path, the street name wins.
    res = _loop_result(node_ids=(1, 2))
    namings = _name_routes("job1", req, [res], graph, [], None)
    naming = next(iter(namings.values()))
    assert naming.title.startswith("Dlouhá ulice · ")

    # No node path at all -> falls through to a nearby place.
    place = Landmark(
        lm_id=1,
        kind="point",
        category="place",
        name="Předměstí",
        geom=shapely.Point(17.2505, 49.5905),
    )
    res_no_path = _loop_result(node_ids=())
    namings2 = _name_routes("job1", req, [res_no_path], graph, [place], None)
    naming2 = next(iter(namings2.values()))
    assert naming2.title.startswith("Předměstí · ")

    # No street, no place -> falls back to the user-provided start label.
    namings3 = _name_routes("job1", req, [res_no_path], graph, [], None)
    naming3 = next(iter(namings3.values()))
    assert naming3.title.startswith("Olomouc · ")


def test_name_routes_produces_unique_codes_within_a_job() -> None:
    req = JobCreateRequest(
        start=StartPoint(lat=49.59, lon=17.25, label="Olomouc"), profiles=["nature"]
    )
    results = [_loop_result() for _ in range(5)]
    namings = _name_routes("job1", req, results, nx.MultiDiGraph(), [], None)
    codes = {n.code for n in namings.values()}
    assert len(codes) == len(results)


# ---------------------------------------------------------------------------
# Tile cache round-trip: synthetic OSM XML -> OsmTileStore.build -> load_landmarks
# ---------------------------------------------------------------------------

_LANDMARK_OSM_XML = """<?xml version="1.0" encoding="UTF-8"?>
<osm version="0.6" generator="test">
  <node id="1" lat="49.5890" lon="17.2490"/>
  <node id="2" lat="49.5890" lon="17.2510"/>
  <node id="3" lat="49.5910" lon="17.2510"/>
  <node id="4" lat="49.5910" lon="17.2490"/>
  <way id="10">
    <nd ref="1"/>
    <nd ref="2"/>
    <nd ref="3"/>
    <nd ref="4"/>
    <nd ref="1"/>
    <tag k="leisure" v="park"/>
    <tag k="name" v="Smetanovy sady"/>
  </way>
  <node id="20" lat="49.5950" lon="17.2550"/>
  <node id="21" lat="49.5960" lon="17.2560"/>
  <way id="11">
    <nd ref="20"/>
    <nd ref="21"/>
    <tag k="waterway" v="river"/>
    <tag k="name" v="Řeka Morava"/>
  </way>
  <node id="30" lat="49.5900" lon="17.2500">
    <tag k="tourism" v="viewpoint"/>
    <tag k="name" v="Vyhlídka"/>
  </node>
  <node id="31" lat="49.5901" lon="17.2501">
    <tag k="place" v="suburb"/>
    <tag k="name" v="Nove Predmesti"/>
  </node>
  <node id="32" lat="49.5902" lon="17.2502">
    <tag k="tourism" v="viewpoint"/>
  </node>
</osm>
"""


def test_tile_build_stores_named_landmarks(tmp_path: Path) -> None:
    osm_path = tmp_path / "tiny.osm"
    osm_path.write_text(_LANDMARK_OSM_XML, encoding="utf-8")
    data_dir = tmp_path / "data"
    tile_store = OsmTileStore(data_dir=data_dir)
    tile_dir = tile_store.tile_dir_for(osm_path)

    tile_store.build(osm_path, tile_dir)

    center = Coordinate(lat=49.5900, lon=17.2510)
    landmarks = tile_store.load_landmarks(tile_dir, center, radius_m=5000)
    by_name = {lm.name: lm for lm in landmarks}

    assert "Smetanovy sady" in by_name
    assert by_name["Smetanovy sady"].kind == "area"
    assert by_name["Smetanovy sady"].category == "park"

    assert "Řeka Morava" in by_name
    assert by_name["Řeka Morava"].kind == "line"
    assert by_name["Řeka Morava"].category == "river"

    assert "Vyhlídka" in by_name
    assert by_name["Vyhlídka"].kind == "point"
    assert by_name["Vyhlídka"].category == "attraction"

    assert "Nove Predmesti" in by_name
    assert by_name["Nove Predmesti"].category == "place"

    # The unnamed viewpoint must not show up as a landmark.
    assert "" not in by_name
    assert all(lm.name for lm in landmarks)


# ---------------------------------------------------------------------------
# RouteRegistry
# ---------------------------------------------------------------------------


def _registry(tmp_path: Path) -> RouteRegistry:
    return RouteRegistry(LearningStore(tmp_path / "learning.sqlite"))


def _add(
    registry: RouteRegistry,
    route_id: str = "job1-nature-1",
    code: str = "ABCD",
    job_id: str = "job1",
) -> bool:
    return registry.add_route(
        route_id=route_id,
        code=code,
        title=f"Trasa · 10,0 km · {code}",
        landmarks=["Park"],
        job_id=job_id,
        profile="nature",
        length_km=10.0,
        start_label="Olomouc",
        start_lat=49.59,
        start_lon=17.25,
        gpx_filename=f"{code}.gpx",
    )


def test_registry_add_and_get(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    _add(registry)
    route = registry.get_route("job1-nature-1")
    assert route.code == "ABCD"
    assert route.status == "proposed"
    assert route.display_title == route.title


def test_registry_add_is_idempotent(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    assert _add(registry) is True
    assert _add(registry) is False  # second insert with same route_id is a no-op
    assert len(registry.list_routes()) == 1


def test_registry_code_taken(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    _add(registry)
    assert registry.code_taken("ABCD")
    assert not registry.code_taken("ZZZZ")


def test_registry_get_missing_route_raises(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    with pytest.raises(RouteNotFoundError):
        registry.get_route("nope")


def test_registry_status_transitions_are_forward_only(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    _add(registry)
    registry.set_status("job1-nature-1", "ran")
    # Attempting to move backward to "proposed" is a no-op.
    route = registry.set_status("job1-nature-1", "proposed")
    assert route.status == "ran"
    # Forward again works.
    route = registry.set_status("job1-nature-1", "learned")
    assert route.status == "learned"


def test_registry_choose_is_idempotent_and_sets_chosen_at(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    _add(registry)
    route = registry.choose("job1-nature-1")
    assert route.status == "chosen"
    assert route.chosen_at is not None
    first_chosen_at = route.chosen_at
    route = registry.choose("job1-nature-1")  # idempotent
    assert route.chosen_at == first_chosen_at


def test_registry_choose_never_downgrades_a_later_status(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    _add(registry)
    registry.set_status("job1-nature-1", "ran")
    route = registry.choose("job1-nature-1")
    assert route.status == "ran"  # choose() does not downgrade


def test_registry_set_user_title_strips_and_truncates(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    _add(registry)
    route = registry.set_user_title("job1-nature-1", "  Moje trasa  ")
    assert route.user_title == "Moje trasa"
    assert route.display_title == "Moje trasa"
    route = registry.set_user_title("job1-nature-1", "x" * 200)
    assert len(route.user_title) == 80
    route = registry.set_user_title("job1-nature-1", "")
    assert route.user_title is None
    assert route.display_title == route.title


def test_registry_list_routes_filters_by_status(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    _add(registry, route_id="job1-nature-1", code="AAAA")
    _add(registry, route_id="job1-nature-2", code="BBBB")
    registry.choose("job1-nature-2")
    proposed = registry.list_routes(["proposed"])
    chosen = registry.list_routes(["chosen"])
    assert [r.route_id for r in proposed] == ["job1-nature-1"]
    assert [r.route_id for r in chosen] == ["job1-nature-2"]


def test_registry_list_routes_rejects_unknown_status(tmp_path: Path) -> None:
    registry = _registry(tmp_path)
    with pytest.raises(InvalidStatusError):
        registry.list_routes(["bogus"])


def _old_job(jobs_dir: Path, job_id: str, route_id: str, length_km: float = 10.0) -> None:
    job_dir = jobs_dir / job_id
    (job_dir / "gpx").mkdir(parents=True, exist_ok=True)
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "geometry": {"type": "Point", "coordinates": [17.25, 49.59]},
                "properties": {"kind": "start", "label": "Olomouc"},
            },
            {
                "type": "Feature",
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[17.25, 49.59], [17.26, 49.60], [17.25, 49.59]],
                },
                "properties": {
                    "id": route_id,
                    "profile": "nature",
                    "length_km": length_km,
                    "green_pct": 10.0,
                    "unpaved_pct": 10.0,
                    "max_dist_km": 1.0,
                    "overlap_pct": 0.0,
                    "hotspots_used": 0,
                },
            },
        ],
    }
    (job_dir / "routes.geojson").write_text(json.dumps(geojson), encoding="utf-8")


def test_old_jobs_are_migrated_lazily_and_only_once(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    _old_job(jobs_dir, "oldjob1", "oldjob1-nature-1")
    registry = _registry(tmp_path)

    added = registry.sync_from_jobs(jobs_dir)
    assert added == 1
    route = registry.get_route("oldjob1-nature-1")
    assert len(route.code) == 4
    assert route.title.endswith(f" · {route.code}")

    # Running it again doesn't duplicate or re-add the same route.
    added_again = registry.sync_from_jobs(jobs_dir)
    assert added_again == 0
    assert len(registry.list_routes()) == 1


def test_known_jobs_are_not_parsed_again_and_public_jobs_never_join(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    from garmin_routes.api.schemas import RoutesGeoJson
    from garmin_routes.learning.registry import PUBLIC_MARKER

    jobs_dir = tmp_path / "jobs"
    _old_job(jobs_dir, "oldjob1", "oldjob1-nature-1")
    _old_job(jobs_dir, "stranger", "stranger-nature-1")
    (jobs_dir / "stranger" / PUBLIC_MARKER).touch()
    registry = _registry(tmp_path)
    assert registry.sync_from_jobs(jobs_dir) == 1

    parsed: list[str] = []
    original = RoutesGeoJson.model_validate_json.__func__  # type: ignore[attr-defined]

    def counting(cls: type, data: str, *args: object, **kwargs: object) -> object:
        parsed.append(data)
        return original(cls, data, *args, **kwargs)

    monkeypatch.setattr(RoutesGeoJson, "model_validate_json", classmethod(counting))
    assert registry.sync_from_jobs(jobs_dir) == 0
    assert parsed == []
    assert [r.route_id for r in registry.list_routes()] == ["oldjob1-nature-1"]


# ---------------------------------------------------------------------------
# Worker registers routes end-to-end
# ---------------------------------------------------------------------------


class _FakeLoader:
    def load(
        self, center: Coordinate, radius_m: int, **_kwargs: Any
    ) -> tuple[nx.MultiDiGraph, Any]:
        import geopandas as gpd

        graph = nx.MultiDiGraph(crs="epsg:4326")
        graph.add_node(1, x=center.lon, y=center.lat)
        return graph, gpd.GeoDataFrame({"geometry": []}, crs="EPSG:4326")


class _FakePlanner:
    def __init__(self, _graph: nx.MultiDiGraph) -> None:
        pass

    def build_loops(self, start: Coordinate, targets_km: list[float], profiles: list, **_kw: Any):
        route = Route(
            track=[start, Coordinate(lat=start.lat + 0.01, lon=start.lon + 0.01), start],
            waypoints=[Waypoint("Start/Finish", start)],
            length_m=10_100.0,
        )
        return [
            LoopResult(
                file_name="n.gpx",
                profile=profiles[0],
                target_km=targets_km[0],
                variant_index=1,
                route=route,
                length_km=10.1,
                green_share_pct=70.0,
                unpaved_share_pct=20.0,
                max_distance_from_start_km=3.0,
                overlap_pct=0.0,
                hotspots_used=0,
            )
        ]


def test_worker_registers_new_routes(tmp_path: Path) -> None:
    job_dir = tmp_path / "jobs" / "job1"
    req = JobCreateRequest(
        start=StartPoint(lat=49.59, lon=17.25, label="Olomouc"),
        min_km=10.0,
        max_km=10.0,
        steps=1,
        profiles=["nature"],
        variants=1,
    )
    execute_job(
        job_id="job1",
        request=req,
        job_dir=job_dir,
        data_dir=tmp_path,
        loader_factory=lambda _d: _FakeLoader(),
        planner_factory=lambda g: _FakePlanner(g),
    )
    registry = RouteRegistry(LearningStore(tmp_path / "learning.sqlite"))
    route = registry.get_route("job1-nature-1")
    assert route.status == "proposed"
    assert len(route.code) == 4


# ---------------------------------------------------------------------------
# /api/routes endpoints
# ---------------------------------------------------------------------------


class _NoRunner:
    def submit(self, *_args: Any) -> None:  # pragma: no cover
        raise AssertionError


def _client(tmp_path: Path) -> TestClient:
    settings = Settings(data_dir=tmp_path, geocode_min_interval_s=0.0)
    app = create_app(settings=settings, job_runner=_NoRunner())
    return TestClient(app)


def test_routes_api_lists_renames_and_chooses(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    route_id = "oldjob-nature-1"
    _old_job(jobs_dir, "oldjob", route_id)
    gpx_path = jobs_dir / "oldjob" / "gpx" / f"{route_id}.gpx"
    gpx_path.write_text("<gpx></gpx>", encoding="utf-8")

    client = _client(tmp_path)

    listed = client.get("/api/routes").json()
    assert len(listed) == 1
    assert listed[0]["route_id"] == route_id
    assert listed[0]["gpx_available"] is True
    assert listed[0]["status"] == "proposed"

    renamed = client.patch(f"/api/routes/{route_id}", json={"user_title": "Moje oblíbená"})
    assert renamed.status_code == 200
    assert renamed.json()["display_title"] == "Moje oblíbená"

    chosen = client.post(f"/api/routes/{route_id}/choose")
    assert chosen.status_code == 200
    body = chosen.json()
    assert body["route"]["status"] == "chosen"
    assert body["gpx_url"] == f"/api/routes/{route_id}.gpx"

    listed_again = client.get("/api/routes", params={"status": "chosen"}).json()
    assert [r["route_id"] for r in listed_again] == [route_id]


def test_choosing_a_route_whose_gpx_was_cleaned_up_says_so(tmp_path: Path) -> None:
    jobs_dir = tmp_path / "jobs"
    route_id = "oldjob-nature-1"
    _old_job(jobs_dir, "oldjob", route_id)
    # No GPX file written: simulates a job whose files were cleaned up after a week.

    client = _client(tmp_path)
    client.get("/api/routes")  # triggers sync_from_jobs

    resp = client.post(f"/api/routes/{route_id}/choose")
    assert resp.status_code == 410
    assert "Vygeneruj trasu znovu" in resp.json()["detail"]


def test_update_unknown_route_returns_404(tmp_path: Path) -> None:
    client = _client(tmp_path)
    resp = client.patch("/api/routes/does-not-exist", json={"user_title": "x"})
    assert resp.status_code == 404

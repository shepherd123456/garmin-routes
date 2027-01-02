from __future__ import annotations

from pathlib import Path
from types import SimpleNamespace

from fastapi.testclient import TestClient

from garmin_routes.api.app import create_app
from garmin_routes.api.settings import Settings
from garmin_routes.geocoding import GeocodingResult, NominatimGeocoder
from garmin_routes.models import Coordinate


class FakeSearchGeocoder:
    def __init__(self) -> None:
        self.calls: list[tuple[str, int]] = []

    def search(self, query: str, limit: int = 5) -> list[GeocodingResult]:
        self.calls.append((query, limit))
        return [
            GeocodingResult(
                coord=Coordinate(lat=49.5938, lon=17.2509),
                display_name="Olomouc, Czechia",
                country_code="cz",
            ),
            GeocodingResult(
                coord=Coordinate(lat=50.0755, lon=14.4378),
                display_name="Prague, Czechia",
                country_code="cz",
            ),
        ][:limit]


def test_nominatim_geocoder_search_uses_limit_and_parses_coords() -> None:
    fake_locations = [
        SimpleNamespace(
            latitude=49.5938,
            longitude=17.2509,
            address="Olomouc, Czechia",
            raw={"address": {"country_code": "CZ"}},
        ),
        SimpleNamespace(
            latitude=49.6,
            longitude=17.3,
            address="Near Olomouc",
            raw={"address": {"country_code": "cz"}},
        ),
    ]
    fake_geolocator = SimpleNamespace(geocode=lambda *args, **kwargs: fake_locations)
    geocoder = NominatimGeocoder(rate_limit_s=0.0, geolocator=fake_geolocator)

    coord_results = geocoder.search("49.5938, 17.2509", limit=5)
    assert len(coord_results) == 1
    assert coord_results[0].coord == Coordinate(lat=49.5938, lon=17.2509)

    place_results = geocoder.search("Olomouc", limit=1)
    assert len(place_results) == 1
    assert place_results[0].display_name == "Olomouc, Czechia"
    assert place_results[0].country_code == "cz"


def test_geocode_endpoint_caches_results(tmp_path: Path) -> None:
    fake_geocoder = FakeSearchGeocoder()
    settings = Settings(data_dir=tmp_path, geocode_min_interval_s=0.0)
    app = create_app(settings=settings, geocoder=fake_geocoder)
    client = TestClient(app)

    resp1 = client.post("/api/geocode", json={"query": "Olomouc", "country": "CZ"})
    resp2 = client.post("/api/geocode", json={"query": "olomouc", "country": "cz"})

    assert resp1.status_code == 200
    assert resp2.status_code == 200
    assert len(resp1.json()) == 2
    assert resp1.json()[0]["label"] == "Olomouc, Czechia"
    assert len(fake_geocoder.calls) == 1


def test_data_status_endpoint_reports_tile_caches(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    app = create_app(settings=settings)
    client = TestClient(app)

    empty_resp = client.get("/api/data/status")
    assert empty_resp.status_code == 200
    assert empty_resp.json() == {"countries": []}

    cz_dir = settings.tiles_dir / "czech-republic"
    cz_dir.mkdir(parents=True, exist_ok=True)
    (cz_dir / "tiles.parquet").write_bytes(b"123456")

    status_resp = client.get("/api/data/status")
    assert status_resp.status_code == 200
    countries = status_resp.json()["countries"]
    assert len(countries) == 1
    assert countries[0]["country"] == "czech-republic"
    assert countries[0]["exists"] is True
    assert countries[0]["size_bytes"] == 6
    assert countries[0]["state"] == "ready"


class PlaceOnlyGeocoder:
    """Knows the town, not the street as the runner spelled it."""

    def __init__(self) -> None:
        self.calls: list[str] = []

    def search(self, query: str, limit: int = 5) -> list[GeocodingResult]:
        self.calls.append(query)
        if query != "Dolni Lhota":
            return []
        return [
            GeocodingResult(
                coord=Coordinate(lat=10.0, lon=20.0), display_name="Dolni Lhota", country_code="sk"
            )
        ]


def test_looser_queries_drop_the_house_number_and_then_keep_the_place() -> None:
    from garmin_routes.api.routers.geocode import looser_queries

    assert looser_queries("Zahradni 18, Dolni Lhota") == [
        "Zahradni 18, Dolni Lhota",
        "Zahradni, Dolni Lhota",
        "Dolni Lhota",
    ]
    assert looser_queries("Zahradni 18/2a") == ["Zahradni 18/2a", "Zahradni"]
    assert looser_queries("Dolni Lhota") == ["Dolni Lhota"]
    assert looser_queries("10.5, 20.25") == ["10.5, 20.25"]


def test_an_address_the_map_spells_differently_still_finds_the_place() -> None:
    from garmin_routes.api.routers.geocode import GeocodeService

    fake = PlaceOnlyGeocoder()
    service = GeocodeService(geocoder=fake, min_interval_s=0.0)
    found = service.search("Zahradni 18, Dolni Lhota")
    assert [(c.label, c.approximate) for c in found] == [("Dolni Lhota", True)]
    assert [c.approximate for c in service.search("Dolni Lhota")] == [False]
    fake.calls.pop()
    assert fake.calls == ["Zahradni 18, Dolni Lhota", "Zahradni, Dolni Lhota", "Dolni Lhota"]
    service.search("Zahradni 18, Dolni Lhota")
    assert len(fake.calls) == 3, "the answer is cached under the query as typed"

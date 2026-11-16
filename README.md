# garmin-routes

GPX route generator for Garmin devices (such as Garmin fenix 6 Pro) built on OpenStreetMap Overpass data, OSMnx, and NetworkX.

## Features

- Downloads walkable street and path networks via OSMnx (`network_type="walk"`) with tenacity retries and Overpass endpoint fallback, plus local GraphML caching.
- Supports `quiet` (prefers pedestrian ways, footways, paths, and parks) and `shortest` routing modes.
- Geocodes place names via `geopy` Nominatim (`RateLimiter`) or parses `lat, lon` coordinates directly.
- Builds closed-loop routes with optional target distance budgeting (`--target-km`) or greedy waypoint ordering.
- Simplifies oversized tracks with Shapely's Ramer-Douglas-Peucker algorithm and exports GPX 1.1 files via `gpxpy`.

## Requirements

- Python 3.12+
- [uv](https://docs.astral.sh/uv/)

## Installation

```bash
uv sync
```

## Usage

Generate a route from a built-in Olomouc preset:

```bash
uv run garmin-routes --preset centrum --target-km 8 -o olomouc.gpx
```

Generate a route with custom start and waypoints (addresses or coordinates):

```bash
uv run garmin-routes --start "Horní náměstí, Olomouc" -w "49.5925,17.2661" -w "Bezručovy sady, Olomouc" -o trasa.gpx
```

Run via Python module entry point:

```bash
uv run python -m garmin_routes --help
```

### CLI Options

- `--start`: Starting location name or `"lat, lon"` (default: `Horní náměstí, Olomouc`).
- `-w`, `--waypoint`: Waypoint name or `"lat, lon"` (repeatable).
- `--preset`: Built-in waypoint preset (`centrum` or `parky`).
- `--target-km`: Target loop length in kilometers (selects a subset of waypoints that fits the budget).
- `--mode`: Routing preference (`quiet` or `shortest`, default: `quiet`).
- `--keep-order`: Keep the provided waypoint order instead of greedy reordering (cannot be combined with `--target-km`).
- `--radius`: Overpass search radius in meters around the start point (default: `5000`).
- `--cache`: Path to cache the downloaded GraphML map (default: `olomouc_osm.graphml`).
- `--name`: Track name stored in the GPX metadata.
- `-o`, `--out`: Output GPX file path (default: `trasa.gpx`).
- `-v`, `--verbose`: Enable debug logging.

### Configuration

Override the Overpass API endpoints (comma-separated) via the `GARMIN_ROUTES_OVERPASS_ENDPOINTS` environment variable. By default, endpoints are tried in this order:

1. `https://overpass.private.coffee/api/interpreter`
2. `https://overpass-api.de/api/interpreter`
3. `https://maps.mail.ru/osm/tools/overpass/api/interpreter`

## Project Structure

```text
src/garmin_routes/
├── __init__.py      # Public package exports
├── __main__.py      # `python -m garmin_routes` entry point
├── cli.py           # Click CLI argument parsing and execution flow
├── config.py        # RouteMode enum, presets, highway weights, endpoints
├── exceptions.py    # Domain exceptions (RoutePlannerError, OverpassError, RoutingError)
├── geocoding.py     # NominatimGeocoder (geopy + RateLimiter) and coordinate parsing
├── geometry.py      # Great-circle distance (osmnx), path length, Shapely RDP simplification
├── gpx.py           # GpxExporter for GPX 1.1 serialization via gpxpy
├── models.py        # Coordinate, Waypoint, and Route dataclasses
├── osm.py           # OverpassClient (osmnx + tenacity) and OsmGraphLoader (GraphML cache)
└── routing.py       # RoutePlanner implementation (osmnx + NetworkX)
```

## Development & Tests

Run the offline test suite:

```bash
uv run pytest
```

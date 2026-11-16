# new-app

GPX route generator for Garmin devices (such as Garmin fenix 6 Pro) built on OpenStreetMap Overpass data and NetworkX.

## Features

- Downloads walkable street and path networks directly from the Overpass API with local JSON caching.
- Supports `quiet` (prefers pedestrian ways, footways, paths, and parks) and `shortest` routing modes.
- Geocodes place names via Nominatim or parses `lat, lon` coordinates directly.
- Builds closed-loop routes with optional target distance budgeting (`--target-km`) or greedy waypoint ordering.
- Simplifies oversized tracks using the Ramer-Douglas-Peucker algorithm and exports standard GPX 1.1 files.

## Requirements

- Python 3.15+
- [uv](https://docs.astral.sh/uv/)

## Installation

```bash
uv sync
```

## Usage

Generate a route from a built-in Olomouc preset:

```bash
uv run new-app --preset centrum --target-km 8 -o olomouc.gpx
```

Generate a route with custom start and waypoints (addresses or coordinates):

```bash
uv run new-app --start "Horní náměstí, Olomouc" -w "49.5925,17.2661" -w "Bezručovy sady, Olomouc" -o trasa.gpx
```

Run via Python module entry point:

```bash
uv run python -m new_app --help
```

### CLI Options

- `--start`: Starting location name or `"lat, lon"` (default: `Horní náměstí, Olomouc`).
- `-w`, `--waypoint`: Waypoint name or `"lat, lon"` (repeatable).
- `--preset`: Built-in waypoint preset (`centrum` or `parky`).
- `--target-km`: Target loop length in kilometers (selects a subset of waypoints that fits the budget).
- `--mode`: Routing preference (`quiet` or `shortest`, default: `quiet`).
- `--keep-order`: Keep the provided waypoint order instead of greedy reordering (cannot be combined with `--target-km`).
- `--radius`: Overpass search radius in meters around the start point (default: `5000`).
- `--cache`: Path to cache the downloaded Overpass JSON map (default: `olomouc_osm.json`).
- `--name`: Track name stored in the GPX metadata.
- `-o`, `--out`: Output GPX file path (default: `trasa.gpx`).
- `-v`, `--verbose`: Enable debug logging.

## Project Structure

```text
src/new_app/
├── __init__.py      # Public package exports
├── __main__.py      # `python -m new_app` entry point
├── cli.py           # CLI argument parsing and execution flow
├── config.py        # RouteMode enum, presets, highway weights, endpoints
├── exceptions.py    # Domain exceptions (RoutePlannerError, OverpassError, RoutingError)
├── geocoding.py     # NominatimGeocoder and coordinate parsing
├── geometry.py      # Haversine distance, path length, RDP simplification
├── gpx.py           # GpxExporter for GPX 1.1 serialization
├── models.py        # Coordinate, Waypoint, and Route dataclasses
├── osm.py           # OverpassClient and OsmGraphLoader
└── routing.py       # RoutePlanner implementation
```

## Development & Tests

Run the offline test suite:

```bash
uv run pytest
```

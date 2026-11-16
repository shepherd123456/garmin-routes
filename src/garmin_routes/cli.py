"""Command-line interface for generating GPX routes."""
from __future__ import annotations

import argparse
import logging
import sys
from collections.abc import Sequence

from new_app.config import DEFAULT_START, PRESETS, RouteMode
from new_app.exceptions import RoutePlannerError
from new_app.geocoding import NominatimGeocoder
from new_app.gpx import GpxExporter
from new_app.models import Waypoint
from new_app.osm import OsmGraphLoader
from new_app.routing import RoutePlanner


def build_parser() -> argparse.ArgumentParser:
    """Create the CLI argument parser."""
    parser = argparse.ArgumentParser(description="GPX route generator using OpenStreetMap data.")
    parser.add_argument("--start", default=DEFAULT_START)
    parser.add_argument("-w", "--waypoint", action="append", default=[])
    parser.add_argument("--preset", choices=sorted(PRESETS))
    parser.add_argument("--target-km", type=float)
    parser.add_argument("--mode", choices=[m.value for m in RouteMode], default=RouteMode.QUIET.value)
    parser.add_argument("--keep-order", action="store_true")
    parser.add_argument("--radius", type=int, default=5000)
    parser.add_argument("--cache", default="olomouc_osm.json")
    parser.add_argument("--name")
    parser.add_argument("-o", "--out", default="trasa.gpx")
    parser.add_argument("-v", "--verbose", action="store_true")
    return parser


def main(argv: Sequence[str] | None = None) -> int:
    """Run the CLI application and return a process exit code."""
    parser = build_parser()
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.DEBUG if args.verbose else logging.INFO,
        format="%(message)s",
    )

    queries = (PRESETS[args.preset] if args.preset else []) + args.waypoint
    if not queries:
        parser.error("zadej --preset nebo aspon jedno -w MISTO")
    if args.keep_order and args.target_km is not None:
        parser.error("--keep-order nelze s --target-km")

    geocoder = NominatimGeocoder()
    print("Hledam souradnice mist...")
    start = geocoder.geocode(args.start)
    if not start:
        print("Start nenalezen.", file=sys.stderr)
        return 1

    waypoints: list[Waypoint] = []
    for query in queries:
        coord = geocoder.geocode(query)
        if coord:
            waypoints.append(Waypoint(name=query.split(",")[0].strip(), coord=coord))
            print(f"  OK  {query} -> {coord.lat:.5f}, {coord.lon:.5f}")

    if not waypoints:
        print("Zadne misto nenalezeno.", file=sys.stderr)
        return 1

    try:
        graph = OsmGraphLoader().load(start, args.radius, args.cache)
        print(f"Graf: {graph.number_of_nodes()} uzlu, {graph.number_of_edges()} hran")
        planner = RoutePlanner(graph)
        route = planner.build_route(
            start=start,
            waypoints=waypoints,
            mode=RouteMode(args.mode),
            target_km=args.target_km,
            reorder=not args.keep_order,
        )
    except RoutePlannerError as exc:
        print(f"Chyba: {exc}", file=sys.stderr)
        return 1

    if route.length_m < 100:
        print("Nic se neveslo do --target-km. Zvys ho.", file=sys.stderr)
        return 1

    route_name = args.name or f"Olomouc {route.length_km:.1f} km"
    GpxExporter().write(args.out, route_name, route)
    print(
        f"\nHotovo: {args.out} | {route.length_km:.2f} km | "
        f"bodu {len(route.track)} | mist {len(route.waypoints) - 1}"
    )
    return 0

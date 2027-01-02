"""Command-line interface for generating GPX routes."""
from __future__ import annotations

import logging
import sys
from pathlib import Path

import click

from garmin_routes.borders import BorderSource, apply_borders, require_known
from garmin_routes.borders import enabled as borders_enabled
from garmin_routes.config import DEFAULT_START, PRESETS, RouteMode
from garmin_routes.exceptions import RoutePlannerError
from garmin_routes.geocoding import NominatimGeocoder
from garmin_routes.gpx import GpxExporter
from garmin_routes.models import Waypoint
from garmin_routes.osm import OsmGraphLoader, get_cache_dir, make_cache_key
from garmin_routes.routing import RoutePlanner


@click.command(help="GPX route generator using OpenStreetMap data.")
@click.option("--start", default=DEFAULT_START, show_default=True)
@click.option("-w", "--waypoint", "waypoints_raw", multiple=True)
@click.option("--preset", type=click.Choice(sorted(PRESETS)), default=None)
@click.option("--target-km", type=float, default=None)
@click.option(
    "--mode",
    type=click.Choice([m.value for m in RouteMode]),
    default=RouteMode.QUIET.value,
    show_default=True,
)
@click.option("--keep-order", is_flag=True)
@click.option("--radius", type=int, default=5000, show_default=True)
@click.option(
    "--cache",
    default=None,
    help="GraphML cache; default: one file per start and radius in the app cache folder.",
)
@click.option("--name", default=None)
@click.option("-o", "--out", default="trasa.gpx", show_default=True)
@click.option("-v", "--verbose", is_flag=True)
def main(
    start: str,
    waypoints_raw: tuple[str, ...],
    preset: str | None,
    target_km: float | None,
    mode: str,
    keep_order: bool,
    radius: int,
    cache: str | None,
    name: str | None,
    out: str,
    verbose: bool,
) -> None:
    """Run the CLI application."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(message)s",
    )

    queries = (PRESETS[preset] if preset else []) + list(waypoints_raw)
    if not queries:
        raise click.UsageError("zadej --preset nebo aspon jedno -w MISTO")
    if keep_order and target_km is not None:
        raise click.UsageError("--keep-order nelze s --target-km")

    geocoder = NominatimGeocoder()
    click.echo("Hledam souradnice mist...")
    start_coord = geocoder.geocode(start)
    if not start_coord:
        click.echo("Start nenalezen.", err=True)
        sys.exit(1)

    waypoints: list[Waypoint] = []
    for query in queries:
        coord = geocoder.geocode(query)
        if coord:
            waypoints.append(Waypoint(name=query.split(",")[0].strip(), coord=coord))
            click.echo(f"  OK  {query} -> {coord.lat:.5f}, {coord.lon:.5f}")

    if not waypoints:
        click.echo("Zadne misto nenalezeno.", err=True)
        sys.exit(1)

    try:
        cache_path = (
            Path(cache)
            if cache
            else get_cache_dir() / f"{make_cache_key(start_coord, radius)}.graphml"
        )
        graph = OsmGraphLoader().load(start_coord, radius, cache_path)
        if borders_enabled():
            borders = BorderSource(get_cache_dir()).load(start_coord, radius)
            require_known(borders, None, start_coord)
            graph = apply_borders(graph, borders)
        click.echo(f"Graf: {graph.number_of_nodes()} uzlu, {graph.number_of_edges()} hran")
        planner = RoutePlanner(graph)
        route = planner.build_route(
            start=start_coord,
            waypoints=waypoints,
            mode=RouteMode(mode),
            target_km=target_km,
            reorder=not keep_order,
        )
    except RoutePlannerError as exc:
        click.echo(f"Chyba: {exc}", err=True)
        sys.exit(1)

    if route.length_m < 100:
        click.echo("Nic se neveslo do --target-km. Zvys ho.", err=True)
        sys.exit(1)

    route_name = name or f"{start.split(',')[0].strip()} {route.length_km:.1f} km"
    GpxExporter().write(out, route_name, route)
    click.echo(
        f"\nHotovo: {out} | {route.length_km:.2f} km | "
        f"bodu {len(route.track)} | mist {len(route.waypoints) - 1}"
    )


def run() -> None:
    """Console entry point: UTF-8 output first, then the click command."""
    from app_kit.console import utf8_console

    utf8_console()
    main()

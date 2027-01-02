"""Command-line interface for generating closed running loops."""
from __future__ import annotations

import csv
import logging
import sys
from pathlib import Path
from typing import Any

import click
from rich.console import Console
from rich.table import Table

from garmin_routes.borders import (
    BORDERS_UNKNOWN,
    OTHER_SIDE_MISSING,
    BorderSource,
    apply_borders,
    load_map,
    query_radius_m,
    require_known,
)
from garmin_routes.borders import enabled as borders_enabled
from garmin_routes.config import MAX_MIN_PATH_WIDTH_M, LoopProfile
from garmin_routes.exceptions import RoutePlannerError
from garmin_routes.extract import LoopMapLoader
from garmin_routes.geocoding import NominatimGeocoder
from garmin_routes.gpx import GpxExporter
from garmin_routes.hints import route_with_hints
from garmin_routes.loops import LoopPlanner, LoopResult, learning_used_hint, width_limit_hint
from garmin_routes.map_export import write_loops_map
from garmin_routes.osm import get_cache_dir

_PROFILE_CHOICES = [p.value for p in LoopProfile]


def _learned_model() -> Any:
    """What earlier runs taught the planner, or None when there is nothing (or no database)."""
    from garmin_routes.api.settings import Settings
    from garmin_routes.learning.model import build_learned_model
    from garmin_routes.learning.store import LearningStore

    try:
        db_path = Settings().learning_db_path
        if not db_path.is_file():
            return None
        model = build_learned_model(LearningStore(db_path))
    except Exception:  # noqa: BLE001 - planning must never fail because of learned data
        return None
    return None if model.is_empty else model


def _parse_profiles(raw: str) -> list[LoopProfile]:
    profiles: list[LoopProfile] = []
    for item in raw.split(","):
        cleaned = item.strip().lower()
        if not cleaned:
            continue
        if cleaned not in _PROFILE_CHOICES:
            raise click.UsageError(
                f"Unknown profile '{cleaned}'. Choose from: {', '.join(_PROFILE_CHOICES)}"
            )
        profile = LoopProfile(cleaned)
        if profile not in profiles:
            profiles.append(profile)
    if not profiles:
        raise click.UsageError("At least one profile must be specified.")
    return profiles


def _compute_target_lengths(min_km: float, max_km: float, steps: int) -> list[float]:
    if steps < 1:
        raise click.UsageError("--steps must be >= 1.")
    if min_km <= 0 or max_km < min_km:
        raise click.UsageError("--min-km must be > 0 and --max-km >= --min-km.")
    if steps == 1:
        return [round(min_km, 2)]
    delta = (max_km - min_km) / (steps - 1)
    return [round(min_km + i * delta, 2) for i in range(steps)]


def _write_summary_csv(out_dir: Path, results: list[LoopResult]) -> Path:
    csv_path = out_dir / "summary.csv"
    with csv_path.open("w", newline="", encoding="utf-8") as fh:
        writer = csv.writer(fh)
        writer.writerow(
            [
                "file",
                "profile",
                "length_km",
                "green_share_pct",
                "unpaved_share_pct",
                "max_distance_from_start_km",
                "overlap_pct",
                "narrowest_m",
                "width_estimated_pct",
                "turns_per_km",
                "sharp_turns_per_km",
            ]
        )
        for r in results:
            writer.writerow(
                [
                    r.file_name,
                    r.profile.value,
                    f"{r.length_km:.2f}",
                    f"{r.green_share_pct:.1f}",
                    f"{r.unpaved_share_pct:.1f}",
                    f"{r.max_distance_from_start_km:.2f}",
                    f"{r.overlap_pct:.1f}",
                    "" if r.narrowest_m is None else f"{r.narrowest_m:.1f}",
                    "" if r.width_estimated_pct is None else f"{r.width_estimated_pct:.0f}",
                    "" if r.turns_per_km is None else f"{r.turns_per_km:.1f}",
                    "" if r.sharp_turns_per_km is None else f"{r.sharp_turns_per_km:.1f}",
                ]
            )
    return csv_path


def _print_summary_table(console: Console, results: list[LoopResult]) -> None:
    table = Table(title="Generated Running Loops")
    table.add_column("File", style="cyan", no_wrap=True)
    table.add_column("Profile", style="magenta")
    table.add_column("Length (km)", justify="right")
    table.add_column("Green (%)", justify="right", style="green")
    table.add_column("Unpaved (%)", justify="right")
    table.add_column("Max Dist (km)", justify="right", style="yellow")
    table.add_column("Overlap (%)", justify="right")
    table.add_column("Narrowest (m)", justify="right")
    table.add_column("Turns/km", justify="right")

    for r in results:
        table.add_row(
            r.file_name,
            r.profile.value,
            f"{r.length_km:.2f}",
            f"{r.green_share_pct:.1f}",
            f"{r.unpaved_share_pct:.1f}",
            f"{r.max_distance_from_start_km:.2f}",
            f"{r.overlap_pct:.1f}",
            "-" if r.narrowest_m is None else f"{r.narrowest_m:.1f}",
            "-" if r.turns_per_km is None else f"{r.turns_per_km:.1f}",
        )
    console.print(table)


@click.command(help="Generate closed running loops from a start address or coordinates.")
@click.option("--start", required=True, help="Start address or 'lat, lon'.")
@click.option("--min-km", type=float, default=10.0, show_default=True)
@click.option("--max-km", type=float, default=15.0, show_default=True)
@click.option("--steps", type=int, default=3, show_default=True)
@click.option("--profiles", default="nature,mixed,far", show_default=True)
@click.option("--variants", type=int, default=2, show_default=True)
@click.option("--tolerance", type=float, default=0.07, show_default=True)
@click.option(
    "--min-reach-ratio",
    type=float,
    default=0.12,
    show_default=True,
    help=(
        "Reject nature/mixed candidates whose max distance from start is below this "
        "fraction of loop length."
    ),
)
@click.option(
    "--min-width",
    "min_width",
    type=click.FloatRange(0.0, MAX_MIN_PATH_WIDTH_M),
    default=0.0,
    show_default=True,
    help="Minimum path width in metres (0 = off, max 6); narrower edges are never used.",
)
@click.option(
    "--straightness",
    type=click.IntRange(0, 3),
    default=1,
    show_default=True,
    help="Avoid turns: 0 = off (node-based routing), 1 to 3 = increasingly straight routes.",
)
@click.option(
    "--no-learning",
    "no_learning",
    is_flag=True,
    help="Ignore what earlier runs taught the planner (stops, blockages, liked stretches).",
)
@click.option(
    "--hints/--no-hints",
    "hints",
    default=True,
    show_default=True,
    help="Add GPX waypoints for confusing turns and learned waits (Semafor ~25 s).",
)
@click.option(
    "--avoid-soft-surfaces",
    is_flag=True,
    help="Never route over soft surfaces (grass, ground, dirt, earth, mud, sand).",
)
@click.option("--out-dir", default="routes", show_default=True)
@click.option(
    "--radius", type=int, default=None, help="Map radius in meters (default: 0.6 * max-km * 1000)."
)
@click.option(
    "--country", default=None, help="Optional ISO 3166-1 alpha-2 country code filter for geocoding."
)
@click.option(
    "--source",
    type=click.Choice(["auto", "overpass", "extract"], case_sensitive=False),
    default="auto",
    show_default=True,
)
@click.option("--osm-file", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.option(
    "--region", default=None, help="Geofabrik region code or path (e.g. 'cz' or 'europe/france')."
)
@click.option(
    "--refresh-data", is_flag=True, help="Re-download Geofabrik extract and rebuild map/tile cache."
)
@click.option("-v", "--verbose", is_flag=True)
def main(
    start: str,
    min_km: float,
    max_km: float,
    steps: int,
    profiles: str,
    variants: int,
    tolerance: float,
    min_reach_ratio: float,
    min_width: float,
    straightness: int,
    no_learning: bool,
    hints: bool,
    avoid_soft_surfaces: bool,
    out_dir: str,
    radius: int | None,
    country: str | None,
    source: str,
    osm_file: Path | None,
    region: str | None,
    refresh_data: bool,
    verbose: bool,
) -> None:
    """Run the garmin-loops CLI application."""
    logging.basicConfig(
        level=logging.DEBUG if verbose else logging.INFO,
        format="%(message)s",
    )
    console = Console()

    if min_reach_ratio < 0.0:
        raise click.UsageError("--min-reach-ratio must be >= 0.")

    parsed_profiles = _parse_profiles(profiles)
    targets_km = _compute_target_lengths(min_km, max_km, steps)
    effective_radius = radius if radius is not None else int(round(0.6 * max_km * 1000))

    geocoder = NominatimGeocoder(country_codes=country)
    resolved = geocoder.geocode_with_details(start)
    if resolved is None:
        click.echo(f"Could not geocode start '{start}'.", err=True)
        sys.exit(1)

    cc_label = resolved.country_code or "unknown"
    click.echo(
        f"Resolved start: {resolved.display_name} "
        f"({resolved.coord.lat:.5f}, {resolved.coord.lon:.5f}) [country={cc_label}]"
    )

    try:
        home = resolved.country_code or country
        borders = None
        if borders_enabled():
            borders = BorderSource(get_cache_dir()).load(
                resolved.coord, query_radius_m(effective_radius, max_km, tolerance)
            )
            require_known(borders, home, resolved.coord)
            if borders is None:
                click.echo(BORDERS_UNKNOWN, err=True)
        loader = LoopMapLoader()
        if source.lower() == "auto" and osm_file is None and region is None and not refresh_data:
            reach_m = 0.5 * max_km * 1000.0 * (1.0 + tolerance)
            graph, both_sides = load_map(
                loader, borders, resolved.coord, effective_radius, reach_m, home
            )
            if not both_sides:
                click.echo(OTHER_SIDE_MISSING, err=True)
        else:
            graph, _ = loader.load(
                center=resolved.coord,
                radius_m=effective_radius,
                source=source.lower(),
                osm_file=osm_file,
                country_code=home,
                region=region,
                refresh_data=refresh_data,
                neighbours=True,
            )
        if borders:
            graph = apply_borders(graph, borders, home)
        click.echo(f"Graph ready: {graph.number_of_nodes()} nodes, {graph.number_of_edges()} edges")

        learned = _learned_model() if (hints or not no_learning) else None
        planner = LoopPlanner(graph)
        results = planner.build_loops(
            start=resolved.coord,
            targets_km=targets_km,
            profiles=parsed_profiles,
            variants=variants,
            tolerance=tolerance,
            min_reach_ratio=min_reach_ratio,
            min_path_width_m=min_width,
            avoid_soft_surfaces=avoid_soft_surfaces,
            straightness=straightness,
            learned=None if no_learning else learned,
        )
    except RoutePlannerError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    if not results:
        if min_width > 0.0 or avoid_soft_surfaces:
            click.echo(width_limit_hint(min_width, avoid_soft_surfaces), err=True)
        else:
            click.echo("No loops could be generated within the requested tolerance.", err=True)
        sys.exit(1)

    for note in planner.notes:
        click.echo(note, err=True)
    learned_used = sum(r.learned_items_used for r in results)
    if learned_used:
        click.echo(learning_used_hint(learned_used))

    output_dir = Path(out_dir)
    output_dir.mkdir(parents=True, exist_ok=True)
    exporter = GpxExporter()

    for res in results:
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
        exporter.write(
            output_dir / res.file_name,
            name=f"{res.profile.value} {res.length_km:.1f} km #{res.variant_index}",
            route=route_with_hints(res.route, res.node_ids, graph, learned) if hints else res.route,
            description=desc,
        )

    csv_path = _write_summary_csv(output_dir, results)
    map_path = write_loops_map(output_dir / "index.html", resolved.coord, results)
    _print_summary_table(console, results)
    click.echo(f"Saved {len(results)} GPX file(s), {csv_path}, and {map_path}")
    view_cmd = (
        "garmin-loops-show"
        if out_dir == "routes"
        else f"garmin-loops-show --dir {out_dir}"
    )
    click.echo(f"Map: {map_path}")
    click.echo(f"View in browser: uv run {view_cmd}")


def run() -> None:
    """Console entry point: UTF-8 output first, then the click command."""
    from app_kit.console import utf8_console

    utf8_console()
    main()

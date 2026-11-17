"""Command-line interface for generating closed running loops."""
from __future__ import annotations

import csv
import logging
import sys
from pathlib import Path

import click
from rich.console import Console
from rich.table import Table

from garmin_routes.config import LoopProfile
from garmin_routes.exceptions import RoutePlannerError
from garmin_routes.extract import LoopMapLoader
from garmin_routes.geocoding import NominatimGeocoder
from garmin_routes.gpx import GpxExporter
from garmin_routes.loops import LoopPlanner, LoopResult
from garmin_routes.map_export import write_loops_map

_PROFILE_CHOICES = [p.value for p in LoopProfile]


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

    for r in results:
        table.add_row(
            r.file_name,
            r.profile.value,
            f"{r.length_km:.2f}",
            f"{r.green_share_pct:.1f}",
            f"{r.unpaved_share_pct:.1f}",
            f"{r.max_distance_from_start_km:.2f}",
            f"{r.overlap_pct:.1f}",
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
    help="Reject nature/mixed candidates whose max distance from start is below this fraction of loop length.",
)
@click.option("--out-dir", default="routes", show_default=True)
@click.option("--radius", type=int, default=None, help="Map radius in meters (default: 0.6 * max-km * 1000).")
@click.option("--country", default=None, help="Optional ISO 3166-1 alpha-2 country code filter for geocoding.")
@click.option(
    "--source",
    type=click.Choice(["auto", "overpass", "extract"], case_sensitive=False),
    default="auto",
    show_default=True,
)
@click.option("--osm-file", type=click.Path(dir_okay=False, path_type=Path), default=None)
@click.option("--region", default=None, help="Geofabrik region code or path (e.g. 'cz' or 'europe/france').")
@click.option("--refresh-data", is_flag=True, help="Re-download Geofabrik extract and rebuild map/tile cache.")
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
        graph, _ = LoopMapLoader().load(
            center=resolved.coord,
            radius_m=effective_radius,
            source=source.lower(),
            osm_file=osm_file,
            country_code=resolved.country_code or country,
            region=region,
            refresh_data=refresh_data,
        )
        click.echo(f"Graph ready: {graph.number_of_nodes()} nodes, {graph.number_of_edges()} edges")

        planner = LoopPlanner(graph)
        results = planner.build_loops(
            start=resolved.coord,
            targets_km=targets_km,
            profiles=parsed_profiles,
            variants=variants,
            tolerance=tolerance,
            min_reach_ratio=min_reach_ratio,
        )
    except RoutePlannerError as exc:
        click.echo(f"Error: {exc}", err=True)
        sys.exit(1)

    if not results:
        click.echo("No loops could be generated within the requested tolerance.", err=True)
        sys.exit(1)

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
        exporter.write(
            output_dir / res.file_name,
            name=f"{res.profile.value} {res.length_km:.1f} km #{res.variant_index}",
            route=res.route,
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

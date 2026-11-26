"""`garmin-tools learn`: analyse one recorded run from the command line."""

from __future__ import annotations

from pathlib import Path
from typing import Any

from rich.console import Console
from rich.table import Table

from garmin_routes.extract import get_data_dir
from garmin_routes.learning.analysis import AnalysisResult, run_analysis
from garmin_routes.learning.models import AnalysisError, Event
from garmin_routes.learning.store import LearningStore

_KIND_LABELS = {
    "stop": "zastávka",
    "skipped_segment": "přeskočený úsek",
    "detour": "zacházka",
    "reversed": "opačný směr",
    "slow_segment": "pomalý úsek",
}
_CONTEXT_LABELS = {
    "traffic_signals": "semafor",
    "crossing": "přechod",
    "level_crossing": "železniční přejezd",
    "stop": "značka stop",
    "other": "jiné",
}


def format_magnitude(event: Event) -> str:
    if event.kind == "stop":
        return f"{event.magnitude:.0f} s"
    if event.kind == "slow_segment":
        return f"{event.magnitude:.0f} % tempa ({event.extra.get('length_m', 0):.0f} m)"
    return f"{event.magnitude:.0f} m"


def _clock(seconds: float) -> str:
    return f"{int(seconds // 60):d}:{int(seconds % 60):02d}"


def _metric_rows(m: dict[str, Any]) -> list[tuple[str, str]]:
    def fmt(value: float | None, unit: str, digits: int = 1) -> str:
        return "-" if value is None else f"{value:.{digits}f} {unit}"

    pace = m.get("avg_pace_moving_s_per_km")
    return [
        ("Vzdálenost", fmt(m.get("distance_km"), "km", 2)),
        ("Celkový čas", _clock(m["duration_s"])),
        ("Čas v pohybu", _clock(m["moving_time_s"])),
        ("Průměrné tempo v pohybu", "-" if pace is None else f"{_clock(pace)} /km"),
        ("Zastávek", f"{m['stops_count']} ({m['stopped_time_s']:.0f} s)"),
        ("Ztracený čas", f"{m['time_lost_s']:.0f} s"),
        ("Dodržení plánu", fmt(m.get("plan_followed_pct"), "%", 0)),
        ("Kilometry mimo plán", fmt(m.get("extra_km"), "km", 2)),
        (
            "Odchylky od plánu",
            "-" if m.get("deviation_events") is None else str(m["deviation_events"]),
        ),
        ("Největší vzdálenost od plánu", fmt(m.get("max_deviation_m"), "m", 0)),
    ]


def print_analysis(console: Console, result: AnalysisResult) -> None:
    metrics = Table(title="Metriky běhu", show_header=False)
    for label, value in _metric_rows(result.metrics):
        metrics.add_row(label, value)
    console.print(metrics)
    if not result.events:
        console.print("Žádné zvláštní události.")
        return
    events = Table(title="Události")
    for column in ("Čas", "Typ", "Velikost", "Kontext", "Místo"):
        events.add_column(column)
    for event in result.events:
        events.add_row(
            _clock(event.t_s),
            _KIND_LABELS.get(event.kind, event.kind),
            format_magnitude(event),
            _CONTEXT_LABELS.get(event.context or "", event.context or "-"),
            f"{event.lat:.5f}, {event.lon:.5f}",
        )
    console.print(events)


def run_learn(
    console: Console,
    activity: Path,
    route_id: str | None,
    data_dir: Path | None,
    save: bool,
) -> int:
    """Analyse `activity` and print the outcome; returns the process exit code."""
    resolved = data_dir or get_data_dir()
    seen: set[str] = set()

    def progress(_phase: str, _frac: float, message: str) -> None:
        if message not in seen:
            seen.add(message)
            console.print(f"[dim]{message}[/dim]")

    try:
        result = run_analysis(
            data=activity.read_bytes(),
            filename=activity.name,
            route_id=route_id,
            data_dir=resolved,
            jobs_dir=resolved / "jobs",
            progress_cb=progress,
        )
    except AnalysisError as exc:
        console.print(f"[bold red]{exc}[/bold red]")
        return 1
    print_analysis(console, result)
    if save:
        store = LearningStore(resolved / "learning.sqlite")
        run_id = store.create_run(activity.name, route_id)
        store.save_analysis(
            run_id,
            started_at=result.started_at,
            metrics=result.metrics,
            events=result.events,
            edge_stats=result.edge_stats,
            plan_geojson=result.plan_geojson,
            actual_geojson=result.actual_geojson,
            matched_geojson=result.matched_geojson,
        )
        console.print(f"Běh uložen pod id [bold]{run_id}[/bold].")
    return 0

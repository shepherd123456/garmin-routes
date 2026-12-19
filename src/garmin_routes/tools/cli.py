"""Click CLI entrypoint for garmin-tools."""

from __future__ import annotations

from pathlib import Path

import click
from rich.console import Console

from garmin_routes.tools import ProjectRootError, find_project_root
from garmin_routes.tools.clean import run_clean
from garmin_routes.tools.learn import run_learn


def _resolve_root(console: Console) -> Path:
    try:
        return find_project_root()
    except ProjectRootError as exc:
        console.print(f"[bold red]{exc}[/bold red]")
        raise SystemExit(1) from exc


@click.group(help="Nástroje pro údržbu projektu garmin-routes.")
def main() -> None:
    """Root command group for garmin-tools."""


@main.command(
    "clean",
    help="Smaže vygenerované trasy (--outputs) a stažená mapová data (--data). "
    "Cache a sestavení čistí `uv run devtool clean`.",
)
@click.option(
    "--outputs", is_flag=True, help="Smaže vygenerované trasy (routes*/, *.gpx, *.zip)."
)
@click.option(
    "--data",
    is_flag=True,
    help="Smaže i stažené mapy, dlaždice a cache po dvojím potvrzení (běhy zůstanou).",
)
@click.option("--dry-run", is_flag=True, help="Pouze vypíše položky ke smazání, nic nesmaže.")
@click.option("-y", "--yes", is_flag=True, help="Přeskočí potvrzovací dotazy.")
def clean_cmd(outputs: bool, data: bool, dry_run: bool, yes: bool) -> None:
    """Delete the generated outputs and the downloaded map data."""
    console = Console()
    root = _resolve_root(console)
    code = run_clean(
        root=root,
        include_outputs=outputs,
        include_data=data,
        dry_run=dry_run,
        yes=yes,
        console=console,
    )
    if code != 0:
        raise SystemExit(code)


@main.command("learn", help="Rozebere nahraný běh (GPX/FIT) a vypíše metriky a události.")
@click.argument("activity", type=click.Path(exists=True, dir_okay=False, path_type=Path))
@click.option(
    "--route", "route_id", default=None, help="Id plánované trasy, se kterou běh porovnat."
)
@click.option(
    "--data-dir",
    type=click.Path(file_okay=False, path_type=Path),
    default=None,
    help="Adresář aplikačních dat (výchozí je adresář aplikace).",
)
@click.option("--no-save", is_flag=True, help="Výsledek jen vypíše, neuloží ho do databáze.")
def learn_cmd(activity: Path, route_id: str | None, data_dir: Path | None, no_save: bool) -> None:
    """Analyse one recorded run and print its metrics and events."""
    raise SystemExit(run_learn(Console(), activity, route_id, data_dir, save=not no_save))


@main.command("ai", help="Ukáže, jestli AI brána odpovídá, a útratu AI této aplikace.")
@click.option("--days", default=7, show_default=True, type=click.IntRange(1, 90))
def ai_cmd(days: int) -> None:
    """Print the AI gate state and this program's row of its economy."""
    from datetime import UTC, datetime

    from garmin_routes.ai.gate import (
        GATE_DOWN_MESSAGE,
        Gate,
        NotLocalError,
        available_models,
        summarize_economy,
    )
    from garmin_routes.api.settings import Settings

    console = Console()
    settings = Settings()
    if not settings.ai_gate_url.strip():
        console.print("AI je vypnutá (GARMIN_ROUTES_AI_GATE_URL je prázdná).")
        return
    try:
        gate = Gate(settings.ai_gate_url, token=settings.ai_gate_token)
    except NotLocalError as exc:
        console.print(f"[bold red]{exc}[/bold red]")
        raise SystemExit(1) from exc
    health = gate.health()
    if health is None:
        console.print(f"[yellow]{GATE_DOWN_MESSAGE}[/yellow]")
        raise SystemExit(1)
    console.print(f"AI brána {gate.url}: modelů, které teď můžou odpovědět: "
                  f"{available_models(health)}")
    economy = gate.economy(days=days)
    today, period = summarize_economy(economy, datetime.now(UTC).date().isoformat())
    for label, spent in (("dnes", today), (f"za {days} dní", period)):
        console.print(
            f"Útrata AI garmin-routes {label}: {spent.calls} dotazů "
            f"(placených {spent.paid_calls}), tokeny {spent.tokens_in} + {spent.tokens_out}, "
            f"{spent.cost_usd:.4f} USD"
        )
    paid = (economy or {}).get("paid") or {}
    if paid.get("month_left") is not None:
        console.print(f"Placená AI do stropu: zbývá {paid['month_left']} USD tento měsíc.")
    if settings.ai_allow_paid:
        console.print("Placené modely jsou povolené (GARMIN_ROUTES_AI_ALLOW_PAID).")


def run() -> None:
    """Console entry point: UTF-8 output first, then the click command."""
    from garmin_routes.diagnostics import utf8_console

    utf8_console()
    main()

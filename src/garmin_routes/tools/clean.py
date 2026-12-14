"""Clean command implementation for garmin-tools."""

from __future__ import annotations

import os
import shutil
import stat
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import click
import platformdirs
from rich.console import Console
from rich.table import Table

from garmin_routes.tools import format_size

CACHE_DIR_NAMES = {"__pycache__", ".pytest_cache", ".ruff_cache"}
SKIP_WALK_DIRS = {".venv", ".git", ".idea", "node_modules"}
AIDER_ARTIFACTS = (".aider.tags.cache.v4", ".aider.chat.history.md", ".aider.input.history")
PROTECTED_ROOT_NAMES = {
    ".venv", ".git", ".idea", ".env", "src", "tests",
    "pyproject.toml", "uv.lock", "README.md", "SPEC.md", ".gitignore", ".python-version",
}
PROTECTED_WEB_NAMES = {"src", "public", "package.json", "package-lock.json"}


@dataclass(frozen=True, slots=True)
class CleanTarget:
    path: Path
    display: str
    category: str
    size_bytes: int


def _compute_size(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for dirpath, _, filenames in os.walk(path, followlinks=False):
        for name in filenames:
            try:
                total += (Path(dirpath) / name).lstat().st_size
            except OSError:
                continue
    return total


def _is_protected_project_path(path: Path, root: Path) -> bool:
    resolved_root, resolved_path = root.resolve(), path.resolve()
    if resolved_path == resolved_root or not resolved_path.is_relative_to(resolved_root):
        return True
    rel = resolved_path.relative_to(resolved_root)
    if (
        rel.parts[0] in {".venv", ".git", ".idea"}
        or rel.parts[0] == ".env"
        or rel.name.startswith(".env")
    ):
        return True
    if rel.name in CACHE_DIR_NAMES:
        return False
    if rel.parts[0] in PROTECTED_ROOT_NAMES:
        return True
    return len(rel.parts) >= 2 and rel.parts[0] == "web" and rel.parts[1] in PROTECTED_WEB_NAMES


def _add_project_target(
    targets: dict[Path, CleanTarget], path: Path, root: Path, category: str
) -> None:
    if (not path.exists() and not path.is_symlink()) or _is_protected_project_path(path, root):
        return
    resolved = path.resolve()
    if resolved in targets:
        return
    rel = resolved.relative_to(root.resolve()).as_posix()
    targets[resolved] = CleanTarget(
        resolved, f"{rel}/" if resolved.is_dir() else rel, category, _compute_size(resolved)
    )


def collect_clean_targets(
    root: Path, include_outputs: bool = False, include_data: bool = False
) -> list[CleanTarget]:
    """Collect all deletable targets according to the selected flags."""
    targets: dict[Path, CleanTarget] = {}
    for name in AIDER_ARTIFACTS:
        _add_project_target(targets, root / name, root, "cache")
    _add_project_target(targets, root / "cache", root, "cache")
    for pattern in ("*.log", "*.graphml"):
        for match in sorted(root.glob(pattern)):
            if match.is_file():
                _add_project_target(targets, match, root, "cache")

    if (root / "package-lock.json").is_file() and not (root / "package.json").exists():
        _add_project_target(targets, root / "package-lock.json", root, "cache")

    web_dir = root / "web"
    if web_dir.is_dir():
        _add_project_target(targets, web_dir / "node_modules", root, "web")
        _add_project_target(targets, web_dir / "dist", root, "web")
        for pattern in ("*.tsbuildinfo", "*.log"):
            for match in sorted(web_dir.glob(pattern)):
                if match.is_file():
                    _add_project_target(targets, match, root, "web")

    for dirpath, dirnames, _ in os.walk(root, topdown=True, followlinks=False):
        current, kept = Path(dirpath), []
        for dname in sorted(dirnames):
            candidate = current / dname
            if dname in SKIP_WALK_DIRS or candidate.resolve() in targets:
                continue
            if dname in CACHE_DIR_NAMES:
                _add_project_target(targets, candidate, root, "cache")
                continue
            kept.append(dname)
        dirnames[:] = kept

    if include_outputs:
        for item in sorted(root.iterdir()):
            if item.is_dir() and item.name.startswith("routes"):
                _add_project_target(targets, item, root, "výstupy")
        for pattern in ("*.gpx", "*.zip"):
            for match in sorted(root.glob(pattern)):
                if match.is_file():
                    _add_project_target(targets, match, root, "výstupy")
        if web_dir.is_dir():
            _add_project_target(targets, web_dir / "web.zip", root, "výstupy")

    if include_data:
        # Only what can be downloaded again: the OSM extracts, the tiles built from them and the
        # cache. The app data folder also holds the runner's runs, learned data and routes
        # (learning.sqlite, runs/, jobs/): those are never touched here.
        app_data = Path(platformdirs.user_data_dir("garmin-routes"))
        data_items: list[tuple[str, Path]] = [
            ("app-cache", Path(platformdirs.user_cache_dir("garmin-routes"))),
            ("map tiles", app_data / "tiles"),
        ]
        if app_data.is_dir():
            data_items += [("OSM extract", p) for p in sorted(app_data.glob("*.pbf"))]
        for label, dpath in data_items:
            if not dpath.exists():
                continue
            resolved = dpath.resolve()
            if resolved in targets:
                continue
            targets[resolved] = CleanTarget(
                resolved, f"{resolved} ({label})", "data", _compute_size(resolved)
            )

    return sorted(targets.values(), key=lambda t: (t.category, t.display))


def _on_remove_error(func: Callable[[str], Any], path_str: str, exc: BaseException) -> None:
    if isinstance(exc, PermissionError):
        try:
            os.chmod(path_str, stat.S_IWRITE)
            func(path_str)
            return
        except OSError:
            pass
    raise exc


def _delete_target(target: CleanTarget) -> str | None:
    path = target.path
    try:
        if path.is_symlink() or path.is_file():
            try:
                path.unlink()
            except PermissionError:
                os.chmod(path, stat.S_IWRITE)
                path.unlink()
        elif path.is_dir():
            shutil.rmtree(path, onexc=_on_remove_error)
    except OSError as exc:
        return str(exc)
    return None


def _render_table(targets: list[CleanTarget], console: Console) -> None:
    table = Table(title="Položky ke smazání")
    table.add_column("Cesta", style="cyan")
    table.add_column("Kategorie", style="magenta")
    table.add_column("Velikost", justify="right", style="green")
    total_bytes = sum(t.size_bytes for t in targets)
    for target in targets:
        table.add_row(target.display, target.category, format_size(target.size_bytes))
    table.add_section()
    table.add_row(f"Celkem ({len(targets)} položek)", "", format_size(total_bytes), style="bold")
    console.print(table)


def run_clean(
    root: Path,
    include_outputs: bool = False,
    include_data: bool = False,
    dry_run: bool = False,
    yes: bool = False,
    console: Console | None = None,
) -> int:
    """Display clean targets and optionally delete them. Returns exit code."""
    out = console or Console()
    if (root / ".venv").exists():
        out.print("[yellow]smaž .venv ručně nebo ho uvolni po ukončení[/yellow]")

    targets = collect_clean_targets(
        root, include_outputs=include_outputs, include_data=include_data
    )
    if not targets:
        out.print("Nic ke smazání.")
        return 0

    _render_table(targets, out)
    if dry_run:
        out.print("Dry-run: nic nebylo smazáno.")
        return 0

    data_targets = [t for t in targets if t.category == "data"]
    if data_targets:
        size = format_size(sum(t.size_bytes for t in data_targets))
        out.print(
            f"[bold yellow]Varování:[/bold yellow] mazání aplikačních dat ({size}) "
            "odstraní stažené mapy a dlaždice. Při příštím spuštění se znovu stáhne "
            "asi 950 MB a přestaví se dlaždice (asi 20 minut)."
        )

    if not yes:
        if not click.confirm("Smazat?", default=False):
            out.print("Zrušeno.")
            return 0
        if data_targets and not click.confirm(
            "Opravdu chcete trvale smazat i stažená mapová data a dlaždice?", default=False
        ):
            out.print("Zrušeno.")
            return 0

    failures: list[tuple[Path, str]] = []
    freed, deleted = 0, 0
    for target in targets:
        err = _delete_target(target)
        if err is not None:
            failures.append((target.path, err))
        else:
            deleted += 1
            freed += target.size_bytes

    out.print(f"Smazáno {deleted} položek ({format_size(freed)}).")
    if failures:
        out.print("[bold red]Některé položky se nepodařilo smazat:[/bold red]")
        for failed_path, reason in failures:
            out.print(f"  - {failed_path}: {reason}")
        return 1
    return 0
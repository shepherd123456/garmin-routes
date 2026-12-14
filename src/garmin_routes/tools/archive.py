"""Archive and secret-scan utilities for garmin-tools."""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import zipfile
from dataclasses import dataclass
from datetime import date
from pathlib import Path

from rich.console import Console
from rich.table import Table

from garmin_routes.tools import format_size

MAX_SCAN_BYTES = 5 * 1024 * 1024
EXCLUDED_DIRS = {
    ".venv",
    ".idea",
    ".vscode",
    "__pycache__",
    "node_modules",
    ".pytest_cache",
    ".ruff_cache",
}
# Run records, tracks, databases and map data are personal or downloadable: never archived.
EXCLUDED_EXTENSIONS = (
    ".log", ".graphml", ".gpx", ".zip", ".tsbuildinfo",
    ".fit", ".tcx", ".kml", ".kmz", ".geojson", ".sqlite", ".sqlite3", ".db",
    ".pbf", ".osm", ".hgt", ".bundle",
)
SECRET_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Google API klíč", re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    (
        "API klíč v proměnné prostředí",
        re.compile(
            r"\b(?:GEMINI_API_KEY|GOOGLE_API_KEY)\s*=\s*"
            r"(?:['\"]([^'\"]+)['\"]|([^\s'\"#]+))"
        ),
    ),
    ("Privátní klíč", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
)
POST_UNPACK_MESSAGE = (
    "Po rozbalení: uv sync, potom uv run garmin-routes-web. "
    "Mapová data se při prvním použití stáhnou a postaví automaticky "
    "(asi 950 MB a 20 minut)."
)


class ArchiveError(RuntimeError):
    """Raised when archiving fails or is aborted."""


@dataclass(frozen=True, slots=True)
class SecretFinding:
    """Location of a potential secret detected prior to zipping."""

    rel_path: str
    line_no: int
    kind: str


def _should_exclude_dir(
    rel_dir: Path,
    name: str,
    with_git: bool,
    no_dist: bool,
) -> bool:
    if name in EXCLUDED_DIRS:
        return True
    if name == ".git" and not with_git:
        return True
    if name.startswith(".aider"):
        return True
    if rel_dir == Path(".") and (name in ("cache", "logs") or name.startswith("routes")):
        return True
    if rel_dir == Path("web") and name == "dist" and no_dist:
        return True
    return False


def _should_exclude_file(
    rel_dir: Path,
    name: str,
    root: Path,
    in_git: bool,
) -> bool:
    if in_git:
        return False
    if name == ".env" or name.startswith(".env."):
        return True
    if name.startswith(".aider"):
        return True
    if name.lower().endswith(EXCLUDED_EXTENSIONS):
        return True
    if (
        rel_dir == Path(".")
        and name == "package-lock.json"
        and not (root / "package.json").exists()
    ):
        return True
    return False


def collect_archive_files(
    root: Path,
    with_git: bool = False,
    no_dist: bool = False,
) -> list[Path]:
    """Collect relative paths of files to include in the distribution zip."""
    collected: list[Path] = []
    resolved_root = root.resolve()

    for dirpath, dirnames, filenames in os.walk(resolved_root, topdown=True, followlinks=False):
        current = Path(dirpath)
        rel_dir = current.relative_to(resolved_root)
        in_git = ".git" in rel_dir.parts

        dirnames[:] = sorted(
            d
            for d in dirnames
            if not _should_exclude_dir(rel_dir, d, with_git=with_git, no_dist=no_dist)
        )

        for fname in sorted(filenames):
            if _should_exclude_file(rel_dir, fname, resolved_root, in_git=in_git):
                continue
            full_path = current / fname
            if full_path.is_file() and not full_path.is_symlink():
                collected.append(full_path.relative_to(resolved_root))

    return sorted(collected, key=lambda p: p.as_posix())


def scan_files_for_secrets(root: Path, rel_files: list[Path]) -> list[SecretFinding]:
    """Scan text files (<= 5 MB) for API keys and private key headers."""
    findings: list[SecretFinding] = []
    for rel_path in rel_files:
        full_path = root / rel_path
        try:
            if full_path.stat().st_size > MAX_SCAN_BYTES:
                continue
            raw = full_path.read_bytes()
        except OSError:
            continue
        if b"\x00" in raw:
            continue
        try:
            text = raw.decode("utf-8")
        except UnicodeDecodeError:
            continue

        posix_rel = rel_path.as_posix()
        for line_no, line in enumerate(text.splitlines(), start=1):
            for kind, pattern in SECRET_PATTERNS:
                if pattern.search(line):
                    findings.append(SecretFinding(posix_rel, line_no, kind))
    return findings


def run_frontend_build(root: Path, console: Console) -> None:
    """Run 'npm run build' in web/ before creating the archive."""
    web_dir = root / "web"
    if not web_dir.is_dir():
        raise ArchiveError("Adresář web/ nebyl nalezen.")
    npm_exe = shutil.which("npm")
    if npm_exe is None:
        raise ArchiveError(
            "Příkaz npm nebyl nalezen. Nainstalujte prosím Node.js "
            "(https://nodejs.org/) nebo použijte --no-dist."
        )

    console.print("[cyan]Spouštím npm run build ve web/...[/cyan]")
    result = subprocess.run(
        [npm_exe, "run", "build"],
        cwd=web_dir,
        capture_output=True,
        text=True,
    )
    if result.stdout:
        console.print(result.stdout, end="")
    if result.stderr:
        console.print(result.stderr, end="")
    if result.returncode != 0:
        raise ArchiveError(f"Příkaz 'npm run build' selhal s návratovým kódem {result.returncode}.")


def resolve_output_path(root: Path, output: Path | None) -> Path:
    """Resolve destination zip path and verify it lies outside the project root."""
    if output is None:
        filename = f"garmin_routes-{date.today():%Y%m%d}.zip"
        target = (root.parent / filename).resolve()
    else:
        target = output.resolve()

    resolved_root = root.resolve()
    if target == resolved_root or target.is_relative_to(resolved_root):
        raise ArchiveError(f"Výstupní archiv nesmí být uvnitř projektu: {target}")
    return target


def create_archive(
    root: Path,
    output: Path | None = None,
    with_git: bool = False,
    no_dist: bool = False,
    build: bool = False,
    console: Console | None = None,
) -> Path:
    """Validate, scan for secrets, and write the distribution zip archive."""
    out = console or Console()
    output_path = resolve_output_path(root, output)

    if build:
        run_frontend_build(root, out)

    rel_files = collect_archive_files(root, with_git=with_git, no_dist=no_dist)
    findings = scan_files_for_secrets(root, rel_files)
    if findings:
        table = Table(title="Nalezeny potenciální tajné klíče — archivace zrušena")
        table.add_column("Soubor", style="cyan")
        table.add_column("Řádek", justify="right", style="yellow")
        table.add_column("Typ", style="red")
        for item in findings:
            table.add_row(item.rel_path, str(item.line_no), item.kind)
        out.print(table)
        raise ArchiveError(
            "Odstraňte prosím citlivé údaje ze souborů výše (např. je přesuňte do .env) "
            "a spusťte archivaci znovu."
        )

    output_path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(output_path, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        for rel_path in rel_files:
            arcname = f"garmin_routes/{rel_path.as_posix()}"
            zf.write(root / rel_path, arcname=arcname)

    zip_size = output_path.stat().st_size
    out.print(f"[green]Archiv vytvořen:[/green] {output_path}")
    out.print(f"Velikost: {format_size(zip_size)} | Počet souborů: {len(rel_files)}")
    out.print(POST_UNPACK_MESSAGE)
    return output_path
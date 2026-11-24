"""Project maintenance utilities for garmin-routes."""

from __future__ import annotations

import tomllib
from pathlib import Path

PROJECT_NAME = "garmin-routes"


class ProjectRootError(RuntimeError):
    """Raised when the garmin-routes project root cannot be located."""


def find_project_root(start: Path | None = None) -> Path:
    """Walk up from start (or CWD) to the first pyproject.toml for garmin-routes."""
    current = (start or Path.cwd()).resolve()
    if current.is_file():
        current = current.parent

    for candidate in (current, *current.parents):
        pyproject = candidate / "pyproject.toml"
        if not pyproject.is_file():
            continue
        try:
            data = tomllib.loads(pyproject.read_text(encoding="utf-8"))
        except (OSError, tomllib.TOMLDecodeError):
            continue
        project = data.get("project")
        if isinstance(project, dict) and project.get("name") == PROJECT_NAME:
            return candidate

    raise ProjectRootError(
        "Kořenový adresář projektu 'garmin-routes' (pyproject.toml) nebyl nalezen."
    )


def format_size(num_bytes: int) -> str:
    """Format byte size into a human-readable string."""
    size = float(num_bytes)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024.0 or unit == "GB":
            if unit == "B":
                return f"{int(size)} B"
            return f"{size:.1f} {unit}"
        size /= 1024.0
    return f"{num_bytes} B"


__all__ = ["PROJECT_NAME", "ProjectRootError", "find_project_root", "format_size"]
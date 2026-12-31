"""scope.yaml says what belongs to this app; the portal reads it (SPOLUPRACE.md)."""

from __future__ import annotations

from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
FIELDS = {
    "name",
    "purpose",
    "port",
    "manager",
    "in_scope",
    "out_of_scope",
    "data",
    "tech",
    "keywords",
}


def test_scope_has_every_field_and_marks_the_data_sensitive() -> None:
    scope = yaml.safe_load((ROOT / "scope.yaml").read_text(encoding="utf-8"))
    assert FIELDS <= set(scope)
    assert scope["name"] == "garmin_routes" and scope["port"] == 8004
    assert 3 <= len(scope["in_scope"]) <= 8
    assert all("->" in line for line in scope["out_of_scope"])
    assert {"owns", "reads", "sensitive"} <= set(scope["data"])
    # Runs and starts are where the owner lives and moves: never out of this computer.
    assert scope["data"]["sensitive"] is True

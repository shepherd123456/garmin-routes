"""Every routing rule names its source: an authority with a link, or our own judgement."""

from __future__ import annotations

from pathlib import Path

from app_kit.authorities import check

from garmin_routes import config, route_check, rules
from garmin_routes.rule_sources import AUTHORITIES, ROLES, RULE_SOURCES, as_markdown

# Names in rules.py that are bookkeeping, not rules.
_NOT_RULES = {
    "RULES_VERSION",
    "OPEN",
    "RESTRICTED",
    "CLOSED",
    "WAY_RULE_KEYS",
    "AREA_RULE_KEYS",
    "BARRIER_RULE_KEYS",
    "AREA_FILTER_KEYS",
}
_CHECKER_RULES = {
    "SELF_NEAR_M",
    "SELF_MIN_GAP_M",
    "SHORT_LAP_MIN_M",
    "SMALL_LOOP_MIN_M",
    "SMALL_LOOP_SHARE",
    "THIN_ROUNDNESS",
}
_CONFIG_RULES = {
    "QUIET_HIGHWAY_WEIGHTS",
    "_NATURE_HIGHWAY_WEIGHTS",
    "_MIXED_HIGHWAY_WEIGHTS",
    "TRAIL_HIGHWAYS",
    "UNPAVED_SURFACES",
    "PAVED_SURFACES",
    "SOFT_SURFACES",
    "GREEN_TAGS",
    "PATH_WIDTH_ESTIMATES",
    "TRACK_WIDTH_BY_TRACKTYPE",
    "MARKED_TRAIL_COST_FACTOR",
}


def _rules() -> set[str]:
    names = {f"rules.{name}" for name in vars(rules) if name.isupper() and name not in _NOT_RULES}
    names |= {f"route_check.{name}" for name in _CHECKER_RULES}
    names |= {f"config.{name}" for name in _CONFIG_RULES}
    return names


def test_every_rule_names_a_known_authority_or_our_judgement() -> None:
    assert check(sorted(_rules()), RULE_SOURCES, AUTHORITIES, roles=ROLES) == []


def test_every_rule_names_something_that_exists() -> None:
    for key in RULE_SOURCES:
        module, name = key.split(".", 1)
        assert hasattr({"rules": rules, "route_check": route_check, "config": config}[module], name)


def test_the_document_matches_the_code() -> None:
    doc = Path(__file__).resolve().parents[1] / "docs" / "RULE_SOURCES.md"
    assert doc.read_text(encoding="utf-8") == as_markdown(), (
        "docs/RULE_SOURCES.md is stale: uv run python -m garmin_routes.rule_sources"
    )

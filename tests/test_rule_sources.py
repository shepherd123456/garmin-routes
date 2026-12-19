"""Every routing rule names its source: an authority with a link, or our own judgement."""

from __future__ import annotations

from datetime import date
from pathlib import Path

from garmin_routes import config, route_check, rules
from garmin_routes.rule_sources import AUTHORITIES, RULE_SOURCES, as_markdown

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


def test_every_rule_has_a_source() -> None:
    expected = {
        f"rules.{name}" for name in vars(rules) if name.isupper() and name not in _NOT_RULES
    }
    expected |= {f"route_check.{name}" for name in _CHECKER_RULES}
    expected |= {f"config.{name}" for name in _CONFIG_RULES}
    assert expected - set(RULE_SOURCES) == set(), "rules without a source"
    for key in RULE_SOURCES:
        module, name = key.split(".", 1)
        assert hasattr({"rules": rules, "route_check": route_check, "config": config}[module], name)


def test_sources_name_known_authorities_and_say_why() -> None:
    for key, source in RULE_SOURCES.items():
        assert set(source.authorities) <= set(AUTHORITIES), key
        assert source.note.strip(), key
    for authority in AUTHORITIES.values():
        assert authority.url and authority.why
        assert authority.kind in {"map", "law", "institution", "owner"}
        assert authority.licence.strip(), authority.name
        assert date.fromisoformat(authority.verified) <= date.today(), authority.name


def test_the_document_matches_the_code() -> None:
    doc = Path(__file__).resolve().parents[1] / "docs" / "RULE_SOURCES.md"
    assert doc.read_text(encoding="utf-8") == as_markdown(), (
        "docs/RULE_SOURCES.md is stale: uv run python -m garmin_routes.rule_sources"
    )

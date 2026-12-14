"""A plain-language report of what the app learned, for the runner (not for the planner)."""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime

from garmin_routes.learning.learned_items import LearnedItem, list_learned_items
from garmin_routes.learning.store import LearningStore

RUNS_FOR_GOOD = 3  # from this many runs on the learned model is considered reliable

_AVOID_NAMES = {
    ("stop", "traffic_light"): "semafory a přechody, kde se čeká",
    ("stop", "level_crossing"): "železniční přejezdy",
    ("stop", None): "místa, kde ses dlouho zdržel",
    ("blocked", None): "neprůchodné nebo zavřené úseky",
    ("junction", None): "nejasné křižovatky (trasu tam raději vedu jinudy)",
    ("unpleasant", None): "úseky s nepříjemným povrchem",
}
_PREFER_NAME = "úseky, které se ti líbily"
_LIKED_RUNS = "úseky běhů, které jsi ohodnotil 4 nebo 5 hvězdičkami (jen mírně)"
_DISLIKED_RUNS = "úseky běhů, které jsi ohodnotil 1 nebo 2 hvězdičkami (jen mírně)"


@dataclass(slots=True)
class LearningReport:
    level: str  # none, early or good
    runs: int
    headline: str
    avoid: list[str] = field(default_factory=list)
    prefer: list[str] = field(default_factory=list)
    switched_off: int = 0
    next_step: str = ""


def _places(count: int) -> str:
    if count == 1:
        return "1 místo"
    if 2 <= count <= 4:
        return f"{count} místa"
    return f"{count} míst"


def _counted_runs(count: int) -> str:
    if count == 1:
        return "1 běh"
    if 2 <= count <= 4:
        return f"{count} běhy"
    return f"{count} běhů"


def _runs(count: int) -> str:
    if count == 1:
        return "1 běhu"
    return f"{count} běhů"


def _avoid_key(item: LearnedItem) -> tuple[str, str | None]:
    if item.kind == "stop" and item.label in ("traffic_light", "level_crossing"):
        return ("stop", item.label)
    return (item.kind, None)


def build_report(store: LearningStore, now: datetime | None = None) -> LearningReport:
    """Summarise the learned items the planner currently uses (switched-off ones only counted)."""
    runs = store.count_done_runs()
    items = list_learned_items(store, now)
    active = [item for item in items if not item.disabled]
    off = len(items) - len(active)

    avoid_counts: dict[tuple[str, str | None], int] = {}
    liked = 0
    for item in active:
        if item.kind == "liked":
            liked += 1
            continue
        key = _avoid_key(item)
        if key in _AVOID_NAMES:
            avoid_counts[key] = avoid_counts.get(key, 0) + 1
    avoid = [
        f"{_AVOID_NAMES[key]}: {_places(count)}"
        for key, count in sorted(avoid_counts.items(), key=lambda pair: -pair[1])
    ]
    prefer = [f"{_PREFER_NAME}: {_places(liked)}"] if liked else []
    stars = store.count_rated_runs()
    liked_runs = stars.get(4, 0) + stars.get(5, 0)
    disliked_runs = stars.get(1, 0) + stars.get(2, 0)
    if liked_runs:
        prefer.append(f"{_LIKED_RUNS}: {_counted_runs(liked_runs)}")
    if disliked_runs:
        avoid.append(f"{_DISLIKED_RUNS}: {_counted_runs(disliked_runs)}")

    if runs == 0:
        return LearningReport(
            level="none",
            runs=0,
            headline="Zatím se nic nenaučila: aplikace nemá žádný nahraný běh.",
            switched_off=off,
            next_step="Vyber trasu, proběhni ji a nahraj záznam z hodinek.",
        )
    if not active and not (liked_runs or disliked_runs):
        return LearningReport(
            level="early",
            runs=runs,
            headline=f"Z {_runs(runs)} si zatím nic nepamatuje: nic jsi nepotvrdil.",
            switched_off=off,
            next_step="Odpověz u nahraného běhu na otázky, ať ví, co z toho si zapamatovat.",
        )
    level = "good" if runs >= RUNS_FOR_GOOD else "early"
    headline = (
        f"Učí se z {_runs(runs)} a drží si {_places(len(active))}."
        if active
        else f"Učí se z {_runs(runs)}, zatím jen z tvých hvězdiček."
    )
    if level == "early":
        next_step = (
            f"Plánování bude spolehlivější po {RUNS_FOR_GOOD} bězích. "
            "Další trasu klidně vygeneruj, už se podle toho řídí."
        )
    else:
        next_step = "Generuj další trasy, aplikace se podle těchto zkušeností řídí."
    return LearningReport(
        level=level,
        runs=runs,
        headline=headline,
        avoid=avoid,
        prefer=prefer,
        switched_off=off,
        next_step=next_step,
    )

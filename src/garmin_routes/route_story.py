"""A short Czech story of a loop, put together by code from its portrait (no language model).

Every sentence stands on a measured fact and says no more than the fact does: a setting is named
only where it covers a good part of the stretch, a hill only where there is one. What is missing in
the data is left out. Place names stand in brackets, because code cannot inflect them. The
thresholds are this project's own judgement.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from garmin_routes.route_portrait import Passage, Relief, RoutePortrait

MAX_SENTENCES = 4
EDGE_SHARE = 0.15  # the start and the way home: this much of the route ...
EDGE_MIN_KM, EDGE_MAX_KM = 0.6, 1.5  # ... within these bounds
SETTING_SHARE = 0.4  # a park or a river must cover this much of a stretch to stand for it
SETTING_MIN_KM = 0.2
GREEN_SHARE = 0.6
SURFACE_SHARE = 0.85
FLAT_RANGE_M = 6.0
SLOPE_M = 12.0  # a start or a finish this much higher or lower is uphill or downhill
CLIMB_MIN_M = 15.0
FLAT_ASCENT_M_PER_KM = 10.0  # flat lowland, as in loops.py
SAME_PLACE_KM = 0.5
TWICE_PCT = 20.0  # the share of the route run for the second time; half is there and back

_THROUGH = {"water": "podél vody", "park": "parkem", "forest": "lesem", "green": "zelení"}
_AT = {"water": "u vody", "park": "v parku", "forest": "v lese", "green": "v zeleni"}
_PASSING = {
    "water": "běžíš podél vody",
    "park": "proběhneš parkem",
    "forest": "proběhneš lesem",
    "square": "přeběhneš náměstí",
    "historic": "mineš historické místo",
    "peak": "mineš vrchol",
    "viewpoint": "mineš vyhlídku",
    "museum": "mineš muzeum",
}


@dataclass(frozen=True, slots=True)
class _Setting:
    kind: str  # a key of _THROUGH
    name: str | None = None


def _decimal(value: float) -> str:
    return f"{value:.1f}".replace(".", ",")


def _distance(km: float) -> str:
    return f"{_decimal(km)} km" if km >= 0.95 else f"{max(1, round(km * 10)) * 100} m"


def _around(km: float) -> str:
    """Where on the route: the same numbers as the kilometre marks on the map."""
    return f"kolem {round(km)}. km" if km >= 0.5 else "hned na začátku"


def _capital(text: str) -> str:
    return text[:1].upper() + text[1:]


def _named(words: str, name: str | None) -> str:
    return f"{words} ({name})" if name else words


def _overlap(a0: float, a1: float, b0: float, b1: float) -> float:
    return max(0.0, min(a1, b1) - max(a0, b0))


def _setting(portrait: RoutePortrait, begin: float, end: float) -> _Setting | None:
    """What the stretch runs through, if one thing covers enough of it."""
    span = end - begin
    covered: dict[tuple[str, str | None], float] = {}
    for p in portrait.passages:
        if p.kind in ("water", "park", "forest"):
            key = (p.kind, p.name)
            covered[key] = covered.get(key, 0.0) + _overlap(begin, end, p.from_km, p.to_km)
    enough = {
        key: km for key, km in covered.items() if km >= max(SETTING_MIN_KM, SETTING_SHARE * span)
    }
    if enough:
        def weight(key: tuple[str, str | None]) -> float:
            # Water is what a runner remembers, and a name says more than none.
            return enough[key] * (1.25 if key[0] == "water" else 1.0) * (1.1 if key[1] else 1.0)

        return _Setting(*max(enough, key=weight))
    green = sum(g.share * _overlap(begin, end, g.from_km, g.to_km) for g in portrait.greenery)
    return _Setting("green") if span > 0 and green / span >= GREEN_SHARE else None


def _surface(portrait: RoutePortrait, begin: float, end: float) -> str | None:
    if not portrait.surfaces or end <= begin:
        return None
    unpaved = sum(
        _overlap(begin, end, s.from_km, s.to_km) for s in portrait.surfaces if s.unpaved
    ) / (end - begin)
    if unpaved >= SURFACE_SHARE:
        return "po nezpevněných cestách"
    return "po zpevněných cestách" if unpaved <= 1.0 - SURFACE_SHARE else None


def _slope(relief: Relief | None, length_km: float, begin: float, end: float) -> str | None:
    """flat, up or down; None when it is none of them or not known."""
    if relief is None or length_km <= 0:
        return None
    last = len(relief.heights_m) - 1
    part = relief.heights_m[round(begin / length_km * last) : round(end / length_km * last) + 1]
    if len(part) < 2:
        return None
    if max(part) - min(part) <= FLAT_RANGE_M:
        return "flat"
    change = part[-1] - part[0]
    if abs(change) < SLOPE_M:
        return None
    return "up" if change > 0 else "down"


class _Teller:
    def __init__(self, portrait: RoutePortrait) -> None:
        self.portrait = portrait
        self.length = portrait.length_km
        self.edge = min(EDGE_MAX_KM, max(EDGE_MIN_KM, EDGE_SHARE * self.length), self.length / 2)
        self.told: set[str] = set()  # names already used
        # Loops of one job are read side by side: the wording differs, yet stays put for a loop.
        self.seed = round(self.length * 100)

    def pick(self, *variants: str) -> str:
        return variants[self.seed % len(variants)]

    def words(self, phrases: dict[str, str], setting: _Setting) -> str:
        """The setting in words; a name is said once."""
        name = setting.name if setting.name not in self.told else None
        if name:
            self.told.add(name)
        return _named(phrases[setting.kind], name)

    def through(self, setting: _Setting | None, begin: float, end: float) -> str:
        if setting is not None:
            return " " + self.words(_THROUGH, setting)
        surface = _surface(self.portrait, begin, end)
        return f" {surface}" if surface else ""

    def is_flat(self) -> bool:
        relief = self.portrait.relief
        return (
            relief is not None
            and self.climb_at() is None
            and relief.ascent_m <= FLAT_ASCENT_M_PER_KM * self.length
        )

    def slope(self, begin: float, end: float) -> str | None:
        """Not said on a flat route: there one sentence says it for all of it."""
        if self.is_flat():
            return None
        return _slope(self.portrait.relief, self.length, begin, end)

    def opening(self, green_pct: float, unpaved_pct: float) -> str:
        setting = _setting(self.portrait, 0.0, self.edge)
        slope = self.slope(0.0, self.edge)
        if slope == "up" and self.climb_at() is not None and (self.climb_at() or 0) < 0.5:
            slope = None  # the sentence about the climb says it
        through = self.through(setting, 0.0, self.edge)
        if slope == "flat":
            return self.pick(
                f"Na rozehřátí je rovina{through}.", f"Rozběhneš se po rovině{through}."
            )
        if slope == "up":
            return f"Hned od startu se stoupá{through}."
        if slope == "down":
            return f"Ze startu to jde z kopce{through}."
        if through:
            return self.pick(f"Začátek vede{through}.", f"Vyběhneš{through}.")
        length = _distance(self.length)
        if green_pct >= 50:
            return f"Okruh měří {length} a {round(green_pct)} % vede zelení."
        return f"Okruh měří {length}, nezpevněných cest je na něm {round(unpaved_pct)} %."

    def climb_at(self) -> float | None:
        relief = self.portrait.relief
        if relief is None or relief.climb is None or relief.climb.gain_m < CLIMB_MIN_M:
            return None
        return relief.climb.from_km

    def hills(self) -> tuple[float, str] | None:
        """(where on the route, sentence) about the climbing."""
        relief = self.portrait.relief
        if relief is None:
            return None
        if self.climb_at() is not None and relief.climb is not None:
            climb = relief.climb
            steep = relief.steepest
            tail = ""
            if steep and steep.from_km >= climb.from_km and steep.to_km <= climb.to_km + 0.05:
                tail = f", v nejprudších 200 metrech má sklon {round(steep.grade_pct)} %"
            gain, run = round(climb.gain_m), _distance(climb.to_km - climb.from_km)
            where = _around(climb.from_km)
            return climb.from_km, self.pick(
                f"Hlavní stoupání začíná {where}: {gain} m výš na {run}{tail}.",
                f"{_capital(where)} přijde kopec: na {run} nastoupáš {gain} m{tail}.",
            )
        if relief.ascent_m < 5:
            return 0.0, "Trasa je celá prakticky rovná."
        total = round(relief.ascent_m)
        if self.is_flat():
            return 0.0, self.pick(
                f"Velký kopec nečekej, na celé trase nastoupáš {total} m.",
                f"Je to rovinatá trasa, celkem nastoupáš {total} m.",
            )
        return 0.0, f"Velký kopec nečekej, ale trasa se vlní: dohromady nastoupáš {total} m."

    def turning_point(self) -> tuple[float, str] | None:
        at = self.portrait.farthest_at_km
        if self.portrait.farthest_km < 0.3:
            return None
        relief = self.portrait.relief
        highest = False
        if relief is not None and self.climb_at() is not None:
            top = relief.heights_m.index(max(relief.heights_m))
            highest = abs(top / (len(relief.heights_m) - 1) * self.length - at) <= SAME_PLACE_KM
        setting = _setting(self.portrait, max(0.0, at - 0.25), min(self.length, at + 0.25))
        place = f", {self.words(_AT, setting)}" if setting else ""
        both = " a zároveň nejvýš" if highest else ""
        away = _distance(self.portrait.farthest_km)
        return at, self.pick(
            f"Nejdál od startu{both} jsi {_around(at)}{place}; vzdušnou čarou je to {away}.",
            f"{_capital(_around(at))} jsi nejdál od startu{both}, {away} vzdušnou čarou{place}.",
            f"Obrat přijde {_around(at)}{place}: {away} vzdušnou čarou od startu,"
            f" {'dál ani výš' if highest else 'dál'} už to nebude.",
        )

    def way_home(self, overlap_pct: float) -> str | None:
        begin = self.length - self.edge
        setting = _setting(self.portrait, begin, self.length)
        slope = self.slope(begin, self.length)
        again = setting is not None and setting == _setting(self.portrait, 0.0, self.edge)
        if slope is None and overlap_pct >= TWICE_PCT:
            return f"Asi {round(overlap_pct)} % trasy běžíš po stejné cestě podruhé."
        if setting is None and slope is None:
            return None
        through = self.through(setting, begin, self.length)
        if again:
            through = " znovu" + through
        if slope == "down":
            return self.pick(f"Domů to jde z kopce{through}.", f"Závěr vede z kopce{through}.")
        if slope == "up":
            return f"Nech si síly na závěr: domů se stoupá{through}."
        if slope == "flat":
            return self.pick(
                f"Domů doběhneš po rovině{through}.", f"Závěr vede po rovině{through}."
            )
        return self.pick(f"Domů se vracíš{through}.", f"Závěr vede{through}.")

    def highlight(self) -> tuple[float, str] | None:
        """A named place on the way that no other sentence mentions."""

        def rank(p: Passage) -> tuple[bool, float]:
            return p.kind not in ("water", "park", "forest"), p.to_km - p.from_km

        places = [
            p
            for p in self.portrait.passages
            if p.name and p.name not in self.told and self.edge <= p.from_km < self.length - 0.5
        ]
        if not places:
            return None
        best = max(places, key=rank)
        passing = _named(_PASSING[best.kind], best.name)
        return best.from_km, f"{_capital(_around(best.from_km))} {passing}."


def tell_story(
    portrait: RoutePortrait, *, green_pct: float, unpaved_pct: float, overlap_pct: float
) -> str:
    """Two to four sentences in the order of the run."""
    teller = _Teller(portrait)
    first = teller.opening(green_pct, unpaved_pct)
    middle = [part for part in (teller.hills(), teller.turning_point()) if part]
    last = teller.way_home(overlap_pct)
    if 1 + len(middle) + bool(last) < MAX_SENTENCES and (extra := teller.highlight()):
        middle.append(extra)
    middle.sort(key=lambda part: part[0])
    sentences = [first, *(text for _, text in middle), *([last] if last else [])]
    if len(sentences) < 2:
        sentences.append(f"Celkem má trasa {_decimal(portrait.length_km)} km.")
    # A number never parts from its unit at the end of a line.
    return re.sub(r"(\d\.?) (?=(?:km|m|%)(?![^\W\d_]))", "\\1\u00a0", " ".join(sentences))

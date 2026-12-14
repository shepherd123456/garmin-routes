"""A language model reads the planned loops of one job and says which one to run and why.

The planner already ranks loops by its cost function; the review adds what a numbers table does
not say on its own: how the measures trade off against what the runner asked for, in a sentence
the runner understands. The model only sees measures and the wishes from the job request, never
coordinates, the start address, landmark names or file names. Its answer is checked (known route,
score 1..10, short texts) and kept in the job directory, so the same loops are never asked twice.
"""

from __future__ import annotations

import hashlib
import json
import threading
from collections.abc import Iterable
from datetime import UTC, datetime
from pathlib import Path
from string import ascii_uppercase
from typing import Any

from garmin_routes.ai.gate import Gate, GateAnswer, GateError

REVIEW_FILE = "ai_review.json"
REVIEW_VERSION = 2
# The strongest models get a shorter turn: when they are overloaded the fallback must still
# answer while the runner looks at the page (worst case about two minutes in all).
BEST_DEADLINE_S = 60.0
DEADLINE_S = 60.0
MAX_ROUTES = 45
MAX_SUMMARY_CHARS = 400
MAX_VERDICT_CHARS = 200
MAX_POINT_CHARS = 90
MAX_POINTS = 3

PROFILE_MEANING = {
    "nature": "as much green (parks, forest, meadows) and soft trails as possible, little traffic",
    "mixed": "a balance of green and ordinary quiet streets",
    "far": "reach as far from the start as possible on quiet roads (a big round, no zigzag)",
}

SYSTEM_PROMPT = """You review running loops that a route planner generated for one runner. \
Every loop starts and ends at the same place. For each loop you get measures, and you get what \
the runner asked for. Judge each loop for THIS runner and say which one to run.

Measures:
- profile: the style the planner aimed for (nature / mixed / far, see profile_meaning)
- length_km and target range min_km..max_km: within the range is right, outside is a flaw
- green_pct: share of the loop through parks, forests, meadows; higher is nicer to run
- unpaved_pct: share on unpaved surfaces or trails; good for nature runs, bad when the runner \
asked to avoid soft surfaces (avoid_soft_surfaces) or in wet weather
- max_dist_km: how far from the start the loop reaches; for "far" more is better, for other \
profiles a tiny value means the loop circles near home
- overlap_pct: share of the loop that runs the same street twice; above 10 is dull, above 25 \
is an out-and-back
- turns_per_km and sharp_turns_per_km: many sharp turns break the rhythm
- narrowest_m: the narrowest path on the loop in metres (null = unknown); below 1 m is a \
single-track; compare with min_path_width_m the runner asked for
- expected_stop_s: seconds the runner probably waits at known traffic lights and crossings
- learned_items_used: how many things the planner learned from the runner's earlier runs \
(waits, blocked ways, liked stretches) it took into account; more means better-informed
- checks: what the app computed exactly by comparing the loop with the runner's wishes. Trust \
checks over your own arithmetic. Mention a flaw of length, overlap, turns, width or surface only \
when checks list it; when checks say the length is within the range, never call it too long or \
too short.

Reply with ONLY the JSON object of the schema. Rules:
- score is an integer 1..10 (10 = the best loop for this runner, 5 = acceptable, below 4 = \
better skip). Compare the loops with each other; do not give them all the same score.
- verdict is ONE Czech sentence (at most 160 characters) a runner understands: what the loop is \
like, not a list of numbers.
- pros and cons: at most 3 each, short Czech phrases (at most 80 characters). Use plain words \
("hodně zeleně", "dvakrát stejnou ulicí"), round numbers.
- best is the letter of the loop you would run first. summary is 1-2 Czech sentences explaining \
the choice and when another loop would be the better pick.
- Write only Czech with diacritics, no English words. Do not invent anything that the \
measures do not say (no names of \
places, no elevation, no weather)."""


def _review_schema(letters: list[str]) -> dict[str, Any]:
    return {
        "type": "object",
        "properties": {
            "routes": {
                "type": "array",
                "items": {
                    "type": "object",
                    "properties": {
                        "letter": {"type": "string", "enum": letters},
                        "score": {"type": "integer", "minimum": 1, "maximum": 10},
                        "verdict": {"type": "string"},
                        "pros": {"type": "array", "items": {"type": "string"}},
                        "cons": {"type": "array", "items": {"type": "string"}},
                    },
                    "required": ["letter", "score", "verdict", "pros", "cons"],
                },
            },
            "best": {"type": "string", "enum": letters},
            "summary": {"type": "string"},
        },
        "required": ["routes", "best", "summary"],
    }


def _round(value: Any, digits: int = 1) -> float | None:
    try:
        return round(float(value), digits)
    except (TypeError, ValueError):
        return None


def route_facts(props: dict[str, Any]) -> dict[str, Any]:
    """What the model may see about one loop: measures only, nothing that locates it."""
    facts: dict[str, Any] = {
        "profile": props.get("profile"),
        "length_km": _round(props.get("length_km")),
        "green_pct": _round(props.get("green_pct"), 0),
        "unpaved_pct": _round(props.get("unpaved_pct"), 0),
        "max_dist_km": _round(props.get("max_dist_km")),
        "overlap_pct": _round(props.get("overlap_pct"), 0),
    }
    optional = {
        "turns_per_km": _round(props.get("turns_per_km")),
        "sharp_turns_per_km": _round(props.get("sharp_turns_per_km")),
        "narrowest_m": _round(props.get("narrowest_m")),
        "expected_stop_s": _round(props.get("expected_stop_s"), 0),
        "learned_items_used": props.get("learned_items_used"),
    }
    facts.update({key: value for key, value in optional.items() if value is not None})
    return facts


def route_checks(props: dict[str, Any], request: dict[str, Any]) -> list[str]:
    """Exact comparisons with the runner's wishes, so the model does not have to do arithmetic."""
    checks: list[str] = []
    length = _round(props.get("length_km"))
    low, high = request.get("min_km"), request.get("max_km")
    if length is not None and low is not None and high is not None:
        if length < float(low):
            checks.append(f"length {float(low) - length:.1f} km SHORTER than the asked minimum")
        elif length > float(high):
            checks.append(f"length {length - float(high):.1f} km LONGER than the asked maximum")
        else:
            checks.append(f"length within the asked {low:g}-{high:g} km")
    overlap = _round(props.get("overlap_pct"), 0) or 0
    if overlap >= 25:
        checks.append(f"out-and-back: {overlap:.0f} % runs the same street twice")
    elif overlap >= 10:
        checks.append(f"{overlap:.0f} % runs the same street twice")
    sharp = _round(props.get("sharp_turns_per_km"))
    if sharp is not None and sharp > 2:
        checks.append("many sharp turns")
    narrowest = _round(props.get("narrowest_m"))
    wanted_width = float(request.get("min_path_width_m") or 0)
    if narrowest is not None and wanted_width and narrowest < wanted_width:
        checks.append("a path narrower than the runner asked for")
    elif narrowest is not None and narrowest < 1:
        checks.append("a single-track path somewhere")
    unpaved = _round(props.get("unpaved_pct"), 0) or 0
    if request.get("avoid_soft_surfaces") and unpaved >= 20:
        checks.append(f"{unpaved:.0f} % unpaved although the runner wants to avoid soft surfaces")
    stops = _round(props.get("expected_stop_s"), 0) or 0
    if stops >= 60:
        checks.append(f"about {stops:.0f} s of waiting at known lights and crossings")
    return checks


def runner_wishes(request: dict[str, Any]) -> dict[str, Any]:
    """The parts of the job request that say what the runner wants."""
    profiles = [p for p in request.get("profiles") or [] if p in PROFILE_MEANING]
    return {
        "min_km": request.get("min_km"),
        "max_km": request.get("max_km"),
        "profiles_asked": profiles,
        "profile_meaning": {p: PROFILE_MEANING[p] for p in profiles},
        "avoid_soft_surfaces": bool(request.get("avoid_soft_surfaces")),
        "min_path_width_m": request.get("min_path_width_m") or 0,
        "used_earlier_runs": bool(request.get("use_learning", True)),
    }


def _letters(count: int) -> list[str]:
    singles = list(ascii_uppercase)
    doubles = [a + b for a in ascii_uppercase for b in ascii_uppercase]
    return (singles + doubles)[:count]


def build_question(
    routes: list[dict[str, Any]], request: dict[str, Any]
) -> tuple[str, dict[str, str]]:
    """The user message and the letter -> route id map. Routes are GeoJSON route properties."""
    routes = routes[:MAX_ROUTES]
    letters = _letters(len(routes))
    by_letter = {letter: str(props["id"]) for letter, props in zip(letters, routes, strict=True)}
    question = {
        "runner": runner_wishes(request),
        "loops": [
            {"letter": letter, **route_facts(props), "checks": route_checks(props, request)}
            for letter, props in zip(letters, routes, strict=True)
        ],
    }
    return json.dumps(question, ensure_ascii=False, sort_keys=True), by_letter


def fingerprint(user: str) -> str:
    raw = json.dumps([REVIEW_VERSION, SYSTEM_PROMPT, user], ensure_ascii=False)
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()[:24]


def _text(value: Any, limit: int) -> str:
    text = " ".join(str(value or "").split())
    return text if len(text) <= limit else text[: limit - 1].rstrip() + "…"


def _points(values: Any) -> list[str]:
    if not isinstance(values, list):
        return []
    points = [_text(value, MAX_POINT_CHARS) for value in values]
    return [point for point in points if point][:MAX_POINTS]


def _score(value: Any) -> int | None:
    try:
        score = round(float(value))
    except (TypeError, ValueError):
        return None
    return min(10, max(1, score))


class ReviewError(Exception):
    """The answer of the model cannot be used."""


def parse_review(data: dict[str, Any], by_letter: dict[str, str]) -> dict[str, Any]:
    """The model's answer checked against the loops it was asked about."""
    verdicts: dict[str, dict[str, Any]] = {}
    for item in data.get("routes") or []:
        if not isinstance(item, dict):
            continue
        letter = str(item.get("letter") or "").strip().upper()
        score = _score(item.get("score"))
        if letter not in by_letter or letter in verdicts or score is None:
            continue
        verdicts[letter] = {
            "route_id": by_letter[letter],
            "score": score,
            "verdict": _text(item.get("verdict"), MAX_VERDICT_CHARS),
            "pros": _points(item.get("pros")),
            "cons": _points(item.get("cons")),
        }
    if not verdicts:
        raise ReviewError("Model neohodnotil žádnou trasu.")

    ranked = sorted(verdicts.values(), key=lambda verdict: -verdict["score"])
    best_letter = str(data.get("best") or "").strip().upper()
    best = verdicts[best_letter]["route_id"] if best_letter in verdicts else ranked[0]["route_id"]
    return {
        "summary": _text(data.get("summary"), MAX_SUMMARY_CHARS),
        "best_route_id": best,
        "routes": ranked,
    }


def load_review(job_dir: Path) -> dict[str, Any] | None:
    path = job_dir / REVIEW_FILE
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) and data.get("version") == REVIEW_VERSION else None


def _save_review(job_dir: Path, review: dict[str, Any]) -> None:
    path = job_dir / REVIEW_FILE
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(review, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(path)


class RouteReviewer:
    """Reviews the loops of a job through the AI gate, one question per set of loops."""

    def __init__(self, gate: Gate) -> None:
        self._gate = gate
        self._locks: dict[str, threading.Lock] = {}
        self._locks_guard = threading.Lock()

    def _lock(self, key: str) -> threading.Lock:
        with self._locks_guard:
            return self._locks.setdefault(key, threading.Lock())

    def review(
        self,
        job_dir: Path,
        routes: Iterable[dict[str, Any]],
        request: dict[str, Any],
        *,
        fresh: bool = False,
    ) -> dict[str, Any]:
        """The stored review when the loops are unchanged, otherwise a new one from the gate."""
        user, by_letter = build_question(list(routes), request)
        key = fingerprint(user)
        # Two clicks at once must not ask the gate twice.
        with self._lock(str(job_dir)):
            cached = load_review(job_dir)
            if cached is not None and cached.get("fingerprint") == key and not fresh:
                return {**cached, "cached": True}
            answer = self._ask(user, by_letter, previous=cached if fresh else None)
            review = {
                "version": REVIEW_VERSION,
                "fingerprint": key,
                "created_at": datetime.now(UTC).isoformat(timespec="seconds"),
                "model": answer.model,
                "provider": answer.provider,
                **parse_review(answer.data, by_letter),
            }
            _save_review(job_dir, review)
            return {**review, "cached": False}

    def _ask(
        self, user: str, by_letter: dict[str, str], previous: dict[str, Any] | None
    ) -> GateAnswer:
        # Asking again means the runner wants a second opinion: prefer another model.
        avoid = [previous["model"]] if previous and previous.get("model") else None

        def ask(quality: str) -> GateAnswer:
            return self._gate.ask(
                SYSTEM_PROMPT,
                user,
                _review_schema(list(by_letter)),
                deadline_s=BEST_DEADLINE_S if quality == "best" else DEADLINE_S,
                max_output_tokens=min(8192, 600 + 220 * len(by_letter)),
                temperature=0.2,
                quality=quality,
                background=False,
                avoid_models=avoid,
                prefer_other_provider=bool(avoid),
            )

        # Weighing many loops is where the strongest models earn their place; when all of them
        # are paused or overloaded (the gate then says 503, or 502 "failed"), any model of the
        # chain is still better than no review.
        try:
            return ask("best")
        except GateError as exc:
            if exc.kind in ("down", "too_large", "forbidden", "not_found"):
                raise
            return ask("any")

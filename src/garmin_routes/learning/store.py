"""SQLite store for analysed runs, their events and per-edge statistics."""

from __future__ import annotations

import json
import math
import sqlite3
import uuid
from collections.abc import Iterator, Sequence
from contextlib import contextmanager
from pathlib import Path
from typing import Any

from app_kit.clock import now_iso
from app_kit.db import sqlite_connect

from garmin_routes.learning.models import (
    MARK_KIND,
    MARK_LABELS,
    PERMANENCE,
    RELABELS,
    EdgeStat,
    Event,
)

# Each entry upgrades the schema by one version. Append new migrations, never edit old ones.
_MIGRATIONS: list[str] = [
    """
    CREATE TABLE runs (
        id TEXT PRIMARY KEY,
        created_at TEXT NOT NULL,
        filename TEXT NOT NULL,
        route_id TEXT,
        state TEXT NOT NULL,
        error TEXT,
        started_at TEXT,
        duration_s REAL,
        distance_km REAL,
        metrics_json TEXT,
        plan_geojson TEXT,
        actual_geojson TEXT,
        matched_geojson TEXT
    );
    CREATE TABLE events (
        id INTEGER PRIMARY KEY AUTOINCREMENT,
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        kind TEXT NOT NULL,
        lat REAL NOT NULL,
        lon REAL NOT NULL,
        u INTEGER,
        v INTEGER,
        way_id INTEGER,
        t_s REAL NOT NULL,
        magnitude REAL NOT NULL,
        context TEXT,
        extra_json TEXT NOT NULL DEFAULT '{}',
        confirmed INTEGER NOT NULL DEFAULT 0,
        label TEXT,
        permanence TEXT
    );
    CREATE INDEX events_run ON events(run_id);
    CREATE TABLE edge_stats (
        run_id TEXT NOT NULL REFERENCES runs(id) ON DELETE CASCADE,
        u INTEGER NOT NULL,
        v INTEGER NOT NULL,
        way_id INTEGER,
        n_points INTEGER NOT NULL,
        length_m REAL NOT NULL,
        time_s REAL NOT NULL,
        median_speed REAL
    );
    CREATE INDEX edge_stats_run ON edge_stats(run_id);
    CREATE INDEX edge_stats_edge ON edge_stats(u, v);
    """,
    """
    CREATE TABLE routes (
        route_id TEXT PRIMARY KEY,
        code TEXT NOT NULL UNIQUE,
        title TEXT NOT NULL,
        user_title TEXT,
        landmarks_json TEXT NOT NULL DEFAULT '[]',
        job_id TEXT NOT NULL,
        profile TEXT NOT NULL,
        length_km REAL NOT NULL,
        start_label TEXT,
        start_lat REAL,
        start_lon REAL,
        created_at TEXT NOT NULL,
        status TEXT NOT NULL DEFAULT 'proposed'
            CHECK (status IN ('proposed','chosen','ran','learned')),
        chosen_at TEXT,
        gpx_filename TEXT,
        geojson_path TEXT
    );
    CREATE INDEX routes_status ON routes(status);
    CREATE INDEX routes_job ON routes(job_id);
    """,
    """
    ALTER TABLE events ADD COLUMN disabled INTEGER NOT NULL DEFAULT 0;
    """,
    """
    ALTER TABLE runs ADD COLUMN rating INTEGER;
    """,
]

RATING_MIN, RATING_MAX = 1, 5


class RunNotFoundError(KeyError):
    """No run with this id."""


class RunAlreadyConfirmedError(ValueError):
    """This run already has a confirmed plan (or "no plan") and cannot be confirmed again."""


class EventNotFoundError(KeyError):
    """No event with this id in the run."""


class MarkError(ValueError):
    """A place cannot be marked on this run; the message is Czech and says why."""


CARRY_ANSWER_M = 30.0
MARK_SNAP_M = 40.0  # a mark must be this close to the run, so it lands on the right street


def _local_xy(lat0: float) -> tuple[float, float]:
    return 111_320.0 * math.cos(math.radians(lat0)), 110_540.0


def _point_to_segment(
    px: float, py: float, ax: float, ay: float, bx: float, by: float
) -> tuple[float, float, float]:
    """Distance from P to segment AB, and the nearest point on it."""
    dx, dy = bx - ax, by - ay
    length2 = dx * dx + dy * dy
    f = 0.0 if length2 == 0 else max(0.0, min(1.0, ((px - ax) * dx + (py - ay) * dy) / length2))
    nx_, ny_ = ax + f * dx, ay + f * dy
    return math.hypot(px - nx_, py - ny_), nx_, ny_


def snap_to_edges(
    lat: float, lon: float, edges: Sequence[Sequence[Any]]
) -> tuple[float, Sequence[Any], float, float] | None:
    """(distance_m, edge, lat, lon) of the nearest point on the run's edges, None without edges."""
    kx, ky = _local_xy(lat)
    best: tuple[float, Sequence[Any], float, float] | None = None
    for edge in edges:
        coords = edge[3]
        for (lon_a, lat_a), (lon_b, lat_b) in zip(coords, coords[1:], strict=False):
            dist, x, y = _point_to_segment(
                0.0,
                0.0,
                (lon_a - lon) * kx,
                (lat_a - lat) * ky,
                (lon_b - lon) * kx,
                (lat_b - lat) * ky,
            )
            if best is None or dist < best[0]:
                best = (dist, edge, lat + y / ky, lon + x / kx)
    return best


def _time_along(
    actual: dict[str, Any] | None, duration_s: float | None, lat: float, lon: float
) -> float:
    """Roughly when the runner passed a place: share of the recorded line times the duration."""
    coords = ((actual or {}).get("geometry") or {}).get("coordinates") or []
    if len(coords) < 2 or not duration_s:
        return 0.0
    kx, ky = _local_xy(lat)
    nearest = min(
        range(len(coords)),
        key=lambda i: math.hypot((coords[i][0] - lon) * kx, (coords[i][1] - lat) * ky),
    )
    return round(float(duration_s) * nearest / (len(coords) - 1), 1)


def _carry_answers(conn: sqlite3.Connection, run_id: str, answered: Sequence[sqlite3.Row]) -> None:
    """Give each old answer to the nearest new event of the same kind within CARRY_ANSWER_M.

    An event that is gone now (a false stop) takes an "it was fine" answer with it. An answer
    about the place itself (a crossing, a confusing junction, ...) is what the runner knows, so
    the old event stays with it, marked kept_from_earlier.
    """
    fresh = conn.execute(
        "SELECT id, kind, lat, lon, extra_json FROM events WHERE run_id=?", (run_id,)
    ).fetchall()
    taken: set[int] = set()
    for old in answered:
        best: tuple[float, sqlite3.Row] | None = None
        for new in fresh:
            if new["kind"] != old["kind"] or new["id"] in taken:
                continue
            kx = 111_320.0 * math.cos(math.radians(old["lat"]))
            dist = math.hypot((new["lon"] - old["lon"]) * kx, (new["lat"] - old["lat"]) * 110_540.0)
            if dist <= CARRY_ANSWER_M and (best is None or dist < best[0]):
                best = (dist, new)
        if best is None:
            if old["label"] not in (None, "ignore"):
                extra = json.loads(old["extra_json"] or "{}")
                if old["kind"] != MARK_KIND:  # a mark is the runner's own, never "from earlier"
                    extra["kept_from_earlier"] = True
                conn.execute(
                    "INSERT INTO events (run_id, kind, lat, lon, u, v, way_id, t_s, magnitude, "
                    "context, confirmed, label, permanence, disabled, extra_json) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (
                        run_id,
                        *(old[k] for k in ("kind", "lat", "lon", "u", "v", "way_id", "t_s")),
                        *(old[k] for k in ("magnitude", "context", "confirmed", "label")),
                        old["permanence"],
                        old["disabled"],
                        json.dumps(extra),
                    ),
                )
            continue
        new = best[1]
        taken.add(new["id"])
        extra = json.loads(new["extra_json"] or "{}")
        note = json.loads(old["extra_json"] or "{}").get("note")
        if note:
            extra["note"] = note
        conn.execute(
            "UPDATE events SET label=?, permanence=?, confirmed=?, disabled=?, extra_json=? "
            "WHERE id=?",
            (
                old["label"],
                old["permanence"],
                old["confirmed"],
                old["disabled"],
                json.dumps(extra),
                new["id"],
            ),
        )


class LearningStore:
    """Thread-safe by construction: every operation uses its own short-lived connection."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self._migrate()

    @contextmanager
    def _connect(self) -> Iterator[sqlite3.Connection]:
        # wal=False: the file keeps its journal mode, so one file is still the whole database.
        conn = sqlite_connect(
            self.path, wal=False, busy_timeout_ms=30_000, row_factory=sqlite3.Row
        )
        try:
            with conn:
                yield conn
        finally:
            conn.close()

    def _migrate(self) -> None:
        with self._connect() as conn:
            version = conn.execute("PRAGMA user_version").fetchone()[0]
            for target, script in enumerate(_MIGRATIONS, start=1):
                if target > version:
                    conn.executescript(script)
                    conn.execute(f"PRAGMA user_version = {target}")

    @property
    def schema_version(self) -> int:
        with self._connect() as conn:
            return int(conn.execute("PRAGMA user_version").fetchone()[0])

    def create_run(
        self,
        filename: str,
        route_id: str | None,
        run_id: str | None = None,
        state: str = "queued",
    ) -> str:
        run_id = run_id or uuid.uuid4().hex[:12]
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO runs (id, created_at, filename, route_id, state) VALUES (?,?,?,?,?)",
                (run_id, now_iso(), filename, route_id, state),
            )
        return run_id

    def confirm_run(self, run_id: str, route_id: str | None) -> str:
        """Attach `route_id` (or None for "no plan") to a pending run; return its filename.

        Raises RunNotFoundError if the run does not exist, and RunAlreadyConfirmedError if it
        was already confirmed (its state is no longer "pending_confirmation").
        """
        with self._connect() as conn:
            row = conn.execute(
                "SELECT filename, state FROM runs WHERE id=?", (run_id,)
            ).fetchone()
            if row is None:
                raise RunNotFoundError(run_id)
            if row["state"] != "pending_confirmation":
                raise RunAlreadyConfirmedError(run_id)
            conn.execute(
                "UPDATE runs SET route_id=?, state='queued' WHERE id=?", (route_id, run_id)
            )
            return row["filename"]

    def set_state(self, run_id: str, state: str, error: str | None = None) -> None:
        with self._connect() as conn:
            conn.execute("UPDATE runs SET state=?, error=? WHERE id=?", (state, error, run_id))

    def save_analysis(
        self,
        run_id: str,
        *,
        started_at: str,
        metrics: dict[str, Any],
        events: Sequence[Event],
        edge_stats: Sequence[EdgeStat],
        plan_geojson: dict[str, Any] | None,
        actual_geojson: dict[str, Any],
        matched_geojson: dict[str, Any],
    ) -> None:
        with self._connect() as conn:
            if conn.execute("SELECT 1 FROM runs WHERE id=?", (run_id,)).fetchone() is None:
                raise RunNotFoundError(run_id)
            # A re-analysis keeps the runner's answers: they move to the new event of the same
            # kind at the same place (see _carry_answers).
            answered = conn.execute(
                "SELECT * FROM events "
                "WHERE run_id=? AND (confirmed=1 OR disabled=1 OR label IS NOT NULL)",
                (run_id,),
            ).fetchall()
            conn.execute("DELETE FROM events WHERE run_id=?", (run_id,))
            conn.execute("DELETE FROM edge_stats WHERE run_id=?", (run_id,))
            conn.execute(
                "UPDATE runs SET state='done', error=NULL, started_at=?, duration_s=?, "
                "distance_km=?, metrics_json=?, plan_geojson=?, actual_geojson=?, "
                "matched_geojson=? WHERE id=?",
                (
                    started_at,
                    metrics.get("duration_s"),
                    metrics.get("distance_km"),
                    json.dumps(metrics),
                    None if plan_geojson is None else json.dumps(plan_geojson),
                    json.dumps(actual_geojson),
                    json.dumps(matched_geojson),
                    run_id,
                ),
            )
            conn.executemany(
                "INSERT INTO events (run_id, kind, lat, lon, u, v, way_id, t_s, magnitude, "
                "context, extra_json) VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                [
                    (
                        run_id,
                        e.kind,
                        e.lat,
                        e.lon,
                        e.u,
                        e.v,
                        e.way_id,
                        e.t_s,
                        e.magnitude,
                        e.context,
                        json.dumps(e.extra),
                    )
                    for e in events
                ],
            )
            if answered:
                _carry_answers(conn, run_id, answered)
            conn.executemany(
                "INSERT INTO edge_stats (run_id, u, v, way_id, n_points, length_m, time_s, "
                "median_speed) VALUES (?,?,?,?,?,?,?,?)",
                [
                    (run_id, s.u, s.v, s.way_id, s.n_points, s.length_m, s.time_s, s.median_speed)
                    for s in edge_stats
                ],
            )

    def list_runs(self) -> list[dict[str, Any]]:
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT r.id, r.created_at, r.filename, r.route_id, r.state, r.error, "
                "r.started_at, r.duration_s, r.distance_km, r.rating, "
                "(SELECT COUNT(*) FROM events e WHERE e.run_id = r.id) AS events_count "
                "FROM runs r ORDER BY r.created_at DESC, r.rowid DESC"
            ).fetchall()
        return [dict(r) for r in rows]

    def get_run(self, run_id: str) -> dict[str, Any]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM runs WHERE id=?", (run_id,)).fetchone()
            if row is None:
                raise RunNotFoundError(run_id)
            events = conn.execute(
                "SELECT * FROM events WHERE run_id=? ORDER BY t_s, id", (run_id,)
            ).fetchall()
        run = dict(row)
        renamed = {
            "metrics_json": "metrics",
            "plan_geojson": "plan",
            "actual_geojson": "actual",
            "matched_geojson": "matched",
        }
        for column, name in renamed.items():
            raw = run.pop(column)
            run[name] = None if raw is None else json.loads(raw)
        # The edges behind the matched line are for marking places, not for the web page.
        matched = run.get("matched")
        edges = matched.get("properties", {}).get("edges") if isinstance(matched, dict) else None
        # A failed re-analysis keeps the old line, but marks are taken only on a finished run.
        run["can_mark"] = bool(edges) and run.get("state") == "done"
        if edges:
            matched["properties"].pop("edges")
        run["events"] = [
            {**dict(e), "extra": json.loads(e["extra_json"]), "confirmed": bool(e["confirmed"])}
            for e in events
        ]
        for event in run["events"]:
            event.pop("extra_json")
        return run

    def learned_events(self, include_disabled: bool = False) -> list[dict[str, Any]]:
        """Every event of a finished run, with its run id and the run's date (for decay).

        Events the user switched off are left out unless include_disabled is set, so the
        planner ignores them while the "Co se naučilo" page can still show them.
        """
        condition = "" if include_disabled else " AND e.disabled = 0"
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT e.*, r.created_at AS run_created_at FROM events e "
                f"JOIN runs r ON r.id = e.run_id WHERE r.state = 'done'{condition} "
                "ORDER BY r.created_at, e.id"
            ).fetchall()
        events: list[dict[str, Any]] = []
        for row in rows:
            event = dict(row)
            event["extra"] = json.loads(event.pop("extra_json") or "{}")
            event["confirmed"] = bool(event["confirmed"])
            events.append(event)
        return events

    def set_rating(self, run_id: str, rating: int | None) -> None:
        """The runner's stars for a run (1-5), or None to take them back."""
        if rating is not None and not RATING_MIN <= rating <= RATING_MAX:
            raise ValueError(f"Hodnocení musí být {RATING_MIN} až {RATING_MAX} hvězdiček.")
        with self._connect() as conn:
            cur = conn.execute("UPDATE runs SET rating=? WHERE id=?", (rating, run_id))
            if cur.rowcount == 0:
                raise RunNotFoundError(run_id)

    def rated_edges(self) -> list[dict[str, Any]]:
        """Every edge of every finished, rated run, with the run's stars and age."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT r.id AS run_id, r.rating, r.created_at AS run_created_at, e.u, e.v "
                "FROM runs r JOIN edge_stats e ON e.run_id = r.id "
                "WHERE r.rating IS NOT NULL AND r.state = 'done'"
            ).fetchall()
        return [dict(r) for r in rows]

    def count_rated_runs(self) -> dict[int, int]:
        """How many finished runs have each number of stars."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT rating, COUNT(*) AS n FROM runs "
                "WHERE rating IS NOT NULL AND state = 'done' GROUP BY rating"
            ).fetchall()
        return {int(r["rating"]): int(r["n"]) for r in rows}

    def count_done_runs(self) -> int:
        """How many runs were analysed and finished (the ones the app can learn from)."""
        with self._connect() as conn:
            return int(conn.execute("SELECT COUNT(*) FROM runs WHERE state = 'done'").fetchone()[0])

    def set_events_disabled(self, event_ids: Sequence[int], disabled: bool) -> int:
        """Switch learned events off (ignored by the planner) or on again; returns the count."""
        if not event_ids:
            return 0
        placeholders = ",".join("?" for _ in event_ids)
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE events SET disabled = ? WHERE id IN ({placeholders})",
                (int(disabled), *event_ids),
            )
            return int(cur.rowcount)

    def delete_events(self, event_ids: Sequence[int]) -> int:
        """Delete learned events for good; returns how many were removed."""
        if not event_ids:
            return 0
        placeholders = ",".join("?" for _ in event_ids)
        with self._connect() as conn:
            cur = conn.execute(f"DELETE FROM events WHERE id IN ({placeholders})", tuple(event_ids))
            return int(cur.rowcount)

    def edge_pass_counts(self) -> dict[tuple[int, int], int]:
        """How many runs passed each directed edge, from the per-run edge statistics."""
        with self._connect() as conn:
            rows = conn.execute(
                "SELECT u, v, COUNT(DISTINCT run_id) AS runs FROM edge_stats GROUP BY u, v"
            ).fetchall()
        return {(int(row["u"]), int(row["v"])): int(row["runs"]) for row in rows}

    def update_event(
        self,
        run_id: str,
        event_id: int,
        *,
        label: str | None = None,
        permanence: str | None = None,
        confirmed: bool | None = None,
        note: str | None = None,
    ) -> None:
        if label is not None and label not in RELABELS:
            raise ValueError(f"Neznámý štítek: {label}")
        if permanence is not None and permanence not in PERMANENCE:
            raise ValueError(f"Neznámá trvalost: {permanence}")
        sets: list[str] = []
        args: list[Any] = []
        if label is not None:
            sets.append("label=?")
            args.append(label)
        if permanence is not None:
            sets.append("permanence=?")
            args.append(permanence)
        if confirmed is None and (label is not None or permanence is not None):
            confirmed = True  # relabelling an event is a confirmation
        if confirmed is not None:
            sets.append("confirmed=?")
            args.append(int(confirmed))
        if note is not None:
            cleaned = note.strip()[:200]
            if cleaned:
                sets.append("extra_json=json_set(COALESCE(extra_json,'{}'),'$.note',?)")
                args.append(cleaned)
            else:
                sets.append("extra_json=json_remove(COALESCE(extra_json,'{}'),'$.note')")
        if not sets:
            return
        with self._connect() as conn:
            cur = conn.execute(
                f"UPDATE events SET {', '.join(sets)} WHERE id=? AND run_id=?",
                (*args, event_id, run_id),
            )
            if cur.rowcount == 0:
                raise EventNotFoundError(event_id)

    def add_mark(self, run_id: str, lat: float, lon: float, label: str) -> int:
        """The runner marks a place of the run as liked or unpleasant; returns the event id.

        The mark snaps to the nearest edge the run went along and teaches the planner like a
        confirmed answer about that edge.
        """
        if label not in MARK_LABELS:
            raise ValueError(f"Neznámá značka: {label}")
        with self._connect() as conn:
            row = conn.execute(
                "SELECT state, duration_s, actual_geojson, matched_geojson FROM runs WHERE id=?",
                (run_id,),
            ).fetchone()
            if row is None:
                raise RunNotFoundError(run_id)
            matched = json.loads(row["matched_geojson"]) if row["matched_geojson"] else {}
            edges = (matched.get("properties") or {}).get("edges")
            if row["state"] != "done":
                edges = None
            if not edges:
                raise MarkError(
                    "Tenhle běh je rozebraný starší verzí aplikace. Přepočítej záznam a pak "
                    "místa označíš."
                )
            snapped = snap_to_edges(lat, lon, edges)
            if snapped is None or snapped[0] > MARK_SNAP_M:
                raise MarkError(f"Klikni blíž ke své trase (nejvýš {MARK_SNAP_M:.0f} m od ní).")
            _, edge, snap_lat, snap_lon = snapped
            actual = json.loads(row["actual_geojson"]) if row["actual_geojson"] else None
            cur = conn.execute(
                "INSERT INTO events (run_id, kind, lat, lon, u, v, way_id, t_s, magnitude, "
                "confirmed, label, permanence, extra_json) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (
                    run_id,
                    MARK_KIND,
                    round(snap_lat, 6),
                    round(snap_lon, 6),
                    edge[0],
                    edge[1],
                    edge[2],
                    _time_along(actual, row["duration_s"], snap_lat, snap_lon),
                    0.0,
                    1,
                    label,
                    "permanent",
                    "{}",
                ),
            )
            return int(cur.lastrowid or 0)

    def delete_mark(self, run_id: str, event_id: int) -> None:
        """Remove a place the runner marked; detected events cannot be removed this way."""
        with self._connect() as conn:
            cur = conn.execute(
                "DELETE FROM events WHERE id=? AND run_id=? AND kind=?",
                (event_id, run_id, MARK_KIND),
            )
            if cur.rowcount == 0:
                raise EventNotFoundError(event_id)

    def delete_run(self, run_id: str) -> None:
        with self._connect() as conn:
            cur = conn.execute("DELETE FROM runs WHERE id=?", (run_id,))
            if cur.rowcount == 0:
                raise RunNotFoundError(run_id)

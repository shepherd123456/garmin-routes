"""Read what the runner said about places: answers and own notes from learning.sqlite.

Run it with `uv run python -m garmin_routes.tools.notes`. The database is opened read-only, so
this can never change what the app has learned.
"""

from __future__ import annotations

import argparse
import csv
import json
import sqlite3
import sys
from collections.abc import Sequence
from pathlib import Path
from typing import Any

from garmin_routes.api.settings import Settings

LABEL_NAMES = {
    "traffic_light": "semafor/přechod",
    "level_crossing": "železniční přejezd",
    "confusing_junction": "nejasná křižovatka",
    "blocked": "neprůchodné",
    "unpleasant": "nepříjemný povrch",
    "liked": "líbilo se",
    "ignore": "ignorovat",
}
COLUMNS = ("id", "run", "kind", "seconds", "label", "permanence", "note", "where")

_QUERY = """
SELECT e.id, e.kind, e.magnitude, e.label, e.permanence, e.confirmed, e.lat, e.lon,
       e.t_s, e.extra_json, r.filename, COALESCE(r.started_at, r.created_at) AS run_day
FROM events e JOIN runs r ON r.id = e.run_id
{where}
ORDER BY run_day DESC, e.magnitude DESC
"""


def open_readonly(path: Path) -> sqlite3.Connection:
    if not path.is_file():
        raise FileNotFoundError(f"Databáze neexistuje: {path}")
    conn = sqlite3.connect(f"{path.resolve().as_uri()}?mode=ro", uri=True)
    conn.row_factory = sqlite3.Row
    return conn


def fetch_places(
    conn: sqlite3.Connection, *, only_notes: bool = False, only_answered: bool = False
) -> list[dict[str, Any]]:
    """Events with the runner's answer, newest run first, longest stops first."""
    clauses = []
    if only_answered:
        clauses.append("e.confirmed = 1")
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    places = []
    for row in conn.execute(_QUERY.format(where=where)):
        extra = json.loads(row["extra_json"] or "{}")
        note = extra.get("note")
        if only_notes and not note:
            continue
        places.append(
            {
                "id": row["id"],
                "run": f"{str(row['run_day'])[:10]} {row['filename']}",
                "kind": row["kind"],
                "seconds": round(float(row["magnitude"])) if row["kind"] == "stop" else None,
                "label": LABEL_NAMES.get(row["label"], row["label"]) if row["label"] else "",
                "permanence": row["permanence"] or "",
                "note": note or "",
                "where": f"https://www.openstreetmap.org/?mlat={row['lat']:.6f}"
                f"&mlon={row['lon']:.6f}#map=18/{row['lat']:.6f}/{row['lon']:.6f}",
            }
        )
    return places


def format_table(places: Sequence[dict[str, Any]]) -> str:
    if not places:
        return "Zatím tu nic není."
    lines = []
    for place in places:
        head = f"#{place['id']}  {place['run']}  {place['kind']}"
        if place["seconds"] is not None:
            head += f" {place['seconds']} s"
        answer = place["label"] or "bez odpovědi"
        if place["permanence"]:
            answer += f" ({place['permanence']})"
        lines.append(head)
        lines.append(f"    odpověď: {answer}")
        if place["note"]:
            lines.append(f"    poznámka: {place['note']}")
        lines.append(f"    mapa: {place['where']}")
    return "\n".join(lines)


def write_csv(places: Sequence[dict[str, Any]], path: Path) -> None:
    with path.open("w", newline="", encoding="utf-8-sig") as handle:  # utf-8-sig: Excel
        writer = csv.DictWriter(handle, fieldnames=COLUMNS)
        writer.writeheader()
        writer.writerows(places)


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Co jsi řekl o místech na svých bězích.")
    parser.add_argument("--db", type=Path, help="cesta k learning.sqlite (výchozí: datová složka)")
    parser.add_argument("--notes", action="store_true", help="jen místa s vlastní poznámkou")
    parser.add_argument("--answered", action="store_true", help="jen místa, na která jsi odpověděl")
    parser.add_argument("--csv", type=Path, help="uložit do CSV (otevře se v Excelu)")
    args = parser.parse_args(argv)

    db_path = args.db or Settings().learning_db_path
    try:
        places = fetch_places(
            open_readonly(db_path), only_notes=args.notes, only_answered=args.answered
        )
    except (FileNotFoundError, sqlite3.Error) as exc:
        print(f"{exc}", file=sys.stderr)
        return 1
    print(f"Databáze: {db_path}")
    if args.csv:
        write_csv(places, args.csv)
        print(f"Uloženo {len(places)} míst do {args.csv}")
    else:
        print(format_table(places))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

"""Persistent registry of generated routes: naming, status lifecycle, user titles."""
from __future__ import annotations

import json
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from garmin_routes.learning.store import LearningStore

STATUSES: tuple[str, ...] = ("proposed", "chosen", "ran", "learned")
_ORDER: dict[str, int] = {status: idx for idx, status in enumerate(STATUSES)}
USER_TITLE_LIMIT = 80
# A job made in public mode carries this file: its routes are a stranger's, never the owner's.
PUBLIC_MARKER = "public"


class RouteNotFoundError(KeyError):
    """No route with this id in the registry."""


class InvalidStatusError(ValueError):
    """The given status is not one of the known route statuses."""


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


@dataclass
class RegisteredRoute:
    """A route as stored in the registry, with its computed display title."""

    route_id: str
    code: str
    title: str
    user_title: str | None
    display_title: str
    landmarks: list[str]
    job_id: str
    profile: str
    length_km: float
    start_label: str | None
    start_lat: float | None
    start_lon: float | None
    created_at: str
    status: str
    chosen_at: str | None
    gpx_filename: str | None
    geojson_path: str | None


def _row_to_route(row: Any) -> RegisteredRoute:
    landmarks = json.loads(row["landmarks_json"] or "[]")
    user_title = row["user_title"]
    display_title = user_title if user_title else row["title"]
    return RegisteredRoute(
        route_id=row["route_id"],
        code=row["code"],
        title=row["title"],
        user_title=user_title,
        display_title=display_title,
        landmarks=landmarks,
        job_id=row["job_id"],
        profile=row["profile"],
        length_km=row["length_km"],
        start_label=row["start_label"],
        start_lat=row["start_lat"],
        start_lon=row["start_lon"],
        created_at=row["created_at"],
        status=row["status"],
        chosen_at=row["chosen_at"],
        gpx_filename=row["gpx_filename"],
        geojson_path=row["geojson_path"],
    )


class RouteRegistry:
    """Wraps a LearningStore's `routes` table with naming/status business logic."""

    def __init__(self, store: LearningStore) -> None:
        self._store = store

    def code_taken(self, code: str) -> bool:
        with self._store._connect() as conn:  # noqa: SLF001
            row = conn.execute("SELECT 1 FROM routes WHERE code = ?", (code,)).fetchone()
        return row is not None

    def add_route(
        self,
        *,
        route_id: str,
        code: str,
        title: str,
        landmarks: Sequence[str],
        job_id: str,
        profile: str,
        length_km: float,
        start_label: str | None = None,
        start_lat: float | None = None,
        start_lon: float | None = None,
        gpx_filename: str | None = None,
        geojson_path: str | None = None,
        created_at: str | None = None,
    ) -> bool:
        """Insert a new route; returns False if route_id already exists (no-op, idempotent)."""
        with self._store._connect() as conn:  # noqa: SLF001
            cur = conn.execute(
                """
                INSERT OR IGNORE INTO routes (
                    route_id, code, title, landmarks_json, job_id, profile, length_km,
                    start_label, start_lat, start_lon, created_at, status,
                    gpx_filename, geojson_path
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, 'proposed', ?, ?)
                """,
                (
                    route_id,
                    code,
                    title,
                    json.dumps(list(landmarks)),
                    job_id,
                    profile,
                    length_km,
                    start_label,
                    start_lat,
                    start_lon,
                    created_at or _now(),
                    gpx_filename,
                    geojson_path,
                ),
            )
            return cur.rowcount > 0

    def list_routes(self, statuses: Iterable[str] | None = None) -> list[RegisteredRoute]:
        if statuses is not None:
            statuses = list(statuses)
            for status in statuses:
                if status not in _ORDER:
                    raise InvalidStatusError(status)
        with self._store._connect() as conn:  # noqa: SLF001
            if statuses:
                placeholders = ",".join("?" for _ in statuses)
                rows = conn.execute(
                    f"SELECT * FROM routes WHERE status IN ({placeholders}) "
                    "ORDER BY created_at DESC",
                    tuple(statuses),
                ).fetchall()
            else:
                rows = conn.execute("SELECT * FROM routes ORDER BY created_at DESC").fetchall()
        return [_row_to_route(row) for row in rows]

    def get_route(self, route_id: str) -> RegisteredRoute:
        with self._store._connect() as conn:  # noqa: SLF001
            row = conn.execute(
                "SELECT * FROM routes WHERE route_id = ?", (route_id,)
            ).fetchone()
        if row is None:
            raise RouteNotFoundError(route_id)
        return _row_to_route(row)

    def set_user_title(self, route_id: str, user_title: str | None) -> RegisteredRoute:
        cleaned = (user_title or "").strip() or None
        if cleaned is not None and len(cleaned) > USER_TITLE_LIMIT:
            cleaned = cleaned[:USER_TITLE_LIMIT].rstrip()
        with self._store._connect() as conn:  # noqa: SLF001
            cur = conn.execute(
                "UPDATE routes SET user_title = ? WHERE route_id = ?", (cleaned, route_id)
            )
            if cur.rowcount == 0:
                raise RouteNotFoundError(route_id)
        return self.get_route(route_id)

    def set_status(self, route_id: str, new_status: str) -> RegisteredRoute:
        if new_status not in _ORDER:
            raise InvalidStatusError(new_status)
        route = self.get_route(route_id)
        if _ORDER[new_status] < _ORDER[route.status]:
            # Never move backward; treat as a no-op success.
            return route
        with self._store._connect() as conn:  # noqa: SLF001
            if new_status == "chosen" and route.status != "chosen":
                conn.execute(
                    "UPDATE routes SET status = ?, chosen_at = ? WHERE route_id = ?",
                    (new_status, _now(), route_id),
                )
            else:
                conn.execute(
                    "UPDATE routes SET status = ? WHERE route_id = ?", (new_status, route_id)
                )
        return self.get_route(route_id)

    def kept_job_ids(self) -> set[str]:
        """Jobs a route was chosen, run or learned from: their plans must outlive cleanup."""
        with self._store._connect() as conn:  # noqa: SLF001
            rows = conn.execute(
                "SELECT DISTINCT job_id FROM routes WHERE status != 'proposed'"
            ).fetchall()
        return {str(row["job_id"]) for row in rows if row["job_id"]}

    def choose(self, route_id: str) -> RegisteredRoute:
        """Move a route from proposed to chosen; idempotent, never downgrades a later status."""
        route = self.get_route(route_id)
        if route.status == "proposed":
            return self.set_status(route_id, "chosen")
        return route

    def sync_from_jobs(self, jobs_dir: Path) -> int:
        """Lazily migrate pre-registry job routes.geojson files into the registry.

        Returns the number of routes newly added.
        """
        from garmin_routes.api.schemas import RouteFeature, RoutesGeoJson, StartFeature
        from garmin_routes.naming import build_naming

        if not jobs_dir.is_dir():
            return 0
        with self._store._connect() as conn:  # noqa: SLF001
            rows = conn.execute("SELECT DISTINCT job_id FROM routes").fetchall()
        known = {str(row["job_id"]) for row in rows}
        added = 0
        for job_dir in sorted(jobs_dir.iterdir()):
            # Jobs already in the registry are not parsed again; public jobs belong to strangers.
            if not job_dir.is_dir() or job_dir.name in known or (job_dir / PUBLIC_MARKER).exists():
                continue
            geojson_path = job_dir / "routes.geojson"
            if not geojson_path.is_file():
                continue
            try:
                geojson = RoutesGeoJson.model_validate_json(
                    geojson_path.read_text(encoding="utf-8")
                )
            except Exception:  # noqa: BLE001
                continue
            start_label, start_lat, start_lon = None, None, None
            for feature in geojson.features:
                if isinstance(feature, StartFeature):
                    start_label = feature.properties.label
                    start_lon, start_lat = feature.geometry.coordinates
                    break
            used: set[str] = set()

            def taken(code: str, _used: set[str] = used) -> bool:
                return code in _used or self.code_taken(code)

            for feature in geojson.features:
                if not isinstance(feature, RouteFeature):
                    continue
                props = feature.properties
                route_id = props.id
                try:
                    self.get_route(route_id)
                    continue  # already synced
                except RouteNotFoundError:
                    pass
                if props.code:
                    code, title, landmarks, gpx_filename = (
                        props.code,
                        props.title or props.code,
                        props.landmarks or [],
                        props.gpx_filename,
                    )
                else:
                    index = int(route_id.rsplit("-", 1)[-1]) if "-" in route_id else 1
                    naming = build_naming(
                        job_dir.name, index, props.length_km, [], start_label or "Start", taken
                    )
                    code, title, landmarks, gpx_filename = (
                        naming.code,
                        naming.title,
                        naming.landmarks,
                        naming.gpx_filename,
                    )
                used.add(code)
                if self.add_route(
                    route_id=route_id,
                    code=code,
                    title=title,
                    landmarks=landmarks,
                    job_id=job_dir.name,
                    profile=props.profile,
                    length_km=props.length_km,
                    start_label=start_label,
                    start_lat=start_lat,
                    start_lon=start_lon,
                    gpx_filename=gpx_filename,
                    geojson_path=str(geojson_path),
                ):
                    added += 1
        return added

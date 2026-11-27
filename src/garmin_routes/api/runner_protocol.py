"""Protocol definitions for job execution and geocoding."""
from __future__ import annotations

from pathlib import Path
from typing import Protocol

from garmin_routes.api.schemas import JobCreateRequest
from garmin_routes.geocoding import GeocodingResult
from garmin_routes.learning.advisor import PlaceFacts, Suggestion


class JobRunner(Protocol):
    """Submits background route generation jobs for a persisted job directory."""

    def submit(self, job_id: str, request: JobCreateRequest, job_dir: Path) -> None:
        """Schedule execution for `job_id` using `request` and `job_dir`."""


class RunAnalysisRunner(Protocol):
    """Schedules the analysis of an uploaded run."""

    def submit_analysis(
        self, run_id: str, run_dir: Path, filename: str, route_id: str | None
    ) -> None:
        """Schedule the analysis of run `run_id` whose files live in `run_dir`."""


class DataBuildRunner(Protocol):
    """Schedules background country tile-cache builds."""

    def submit_data_build(
        self,
        country: str,
        region_path: str,
        approx_size: str,
    ) -> bool:
        """Schedule a country tile build if one is not already active; return True if started."""

    def is_building(self, country: str) -> bool:
        """Return True when a tile build for `country` is currently queued or running."""


class NoteAdvisorProtocol(Protocol):
    """Suggests how to file a runner's own note about a place."""

    def suggest(self, note: str, facts: PlaceFacts) -> Suggestion:
        """Return a suggestion, or raise AdvisorError."""


class GeocoderProtocol(Protocol):
    """Minimal geocoder interface used by the geocode router."""

    def search(self, query: str, limit: int = 5) -> list[GeocodingResult]:
        """Return up to `limit` matching candidates."""

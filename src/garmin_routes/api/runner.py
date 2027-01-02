"""ProcessPoolExecutor-backed job and country tile-cache build runner."""
from __future__ import annotations

import logging
import multiprocessing
import threading
from collections.abc import Callable
from concurrent.futures import BrokenExecutor, Executor, Future, ProcessPoolExecutor
from pathlib import Path
from typing import Any

from app_kit.console import utf8_console

from garmin_routes.api.locks import resolve_country_region
from garmin_routes.api.schemas import JobCreateRequest, JobStatus
from garmin_routes.api.settings import Settings
from garmin_routes.api.storage import (
    BUILD_INTERRUPTED,
    cleanup_old_jobs,
    read_status,
    write_status,
    write_tile_status,
)
from garmin_routes.api.worker import (
    run_analysis_task,
    run_data_build_task,
    run_job_task,
    warm_worker,
)
from garmin_routes.extract import OsmTileStore
from garmin_routes.learning.registry import RouteRegistry
from garmin_routes.learning.store import LearningStore

logger = logging.getLogger(__name__)

_JOBS, _BUILDS = "job", "map build"


def _default_process_executor() -> ProcessPoolExecutor:
    return ProcessPoolExecutor(
        max_workers=1,
        mp_context=multiprocessing.get_context("spawn"),
        # The worker's own console: a redirected Windows one (cp1250) cannot print the progress
        # spinner of a map build and would fail the job with UnicodeEncodeError.
        initializer=utf8_console,
    )


def cleanup_expired_jobs(settings: Settings) -> list[str]:
    """Delete old jobs, but never one a route was chosen from (its runs need the plan).

    When the registry cannot be read, nothing is deleted: a lost plan cannot be rebuilt.
    """
    keep: set[str] = set()
    if settings.learning_db_path.is_file():
        try:
            keep = RouteRegistry(LearningStore(settings.learning_db_path)).kept_job_ids()
        except Exception:  # noqa: BLE001 - keeping everything is the safe answer
            logger.warning("Route registry unreadable; old jobs are kept this time", exc_info=True)
            return []
    return cleanup_old_jobs(
        settings.jobs_dir, max_age_days=settings.job_retention_days, keep=keep
    )


class ProcessJobRunner:
    """Executes route jobs and tile builds sequentially in a spawned worker process."""

    def __init__(
        self,
        settings: Settings,
        executor_factory: Callable[[], Executor] | None = None,
        job_task_fn: Callable[..., Any] = run_job_task,
        data_task_fn: Callable[..., Any] = run_data_build_task,
        analysis_task_fn: Callable[..., Any] = run_analysis_task,
    ) -> None:
        self._settings = settings
        self._executor_factory = executor_factory or _default_process_executor
        self._job_task_fn = job_task_fn
        self._data_task_fn = data_task_fn
        self._analysis_task_fn = analysis_task_fn
        # Country map builds run beside the jobs, never in front of them: a pool of their own.
        self._executors: dict[str, Executor] = {}
        # Only the real server (api/main.py) switches this on: a build downloads a country.
        self.auto_build = False
        self._lock = threading.Lock()
        self._active_countries: set[str] = set()

    def _get_executor(self, pool: str) -> Executor:
        with self._lock:
            if pool not in self._executors:
                self._executors[pool] = self._executor_factory()
            return self._executors[pool]

    def _submit(self, pool: str, fn: Callable[..., Any], *args: Any) -> Future[Any]:
        """Submit to the pool; a pool broken by a crashed worker is replaced once."""
        try:
            return self._get_executor(pool).submit(fn, *args)
        except BrokenExecutor:
            logger.warning("The %s pool was broken (a worker crashed); starting a new one", pool)
            with self._lock:
                broken = self._executors.pop(pool, None)
            if broken is not None:
                broken.shutdown(wait=False, cancel_futures=True)
            return self._get_executor(pool).submit(fn, *args)

    def warm(self) -> None:
        """Start the worker process now, so the first job does not wait for it (~20 s)."""
        try:
            self._submit(_JOBS, warm_worker)
        except Exception:  # noqa: BLE001 - only a head start
            logger.warning("Could not warm the worker process", exc_info=True)

    def _build_country_in_background(self, country_code: str | None) -> None:
        """Start the country's map build when it has none, so the next job finds it ready."""
        if not country_code or not self.auto_build:
            return
        try:
            slug, region_path, approx_size = resolve_country_region(country_code)
            tile_dir = self._settings.tiles_dir / slug
            store = OsmTileStore(data_dir=self._settings.data_dir)
            if (tile_dir / "manifest.json").is_file() and not store.is_outdated(tile_dir):
                return
            self.submit_data_build(slug, region_path, approx_size)
        except Exception:  # noqa: BLE001 - the job itself must not fail on this
            logger.warning("Could not start the map build for %s", country_code, exc_info=True)

    def submit(self, job_id: str, request: JobCreateRequest, job_dir: Path) -> None:
        """Clean up expired jobs and schedule `job_id` on the worker pool."""
        cleanup_expired_jobs(self._settings)
        self._build_country_in_background(request.start.country_code)
        try:
            future = self._submit(
                _JOBS,
                self._job_task_fn,
                job_id,
                request.model_dump(),
                str(job_dir),
                str(self._settings.data_dir),
                self._settings.public_mode,
            )
        except Exception as exc:
            # Never leave a job "queued" for ever when it could not even be scheduled.
            self._fail(job_dir, exc)
            raise
        future.add_done_callback(lambda fut: self._on_job_done(job_id, job_dir, fut))

    def _on_job_done(self, job_id: str, job_dir: Path, future: Future[Any]) -> None:
        exc = future.exception()
        if exc is None:
            return
        logger.error("Worker process crashed for job %s: %s", job_id, exc)
        try:
            current = read_status(job_dir)
            if current.state in ("done", "error"):
                return
        except Exception:  # noqa: BLE001
            pass
        self._fail(job_dir, exc)

    @staticmethod
    def _fail(job_dir: Path, exc: BaseException) -> None:
        write_status(
            job_dir,
            JobStatus(
                state="error",
                phase="error",
                progress=0.0,
                message="Trasy se nepodařilo vytvořit",
                # A killed worker breaks its pool; the library says so in English only.
                error=(
                    "Výpočet se přerušil, pracovní proces skončil. Spusť hledání tras znovu."
                    if isinstance(exc, BrokenExecutor)
                    else str(exc)
                ),
            ),
        )

    def submit_analysis(
        self, run_id: str, run_dir: Path, filename: str, route_id: str | None
    ) -> None:
        """Schedule the analysis of an uploaded run on the worker pool."""
        future = self._submit(
            _JOBS,
            self._analysis_task_fn,
            run_id,
            str(run_dir),
            str(self._settings.data_dir),
            filename,
            route_id,
        )
        future.add_done_callback(lambda fut: self._on_analysis_done(run_id, run_dir, fut))

    def _on_analysis_done(self, run_id: str, run_dir: Path, future: Future[Any]) -> None:
        exc = future.exception()
        if exc is None:
            return
        logger.error("Worker process crashed for run %s: %s", run_id, exc)
        message = "Analýza záznamu selhala (pracovní proces skončil chybou)."
        try:
            LearningStore(self._settings.learning_db_path).set_state(run_id, "error", message)
            write_status(
                run_dir,
                JobStatus(
                    state="error", phase="error", progress=0.0, message=message, error=str(exc)
                ),
            )
        except Exception:  # noqa: BLE001
            logger.warning("Could not record the failure of run %s", run_id, exc_info=True)

    def is_building(self, country: str) -> bool:
        """Return True if a country tile build is currently queued or running."""
        with self._lock:
            return country in self._active_countries

    def submit_data_build(
        self,
        country: str,
        region_path: str,
        approx_size: str,
    ) -> bool:
        """Schedule a country tile build if not already active; return True if started."""
        with self._lock:
            if country in self._active_countries:
                return False
            self._active_countries.add(country)

        try:
            write_tile_status(
                self._settings.tiles_dir,
                country,
                "building",
                f"Mapa {region_path} čeká na stavbu (asi 20 minut, jen jednou)…",
            )
            future = self._submit(
                _BUILDS,
                self._data_task_fn,
                country,
                region_path,
                approx_size,
                str(self._settings.data_dir),
                str(self._settings.tiles_dir),
            )
            future.add_done_callback(lambda fut: self._on_data_build_done(country, fut))
            return True
        except Exception:
            with self._lock:
                self._active_countries.discard(country)
            raise

    def _on_data_build_done(self, country: str, future: Future[Any]) -> None:
        with self._lock:
            self._active_countries.discard(country)
        exc = future.exception()
        if exc is not None:
            logger.error("Tile build worker crashed for %s: %s", country, exc)
            # A killed worker breaks its pool; the library's English text says nothing to the user.
            message = BUILD_INTERRUPTED if isinstance(exc, BrokenExecutor) else str(exc)
            write_tile_status(self._settings.tiles_dir, country, "error", message)

    def shutdown(self, wait: bool = False) -> None:
        """Shut down the underlying worker pool if it was started."""
        with self._lock:
            executors = list(self._executors.values())
            self._executors = {}
        for executor in executors:
            executor.shutdown(wait=wait)

"""Application settings loaded via pydantic-settings."""
from __future__ import annotations

from pathlib import Path

from platformdirs import user_data_dir
from pydantic import Field
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_data_dir() -> Path:
    return Path(user_data_dir("garmin-routes"))


class Settings(BaseSettings):
    """Runtime configuration for the garmin-routes web API."""

    model_config = SettingsConfigDict(
        env_prefix="GARMIN_ROUTES_",
        env_file=".env",
        extra="ignore",
    )

    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = Field(default_factory=_default_data_dir)
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    sse_poll_interval_s: float = Field(default=0.5, gt=0.0)
    geocode_min_interval_s: float = Field(default=1.0, ge=0.0)
    job_retention_days: int = Field(default=7, ge=1)
    web_dist_dir: Path | None = None

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def tiles_dir(self) -> Path:
        return self.data_dir / "tiles"

    def resolve_web_dist_dir(self) -> Path | None:
        """Return the built frontend directory if configured or present in the repo."""
        if self.web_dist_dir is not None:
            return self.web_dist_dir if self.web_dist_dir.is_dir() else None
        repo_dist = Path(__file__).resolve().parents[3] / "web" / "dist"
        return repo_dist if repo_dist.is_dir() else None

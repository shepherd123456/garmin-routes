"""Application settings loaded via pydantic-settings."""
from __future__ import annotations

from pathlib import Path

from platformdirs import user_data_dir
from pydantic import AliasChoices, Field, model_validator
from pydantic_settings import BaseSettings, SettingsConfigDict


def _default_data_dir() -> Path:
    return Path(user_data_dir("garmin-routes"))


class Settings(BaseSettings):
    """Runtime configuration for the garmin-routes web API."""

    model_config = SettingsConfigDict(
        env_prefix="GARMIN_ROUTES_",
        env_file=".env",
        extra="ignore",
        populate_by_name=True,
    )

    host: str = "127.0.0.1"
    port: int = 8000
    data_dir: Path = Field(default_factory=_default_data_dir)
    cors_origins: list[str] = Field(default_factory=lambda: ["http://localhost:5173"])
    sse_poll_interval_s: float = Field(default=0.5, gt=0.0)
    geocode_min_interval_s: float = Field(default=1.0, ge=0.0)
    job_retention_days: int = Field(default=7, ge=1)
    web_dist_dir: Path | None = None
    # Public mode (GARMIN_PUBLIC=1) switches off everything that touches personal run data.
    public: bool = Field(
        default=False,
        validation_alias=AliasChoices("GARMIN_PUBLIC", "GARMIN_ROUTES_PUBLIC"),
    )
    # Public mode is behind HTTP Basic auth; the password has no default on purpose.
    public_user: str = Field(
        default="runner",
        validation_alias=AliasChoices("GARMIN_PUBLIC_USER", "GARMIN_ROUTES_PUBLIC_USER"),
    )
    public_password: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GARMIN_PUBLIC_PASSWORD", "GARMIN_ROUTES_PUBLIC_PASSWORD"),
    )
    # Contact address for the User-Agent that Nominatim's usage policy asks for.
    contact: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GARMIN_CONTACT", "GARMIN_ROUTES_CONTACT"),
    )

    # Optional language model that suggests how to file a runner's own note. Gemini by default
    # (GEMINI_API_KEY); any OpenAI-compatible endpoint works. Off in public mode.
    llm_api_key: str | None = Field(
        default=None,
        validation_alias=AliasChoices(
            "GARMIN_LLM_API_KEY", "GEMINI_API_KEY", "GARMIN_ROUTES_LLM_API_KEY"
        ),
    )
    llm_base_url: str = Field(
        default="https://generativelanguage.googleapis.com/v1beta/openai/",
        validation_alias=AliasChoices("GARMIN_LLM_BASE_URL", "GARMIN_ROUTES_LLM_BASE_URL"),
    )
    llm_model: str = Field(
        default="gemini-3.8-flash",
        validation_alias=AliasChoices("GARMIN_LLM_MODEL", "GARMIN_ROUTES_LLM_MODEL"),
    )

    @model_validator(mode="after")
    def _require_a_password_in_public_mode(self) -> Settings:
        if self.public and (self.public_password is None or len(self.public_password) < 8):
            raise ValueError(
                "Veřejný režim (GARMIN_PUBLIC=1) vyžaduje heslo v GARMIN_PUBLIC_PASSWORD "
                "o délce aspoň 8 znaků."
            )
        return self

    @property
    def jobs_dir(self) -> Path:
        return self.data_dir / "jobs"

    @property
    def runs_dir(self) -> Path:
        return self.data_dir / "runs"

    @property
    def learning_db_path(self) -> Path:
        return self.data_dir / "learning.sqlite"

    @property
    def tiles_dir(self) -> Path:
        return self.data_dir / "tiles"

    def resolve_web_dist_dir(self) -> Path | None:
        """Return the built frontend directory if configured or present in the repo."""
        if self.web_dist_dir is not None:
            return self.web_dist_dir if self.web_dist_dir.is_dir() else None
        repo_dist = Path(__file__).resolve().parents[3] / "web" / "dist"
        return repo_dist if repo_dist.is_dir() else None

"""Application settings loaded via pydantic-settings."""
from __future__ import annotations

from pathlib import Path

from platformdirs import user_data_dir
from pydantic import AliasChoices, Field, SecretStr, model_validator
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
    # Default 8004; the AI gateway (ai_gate) listens on 8000.
    port: int = 8004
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

    # Host names the local app answers to. A page on another site that points its own domain at
    # 127.0.0.1 (DNS rebinding) sends its own Host and gets 400 instead of the runner's data.
    # The bound host is added on its own; ["*"] turns the check off. Public mode has no check
    # (the tunnel's name is not known here; the password protects it).
    allowed_hosts: list[str] = Field(default_factory=lambda: ["127.0.0.1", "localhost"])

    # Optional key for the CARTO basemap (free for non-commercial use, e-mail only, no card:
    # https://carto.com/basemaps/apikey/). Without it the CARTO layer is simply not offered.
    carto_key: SecretStr | None = None

    # Language models are reached only through the local AI gate (ai_gate), which holds the keys,
    # the model chain and the spending for every program on this computer. Empty URL = no AI.
    ai_gate_url: str = Field(
        default="http://127.0.0.1:8000",
        validation_alias=AliasChoices("GARMIN_ROUTES_AI_GATE_URL", "GARMIN_AI_GATE_URL"),
    )
    # Only needed when the gate is not on this computer.
    ai_gate_token: str | None = Field(
        default=None,
        validation_alias=AliasChoices("GARMIN_ROUTES_AI_GATE_TOKEN", "GARMIN_AI_GATE_TOKEN"),
    )
    # Notes about places stay on this computer: only the gate's local model (Ollama) reads them.
    ai_notes_local: bool = Field(
        default=False,
        validation_alias=AliasChoices("GARMIN_ROUTES_AI_NOTES_LOCAL", "GARMIN_AI_NOTES_LOCAL"),
    )
    # Paid models only when the user says so; the gate's cap on paid AI still applies.
    ai_allow_paid: bool = Field(
        default=False,
        validation_alias=AliasChoices("GARMIN_ROUTES_AI_ALLOW_PAID", "GARMIN_AI_ALLOW_PAID"),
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

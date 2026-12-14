"""The only way garmin-routes reaches a language model: the local AI gate (ai_gate).

The gate holds the keys, the model chain, the spending and the cap on paid AI for every program on
this computer. This module just asks it questions: ``POST /api/ai/complete-json`` with a JSON
schema, and reads ``GET /api/ai/health`` and ``GET /api/ai/economy`` to tell the user what is
available and what was spent. Rules for clients are in ai_gate's ``docs/AI_ECONOMY.md``.
"""

from __future__ import annotations

import ipaddress
import logging
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import urlsplit

import requests

logger = logging.getLogger(__name__)

CLIENT = "garmin-routes"
DEFAULT_URL = "http://127.0.0.1:8000"
MAX_WAIT_S = 1800.0
# Extra HTTP time over the gate's own deadline, so the gate can answer with its own error.
HTTP_SLACK_S = 20.0
PROBE_TIMEOUT_S = 2.0

GATE_DOWN_MESSAGE = (
    "AI brána neběží. Spusť ji ve vedlejším okně: cd ..\\ai_gate; uv run ai-gate serve"
)


class GateError(Exception):
    """The gate gave no usable answer. ``message`` is Czech and safe to show to the user."""

    def __init__(
        self,
        message: str,
        *,
        kind: str | None = None,
        reason: str | None = None,
        retry_after_s: float | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.reason = reason
        self.retry_after_s = retry_after_s


class GateUnavailable(GateError):
    """Temporary: the gate is down, every model is paused or busy, or nobody met the deadline."""


class GateFailed(GateError):
    """The question itself did not work (too large, bad answers, refused)."""


class NotLocalError(ValueError):
    """The gate URL points away from this computer and no token was given."""


@dataclass(frozen=True, slots=True)
class GateAnswer:
    data: dict[str, Any]
    model: str
    provider: str
    notes: list[str] = field(default_factory=list)


def _is_loopback(url: str) -> bool:
    host = urlsplit(url).hostname or ""
    if host == "localhost":
        return True
    try:
        return ipaddress.ip_address(host).is_loopback
    except ValueError:
        return False


def _retry_after(detail: dict[str, Any], response: Any) -> float | None:
    value = detail.get("retry_after_s")
    if value is None:
        value = (getattr(response, "headers", None) or {}).get("Retry-After")
    try:
        return max(0.0, float(value)) if value is not None else None
    except (TypeError, ValueError):
        return None


def _wait_text(seconds: float | None) -> str:
    if seconds is None:
        return "Zkus to později."
    if seconds < 90:
        return f"Zkus to za {max(1, round(seconds))} s."
    return f"Zkus to za {round(seconds / 60)} min."


class Gate:
    """A small synchronous client for the AI gate."""

    def __init__(
        self,
        url: str = DEFAULT_URL,
        *,
        token: str | None = None,
        allow_paid: bool = False,
        session: Any = None,
    ) -> None:
        self.url = url.rstrip("/")
        if not token and not _is_loopback(self.url):
            # Questions may carry personal notes; without a token they stay on this computer.
            raise NotLocalError(
                "Adresa AI brány musí být na tomto počítači (127.0.0.1), "
                "jinak je potřeba token GARMIN_ROUTES_AI_GATE_TOKEN."
            )
        self._token = token
        self.allow_paid = allow_paid
        self._session = session or requests.Session()
        if session is None:
            # A system proxy must never see the questions.
            self._session.trust_env = False

    def _headers(self) -> dict[str, str]:
        return {"Authorization": f"Bearer {self._token}"} if self._token else {}

    def ask(
        self,
        system: str,
        user: str,
        schema: dict[str, Any],
        *,
        deadline_s: float = 60.0,
        max_output_tokens: int | None = None,
        temperature: float | None = None,
        quality: str = "any",
        background: bool = False,
        wait_s: float = 0.0,
        avoid_models: list[str] | None = None,
        prefer_other_provider: bool = False,
    ) -> GateAnswer:
        """Ask one question and return the JSON answer, or raise GateUnavailable / GateFailed."""
        wait_s = min(max(0.0, wait_s), MAX_WAIT_S)
        body: dict[str, Any] = {
            "system": system,
            "user": user,
            "schema": schema,
            "client": CLIENT,
            "deadline_s": deadline_s,
            "background": background,
        }
        if max_output_tokens:
            body["max_output_tokens"] = max_output_tokens
        if temperature is not None:
            body["temperature"] = temperature
        if quality != "any":
            body["quality"] = quality
        if wait_s:
            body["wait_s"] = wait_s
        if avoid_models:
            body["avoid_models"] = avoid_models
        if prefer_other_provider:
            body["prefer_other_provider"] = True
        if self.allow_paid:
            # Only when the user switched it on (GARMIN_ROUTES_AI_ALLOW_PAID); never a default.
            body["allow_paid"] = True

        try:
            response = self._session.post(
                f"{self.url}/api/ai/complete-json",
                json=body,
                headers=self._headers(),
                timeout=(5.0, deadline_s + wait_s + HTTP_SLACK_S),
            )
        except requests.RequestException as exc:
            logger.warning("AI gate request failed: %s", type(exc).__name__)
            raise GateUnavailable(GATE_DOWN_MESSAGE, kind="down") from exc

        status = response.status_code
        try:
            payload = response.json()
        except ValueError:
            payload = {}
        if status == 200 and isinstance(payload, dict) and isinstance(payload.get("data"), dict):
            model = str(payload.get("model") or "")
            provider = str(payload.get("provider") or model.split("/", 1)[0])
            notes = [str(note) for note in payload.get("notes") or []]
            return GateAnswer(data=payload["data"], model=model, provider=provider, notes=notes)
        raise self._error(status, payload, response)

    @staticmethod
    def _error(status: int, payload: Any, response: Any) -> GateError:
        detail = payload.get("detail") if isinstance(payload, dict) else None
        if not isinstance(detail, dict):
            detail = {"message": detail} if isinstance(detail, str) else {}
        kind = detail.get("kind")
        reason = detail.get("reason")
        logger.warning("AI gate answered %s (kind=%s, reason=%s)", status, kind, reason)
        if status == 503:
            retry = _retry_after(detail, response)
            if reason == "no_model":
                text = "AI brána nemá žádný model, který by směl odpovědět (chybí klíč?)."
            else:
                text = f"Všechny modely jsou teď vytížené. {_wait_text(retry)}"
            return GateUnavailable(text, kind=kind, reason=reason, retry_after_s=retry)
        if status == 502 and kind == "timeout":
            return GateUnavailable(
                "Žádný model neodpověděl včas. Zkus to znovu.", kind=kind, reason=reason
            )
        if status == 413:
            return GateFailed("Dotaz je na modely moc velký.", kind=kind or "too_large")
        if status in (401, 403):
            return GateFailed("AI brána dotaz odmítla (token?).", kind=kind or "forbidden")
        if status == 404:
            return GateFailed("Na této adrese AI brána není.", kind=kind or "not_found")
        return GateFailed("Modely nedaly použitelnou odpověď.", kind=kind or "failed")

    def _get(self, path: str, params: dict[str, Any] | None = None) -> dict[str, Any] | None:
        try:
            response = self._session.get(
                f"{self.url}{path}",
                params=params,
                headers=self._headers(),
                timeout=PROBE_TIMEOUT_S,
            )
            if response.status_code != 200:
                return None
            data = response.json()
        except (requests.RequestException, ValueError):
            return None
        return data if isinstance(data, dict) else None

    def health(self) -> dict[str, Any] | None:
        """The gate's ``/api/ai/health``, or None when it does not answer. Never raises."""
        return self._get("/api/ai/health")

    def economy(self, days: int = 7) -> dict[str, Any] | None:
        """This program's spending from ``/api/ai/economy``, or None. Never raises."""
        return self._get("/api/ai/economy", {"days": days, "client": CLIENT})


@dataclass(frozen=True, slots=True)
class Spending:
    calls: int = 0
    paid_calls: int = 0
    tokens_in: int = 0
    tokens_out: int = 0
    cost_usd: float = 0.0


def _client_row(day: dict[str, Any]) -> dict[str, Any] | None:
    for row in day.get("clients") or []:
        if isinstance(row, dict) and row.get("client") == CLIENT:
            return row
    return None


def _spending(rows: list[dict[str, Any]]) -> Spending:
    def total(key: str) -> float:
        return sum(float(row.get(key) or 0) for row in rows)

    return Spending(
        calls=int(total("calls")),
        paid_calls=int(total("paid_calls")),
        tokens_in=int(total("tokens_in")),
        tokens_out=int(total("tokens_out")),
        cost_usd=round(total("cost_usd"), 4),
    )


def summarize_economy(economy: dict[str, Any] | None, today: str) -> tuple[Spending, Spending]:
    """(today, all days returned) for this program from a ``/api/ai/economy`` answer."""
    if not economy:
        return Spending(), Spending()
    days = [day for day in economy.get("days") or [] if isinstance(day, dict)]
    rows_today = [row for day in days if day.get("day") == today if (row := _client_row(day))]
    rows_all = [row for day in days if (row := _client_row(day))]
    return _spending(rows_today), _spending(rows_all)


def available_models(health: dict[str, Any] | None) -> int:
    """How many models of the gate's chain can answer right now."""
    if not health:
        return 0
    chain = health.get("chain") or []
    return sum(
        1
        for item in chain
        if isinstance(item, dict) and item.get("available") and not item.get("paused_until")
    )

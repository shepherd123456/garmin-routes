"""Pure ASGI middleware for public mode: HTTP Basic auth, failure throttle, security headers."""

from __future__ import annotations

import base64
import binascii
import json
import logging
import secrets

from starlette.types import ASGIApp, Message, Receive, Scope, Send

from garmin_routes.api.public import (
    MSG_TOO_MANY_LOGINS,
    SlidingWindowLimiter,
    client_ip,
)

logger = logging.getLogger(__name__)

REALM = "garmin-routes"
OPEN_PATHS = frozenset({"/api/health"})
MAX_FAILURES_PER_MINUTE = 10

SECURITY_HEADERS = (
    (b"x-content-type-options", b"nosniff"),
    (b"referrer-policy", b"strict-origin-when-cross-origin"),
    (b"x-frame-options", b"DENY"),
)


def _headers(scope: Scope) -> dict[str, str]:
    return {k.decode("latin-1").lower(): v.decode("latin-1") for k, v in scope["headers"]}


def _peer(scope: Scope) -> str | None:
    client = scope.get("client")
    return client[0] if client else None


def parse_basic(header: str | None) -> tuple[str, str] | None:
    """The (user, password) pair of an Authorization: Basic header, or None if malformed."""
    if not header:
        return None
    scheme, _, value = header.partition(" ")
    if scheme.lower() != "basic" or not value.strip():
        return None
    try:
        decoded = base64.b64decode(value.strip(), validate=True).decode("utf-8")
    except (binascii.Error, UnicodeDecodeError, ValueError):
        return None
    user, sep, password = decoded.partition(":")
    return (user, password) if sep else None


async def _json_response(
    send: Send, status: int, detail: str, extra: list[tuple[bytes, bytes]] | None = None
) -> None:
    body = json.dumps({"detail": detail}, ensure_ascii=False).encode("utf-8")
    headers = [
        (b"content-type", b"application/json; charset=utf-8"),
        (b"content-length", str(len(body)).encode()),
        *(extra or []),
    ]
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class BasicAuthMiddleware:
    """Every HTTP request needs the shared credentials, static files, SSE and downloads too."""

    def __init__(self, app: ASGIApp, username: str, password: str) -> None:
        self.app = app
        self._user = username.encode("utf-8")
        self._password = password.encode("utf-8")
        self._failures = SlidingWindowLimiter(MAX_FAILURES_PER_MINUTE)

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http" or scope["path"] in OPEN_PATHS or scope["method"] == "OPTIONS":
            await self.app(scope, receive, send)
            return

        headers = _headers(scope)
        ip = client_ip(headers, _peer(scope), public=True)
        if self._failures.is_blocked(ip):
            await _json_response(send, 429, MSG_TOO_MANY_LOGINS, [(b"retry-after", b"60")])
            return

        credentials = parse_basic(headers.get("authorization"))
        if credentials is not None and self._matches(*credentials):
            await self.app(scope, receive, send)
            return

        self._failures.allow(ip)
        if credentials is not None:
            # The user name is logged to spot guessing, the password never is.
            logger.warning("Failed login for user %r from %s", credentials[0][:40], ip)
        else:
            logger.info("Request without credentials from %s", ip)
        challenge = f'Basic realm="{REALM}", charset="UTF-8"'.encode()
        await _json_response(
            send, 401, "Je potřeba se přihlásit.", [(b"www-authenticate", challenge)]
        )

    def _matches(self, user: str, password: str) -> bool:
        # Both comparisons always run, so timing does not say which one was wrong.
        user_ok = secrets.compare_digest(user.encode("utf-8"), self._user)
        password_ok = secrets.compare_digest(password.encode("utf-8"), self._password)
        return user_ok and password_ok


class SecurityHeadersMiddleware:
    """Adds the fixed security headers to every HTTP response, including auth failures."""

    def __init__(self, app: ASGIApp) -> None:
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return

        async def send_with_headers(message: Message) -> None:
            if message["type"] == "http.response.start":
                existing = {k.lower() for k, _ in message.get("headers", [])}
                extra = [h for h in SECURITY_HEADERS if h[0] not in existing]
                message = {**message, "headers": [*message.get("headers", []), *extra]}
            await send(message)

        await self.app(scope, receive, send_with_headers)

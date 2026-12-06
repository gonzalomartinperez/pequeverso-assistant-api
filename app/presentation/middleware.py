"""Apply request context, body limits, and origin checks at the ASGI boundary.

Use streaming-safe middleware for request logging and state-changing request checks.
"""

from __future__ import annotations

import json
import logging
import re
import secrets
import time
from typing import TYPE_CHECKING

from app.domain.errors import RETRYABLE, FailureCode

if TYPE_CHECKING:
    from collections.abc import Iterable

    from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("app.request")

_REQUEST_ID = re.compile(r"^[A-Za-z0-9-]{8,64}$")
UNSAFE_METHODS = frozenset({"POST", "PUT", "PATCH", "DELETE"})
_MESSAGES = {
    FailureCode.INVALID_REQUEST: "The request is invalid.",
    FailureCode.ORIGIN_DENIED: "Origin not allowed.",
    FailureCode.CSRF_FAILED: "Missing or invalid CSRF token.",
    FailureCode.SESSION_EXPIRED: "No active session; open a new one.",
    FailureCode.RATE_LIMITED: "Too many requests; try again later.",
    FailureCode.BUSY: "The assistant is busy; retry shortly.",
    FailureCode.RUN_IN_PROGRESS: "Another answer is still being generated for this session.",
    FailureCode.IDEMPOTENCY_CONFLICT: "This Idempotency-Key was already used for a different or failed request.",
    FailureCode.RUN_NOT_FOUND: "No active run with this id in this session.",
    FailureCode.BUDGET_EXHAUSTED: "The assistant reached its usage budget for now.",
    FailureCode.ASSISTANT_DISABLED: "The assistant is disabled.",
    FailureCode.CATALOG_UNAVAILABLE: "Catalog data is unavailable.",
    FailureCode.PROVIDER_UNAVAILABLE: "The answer service is unavailable.",
    FailureCode.GENERATION_FAILED: "The answer could not be generated.",
    FailureCode.TIMEOUT: "The answer took too long.",
    FailureCode.DEPENDENCY_UNAVAILABLE: "A dependency is unavailable.",
}
STATUS = {
    FailureCode.INVALID_REQUEST: 422,
    FailureCode.ORIGIN_DENIED: 403,
    FailureCode.CSRF_FAILED: 403,
    FailureCode.SESSION_EXPIRED: 401,
    FailureCode.RATE_LIMITED: 429,
    FailureCode.BUSY: 503,
    FailureCode.RUN_IN_PROGRESS: 409,
    FailureCode.IDEMPOTENCY_CONFLICT: 409,
    FailureCode.RUN_NOT_FOUND: 404,
    FailureCode.BUDGET_EXHAUSTED: 503,
    FailureCode.ASSISTANT_DISABLED: 503,
    FailureCode.CATALOG_UNAVAILABLE: 503,
    FailureCode.PROVIDER_UNAVAILABLE: 503,
    FailureCode.GENERATION_FAILED: 502,
    FailureCode.TIMEOUT: 504,
    FailureCode.DEPENDENCY_UNAVAILABLE: 503,
}
RETRY_AFTER = {
    FailureCode.BUSY: "5",
    FailureCode.RATE_LIMITED: "600",
    FailureCode.BUDGET_EXHAUSTED: "3600",
}


PROBLEM_MEDIA_TYPE = "application/problem+json"
# Fixed English title per code (RFC 9457 `title`): never request-specific. ADR-0013.
TITLES = {
    "invalid_request": "Invalid request",
    "origin_denied": "Origin not allowed",
    "csrf_failed": "CSRF validation failed",
    "session_expired": "Session missing or expired",
    "rate_limited": "Too many requests",
    "busy": "Assistant busy",
    "run_in_progress": "Run in progress",
    "idempotency_conflict": "Idempotency conflict",
    "run_not_found": "Run not found",
    "budget_exhausted": "Usage budget exhausted",
    "assistant_disabled": "Assistant disabled",
    "catalog_unavailable": "Catalog unavailable",
    "provider_unavailable": "Answer service unavailable",
    "generation_failed": "Generation failed",
    "timeout": "Timeout",
    "dependency_unavailable": "Dependency unavailable",
    "not_found": "Not found",
}


def error_payload(code: FailureCode, request_id: str) -> dict[str, object]:
    """Build the public error envelope with the request ID and retryability."""
    return {
        "error": {
            "code": code.value,
            "message": _MESSAGES[code],
            "retryable": code in RETRYABLE,
            "request_id": request_id,
        }
    }


def problem_payload(
    code: str, status: int, message: str, retryable: bool, request_id: str
) -> dict[str, object]:
    """Build the RFC 9457 problem details body (ADR-0013 mapping)."""
    return {
        "type": f"urn:pequeverso:error:{code}",
        "title": TITLES[code],
        "status": status,
        "detail": message,
        "instance": f"urn:request:{request_id}",
        "code": code,
        "retryable": retryable,
    }


_QVALUE = re.compile(r"^(?:0(?:\.\d{0,3})?|1(?:\.0{0,3})?)$")


def wants_problem(scope: Scope) -> bool:
    """Opt in only when `Accept` lists problem+json with a higher weight than `application/json`.

    `*/*`, `application/*` and an absent header keep the v1 envelope, and so does a tie, so
    clients that list both types keep the old envelope. Repeated Accept lines are joined
    (RFC 9110 section 5.3). Weights must match the RFC 9110 qvalue grammar; anything else counts
    as zero and never opts in.
    """
    raw = b",".join(value for name, value in scope["headers"] if name == b"accept")
    weights: dict[str, float] = {}
    # Plain comma/semicolon splitting ignores quoted strings; a misparse can only lower a weight.
    for part in raw.decode("latin-1").split(","):
        media, *params = (item.strip() for item in part.split(";"))
        weight = 1.0
        for param in params:
            key, _, value = param.partition("=")
            if key.strip().lower() == "q":
                value = value.strip()
                weight = float(value) if _QVALUE.fullmatch(value) else 0.0
        weights[media.lower()] = max(weights.get(media.lower(), 0.0), weight)
    return weights.get(PROBLEM_MEDIA_TYPE, 0.0) > weights.get("application/json", 0.0)


def render_error(
    scope: Scope,
    code: str,
    status: int,
    message: str,
    retryable: bool,
    retry_after: str | None = None,
) -> tuple[int, dict[str, str], dict[str, object], str]:
    """Render one public error: status, headers, payload and media type, negotiated once."""
    request_id = request_id_of(scope)
    if wants_problem(scope):
        payload = problem_payload(code, status, message, retryable, request_id)
        media = PROBLEM_MEDIA_TYPE
    else:
        payload = {
            "error": {
                "code": code,
                "message": message,
                "retryable": retryable,
                "request_id": request_id,
            }
        }
        media = "application/json"
    headers = {"Vary": "Accept"}
    if retry_after is not None:
        headers["Retry-After"] = retry_after
    return status, headers, payload, media


def render_failure(
    scope: Scope, code: FailureCode
) -> tuple[int, dict[str, str], dict[str, object], str]:
    """Render a `FailureCode` with its mapped status, message and retry delay."""
    return render_error(
        scope, code.value, STATUS[code], _MESSAGES[code], code in RETRYABLE, RETRY_AFTER.get(code)
    )


def request_id_of(scope: Scope) -> str:
    """Read the request ID from the ASGI state or return the fallback value."""
    return str(scope.get("state", {}).get("request_id", "unknown"))


async def send_error(scope: Scope, send: Send, code: FailureCode) -> None:
    """Send a JSON error with the mapped status and any retry delay."""
    status, extra, payload, media = render_failure(scope, code)
    body = json.dumps(payload).encode()
    headers = [(b"content-type", media.encode()), (b"content-length", str(len(body)).encode())]
    headers.extend((name.lower().encode(), value.encode()) for name, value in extra.items())
    await send({"type": "http.response.start", "status": status, "headers": headers})
    await send({"type": "http.response.body", "body": body})


class RequestContextMiddleware:
    """Attach a request ID and baseline security headers to each HTTP response.

    Log request metadata, including the route template, status, and duration. Omit path
    parameters, query strings, request bodies, cookies, and client addresses.
    """

    def __init__(self, app: ASGIApp) -> None:
        """Wrap the application to add request context."""
        self.app = app

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Assign a request ID, add response security headers, and log request metadata."""
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        incoming = dict(scope["headers"]).get(b"x-request-id", b"").decode("latin-1")
        generated = not _REQUEST_ID.fullmatch(incoming)
        request_id = secrets.token_hex(8) if generated else incoming
        scope.setdefault("state", {})["request_id"] = request_id
        started = time.monotonic()
        status = 500

        async def send_with_headers(message: Message) -> None:
            nonlocal status
            if message["type"] == "http.response.start":
                status = message["status"]
                headers = list(message.get("headers", []))
                names = {name.lower() for name, _ in headers}
                headers.append((b"x-request-id", request_id.encode()))
                headers.append((b"x-content-type-options", b"nosniff"))
                headers.append((b"referrer-policy", b"no-referrer"))
                headers.append((b"cross-origin-resource-policy", b"same-site"))
                if b"cache-control" not in names:
                    headers.append((b"cache-control", b"no-store"))
                message["headers"] = headers
            await send(message)

        try:
            await self.app(scope, receive, send_with_headers)
        finally:
            route = scope.get("route")
            entry: dict[str, object] = {
                "operation": "request",
                "method": scope["method"],
                "route": getattr(route, "path", "unmatched"),
                "status": status,
                "duration_ms": round((time.monotonic() - started) * 1000),
            }
            # Only a server-generated id is logged: a client-supplied one is echoed but could
            # carry a session id or key, so it never reaches the logs (docs/explanation/security.md).
            if generated:
                entry["request_id"] = request_id
            log.info(json.dumps(entry))


class BodyLimitMiddleware:
    """Buffers request bodies up to `max_bytes`, whatever Content-Length claims."""

    def __init__(self, app: ASGIApp, max_bytes: int) -> None:
        """Wrap the application with a byte limit for request bodies."""
        self.app = app
        self.max_bytes = max_bytes

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Bound and replay mutation request bodies before calling the application."""
        if scope["type"] != "http" or scope["method"] not in UNSAFE_METHODS:
            await self.app(scope, receive, send)
            return
        chunks: list[bytes] = []
        size = 0
        while True:
            message = await receive()
            if message["type"] == "http.disconnect":
                return
            chunk = message.get("body", b"")
            size += len(chunk)
            if size > self.max_bytes:
                await send_error(scope, send, FailureCode.INVALID_REQUEST)
                return
            chunks.append(chunk)
            if not message.get("more_body", False):
                break
        body = b"".join(chunks)
        replayed = False

        async def replay() -> Message:
            nonlocal replayed
            if not replayed:
                replayed = True
                return {"type": "http.request", "body": body, "more_body": False}
            return await receive()

        await self.app(scope, replay, send)


class OriginMiddleware:
    """Require an allowlisted browser origin for state-changing API requests.

    Apply this check alongside the session CSRF token check.
    """

    def __init__(self, app: ASGIApp, allowed_origins: Iterable[str], prefix: str = "/api/") -> None:
        """Wrap the application with an origin allowlist for the configured path prefix."""
        self.app = app
        self.allowed = frozenset(allowed_origins)
        self.prefix = prefix

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Reject mutation requests under the configured prefix from disallowed origins."""
        if (
            scope["type"] == "http"
            and scope["method"] in UNSAFE_METHODS
            and scope["path"].startswith(self.prefix)
        ):
            origin = dict(scope["headers"]).get(b"origin", b"").decode("latin-1")
            if origin not in self.allowed:
                await send_error(scope, send, FailureCode.ORIGIN_DENIED)
                return
        await self.app(scope, receive, send)

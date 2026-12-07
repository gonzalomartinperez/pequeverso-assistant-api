"""Serve the v1 assistant API and internal health probes.

Public routes include the /api prefix so the proxy forwards them unchanged. Health probes
are unprefixed and internal.
"""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import ipaddress
import json
import re
from dataclasses import dataclass
from functools import partial
from typing import TYPE_CHECKING, Annotated, Literal, NotRequired, TypedDict

from fastapi import APIRouter, Depends, FastAPI, Header, Request, Response
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.application.blocks import message_blocks
from app.application.starters import starters
from app.domain.conversation import Session
from app.domain.errors import FailureCode, RejectedError
from app.domain.language import Language
from app.presentation.middleware import render_error, render_failure
from app.presentation.schemas import (
    AvailabilityOut,
    CapabilitiesOut,
    ErrorOut,
    LimitsOut,
    MessageIn,
    MessageOut,
    SessionIn,
    SessionOut,
)
from app.presentation.streaming import (
    SSE_HEADERS,
    ClosingStreamingResponse,
    ResponseCleanups,
    sse_body,
)

if TYPE_CHECKING:
    from collections.abc import Awaitable, Callable

    from app.application.catalog import CatalogService
    from app.application.chat import ChatService
    from app.application.flags import Flags
    from app.application.ports import Clock
    from app.application.sessions import SessionService

_IDEMPOTENCY_KEY = re.compile(r"^[A-Za-z0-9_-]{8,128}$")
_COOKIE_SECRET = re.compile(r"^[A-Za-z0-9_-]{1,128}$")
_UNAVAILABLE = {
    FailureCode.ASSISTANT_DISABLED,
    FailureCode.CATALOG_UNAVAILABLE,
    FailureCode.BUDGET_EXHAUSTED,
}


@dataclass(frozen=True, slots=True)
class CookiePolicy:
    """Configure the session cookie name, lifetime, and security attributes."""

    name: str
    secure: bool
    samesite: Literal["lax", "strict"]
    max_age_seconds: int


@dataclass(frozen=True, slots=True)
class HttpSettings:
    """Configure HTTP request handling, stream timing, limits, and probe metadata."""

    cookie: CookiePolicy
    trusted_proxies: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]
    client_hash_key: bytes
    heartbeat_seconds: float
    max_message_chars: int
    messages_per_day: int
    # Deploy contract (ecosystem 8.5, ADR-0019): build revision and the schema level it ships.
    version: str = "unknown"
    schema_version: str = "unknown"
    official_help: bool = False


@dataclass(frozen=True, slots=True)
class Services:
    """Provide application services and runtime dependencies to HTTP handlers."""

    sessions: SessionService
    chat: ChatService
    flags: Flags
    catalog: CatalogService
    clock: Clock
    settings: HttpSettings
    ready: Callable[[], Awaitable[bool]]
    cleanups: ResponseCleanups


def services(request: Request) -> Services:
    """Retrieve the service bundle from the application state."""
    value: Services = request.app.state.services
    return value


ServicesDep = Annotated[Services, Depends(services)]


def client_ip(
    request: Request, trusted: tuple[ipaddress.IPv4Network | ipaddress.IPv6Network, ...]
) -> str:
    """Peer address, or the right-most untrusted X-Forwarded-For hop when the peer is a trusted proxy."""
    peer = request.client.host if request.client else ""
    try:
        address = ipaddress.ip_address(peer)
    except ValueError:
        return peer or "unknown"
    if not any(address in network for network in trusted):
        return str(address)
    header = request.headers.get("x-forwarded-for", "")
    hops = [hop.strip() for hop in header.split(",") if hop.strip()]
    if not hops or len(hops) > 5:
        return str(address)
    for hop in reversed(hops):
        try:
            candidate = ipaddress.ip_address(hop)
        except ValueError:
            return str(address)
        if not any(candidate in network for network in trusted):
            return str(candidate)
    return str(address)


def client_key(request: Request, settings: HttpSettings) -> str:
    """Derive the rate-limiting key from the resolved client address."""
    ip = client_ip(request, settings.trusted_proxies)
    return hmac.new(settings.client_hash_key, ip.encode(), hashlib.sha256).hexdigest()[:24]


def _set_cookie(response: Response, policy: CookiePolicy, secret: str) -> None:
    """Set the session cookie, accepting only the URL-safe token alphabet the server issues."""
    if _COOKIE_SECRET.fullmatch(secret) is None:
        # The value is a server-issued ``token_urlsafe`` secret or the caller's own validated
        # cookie echoed back; anything else must never reach a Set-Cookie header.
        raise RejectedError(FailureCode.SESSION_EXPIRED)
    response.set_cookie(
        policy.name,
        secret,
        max_age=policy.max_age_seconds,
        httponly=True,
        secure=policy.secure,
        samesite=policy.samesite,
        path="/",
    )


def _require_json(request: Request) -> None:
    if request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json":
        raise RejectedError(FailureCode.INVALID_REQUEST)


async def _availability(chat: ChatService) -> AvailabilityOut:
    code = await chat.availability()
    if code is None:
        return AvailabilityOut(status="available")
    reason = code.value if code in _UNAVAILABLE else "catalog_unavailable"
    return AvailabilityOut(status="unavailable", reason=reason)


async def _capabilities(s: Services) -> CapabilitiesOut:
    flags = await s.flags.current()
    return CapabilitiesOut(
        blocks=flags.blocks_v2,
        progress=flags.progress_events,
        memory=False,
        feedback=False,
        web=s.settings.official_help,
    )


def _opted_in(value: str | None) -> bool:
    return value == "1"


ERRORS: dict[int | str, dict[str, object]] = {
    status: {"model": ErrorOut} for status in (401, 403, 409, 422, 429, 503)
}
router = APIRouter(prefix="/api/v1", responses=ERRORS)


@router.get(
    "/availability", response_model=AvailabilityOut, summary="Whether new questions are accepted"
)
async def availability(s: ServicesDep) -> AvailabilityOut:
    """Report whether the assistant currently accepts new questions."""
    return await _availability(s.chat)


@router.post(
    "/session",
    response_model=SessionOut,
    summary="Open (restore or create) the caller-owned session",
    responses={201: {"model": SessionOut, "description": "A new session was created."}},
)
async def open_session(
    request: Request, response: Response, s: ServicesDep, body: SessionIn | None = None
) -> SessionOut:
    """Restore or create the caller's session and return its conversation state."""
    _require_json(request)
    locale = Language(body.locale) if body and body.locale else Language.ES
    active = s.catalog.active
    policy = s.settings.cookie
    opened = await s.sessions.open(
        request.cookies.get(policy.name), client_key(request, s.settings)
    )
    created = opened.secret is not None and opened.secret != request.cookies.get(policy.name)
    if opened.secret:
        _set_cookie(response, policy, opened.secret)
    response.status_code = 201 if created else 200
    return SessionOut(
        csrf_token=opened.session.csrf_token,
        expires_at=opened.session.expires_at,
        created=created,
        messages=[MessageOut.of(m) for m in opened.history],
        availability=await _availability(s.chat),
        limits=LimitsOut(
            max_message_chars=s.settings.max_message_chars,
            messages_per_day=s.settings.messages_per_day,
        ),
        starters=list(starters(active.catalog, locale)) if active else [],
        capabilities=await _capabilities(s),
    )


async def mutation_session(
    request: Request,
    s: ServicesDep,
    x_csrf_token: Annotated[str | None, Header()] = None,
) -> Session:
    """Require an active session cookie and a valid CSRF token for a mutation."""
    return await s.sessions.require(request.cookies.get(s.settings.cookie.name), x_csrf_token)


SessionDep = Annotated[Session, Depends(mutation_session)]


@router.delete("/session", status_code=204, summary="Delete the session and its whole conversation")
async def delete_session(session: SessionDep, s: ServicesDep) -> Response:
    """Cancel active session work and delete the conversation and session cookie."""
    async with s.chat.registry.session_mutation(session.id):
        try:
            async with asyncio.timeout(10):
                await s.chat.registry.cancel_session(session.id)
        except TimeoutError as error:
            raise RejectedError(FailureCode.DEPENDENCY_UNAVAILABLE) from error
        await s.sessions.delete(session)
    response = Response(status_code=204)
    response.delete_cookie(
        s.settings.cookie.name,
        path="/",
        secure=s.settings.cookie.secure,
        httponly=True,
        samesite=s.settings.cookie.samesite,
    )
    return response


@router.post(
    "/messages",
    summary="Ask a question; the answer streams as Server-Sent Events",
    response_class=ClosingStreamingResponse,
    status_code=200,
    responses={
        200: {"content": {"text/event-stream": {}}, "description": "See contracts/sse.schema.json."}
    },
)
async def post_message(
    request: Request,
    body: MessageIn,
    session: SessionDep,
    s: ServicesDep,
    idempotency_key: Annotated[str, Header()],
    x_assistant_blocks: Annotated[
        str | None,
        Header(
            description="Send `1` to receive typed `blocks` on `message.completed` (since 1.7). "
            "Ignored unless `capabilities.blocks` is true."
        ),
    ] = None,
    x_assistant_progress: Annotated[
        str | None,
        Header(
            description="Send `1` to receive `run.progress` events (since 1.7). Ignored unless "
            "`capabilities.progress` is true."
        ),
    ] = None,
) -> ClosingStreamingResponse:
    """Accept a question with an idempotency key and stream the answer as SSE."""
    _require_json(request)
    if not _IDEMPOTENCY_KEY.match(idempotency_key):
        raise RejectedError(FailureCode.INVALID_REQUEST)
    async with s.chat.registry.session_mutation(session.id):
        # The dependency may have resolved before a concurrent DELETE won the lock.
        # Revalidate ownership/CSRF under the same admission lock before reserving spend.
        session = await s.sessions.require(
            request.cookies.get(s.settings.cookie.name), request.headers.get("x-csrf-token")
        )
        run = await s.chat.start(
            session,
            body.content,
            body.page,
            idempotency_key,
            client_key(request, s.settings),
            body.locale,
            context=body.visitor_context(),
            response_language=body.response_language,
        )
        try:
            await s.sessions.touch(session)
        except BaseException:
            await asyncio.shield(run.aclose())
            raise
    blocks = None
    flags = await s.flags.current()
    if _opted_in(x_assistant_blocks) and flags.blocks_v2:
        blocks = partial(message_blocks, s.catalog, s.clock)
    response = ClosingStreamingResponse(
        sse_body(
            run,
            s.clock,
            s.settings.heartbeat_seconds,
            blocks=blocks,
            progress=_opted_in(x_assistant_progress) and flags.progress_events,
        ),
        on_close=run.aclose,
        cleanups=s.cleanups,
        media_type="text/event-stream",
        headers={**SSE_HEADERS, "X-Run-ID": run.id},
    )
    _set_cookie(response, s.settings.cookie, request.cookies[s.settings.cookie.name])
    return response


@router.post(
    "/runs/{run_id}/cancel",
    status_code=202,
    summary="Cancel the caller's active run",
    responses={
        202: {
            "description": "Cancellation was requested. The body is empty (the JSON media type is a known inaccuracy kept for v1 compatibility)."
        },
        404: {
            "model": ErrorOut,
            "description": "`run_not_found`: no active run with this id in this session.",
        },
    },
)
async def cancel_run(run_id: str, session: SessionDep, s: ServicesDep) -> Response:
    """Request cancellation of an active run owned by the caller."""
    s.chat.cancel(session, run_id)
    return Response(status_code=202)


health = APIRouter(prefix="/health", include_in_schema=False)


class _ProbeCatalog(TypedDict):
    revision: str
    price_status: Literal["verified", "unverified"]


class _Readiness(TypedDict):
    status: Literal["ready", "not_ready"]
    catalog: NotRequired[_ProbeCatalog]


class _VersionedReadiness(_Readiness):
    version: str
    schema_version: str


class _VersionedLiveness(TypedDict):
    status: Literal["ok"]
    version: str


@health.get("/live")
async def live() -> dict[str, str]:
    """Confirm that the process can respond to a liveness probe."""
    return {"status": "ok"}


async def _readiness(s: Services) -> tuple[dict[str, object], int]:
    ok = await s.ready()
    active = s.catalog.active
    body: dict[str, object] = {"status": "ready" if ok else "not_ready"}
    if active is not None:
        body["catalog"] = {
            "revision": active.catalog.source_revision[:12],
            "price_status": active.price_status(s.clock.now()).value,
        }
    return body, 200 if ok else 503


@health.get(
    "/ready",
    responses={
        200: {"model": _Readiness, "description": "Ready"},
        503: {"model": _Readiness, "description": "Dependencies not ready"},
    },
)
async def ready(s: ServicesDep) -> JSONResponse:
    """Report dependency readiness and available catalog status."""
    body, status = await _readiness(s)
    return JSONResponse(body, status_code=status)


# Ecosystem deploy-contract aliases (ADR-0019). The /health/* paths stay served.
probes = APIRouter(include_in_schema=False)


@probes.get("/healthz", responses={200: {"model": _VersionedLiveness}})
async def healthz(s: ServicesDep) -> dict[str, str]:
    """Liveness: no dependency is checked."""
    return {"status": "ok", "version": s.settings.version}


@probes.get(
    "/readyz",
    responses={
        200: {"model": _VersionedReadiness, "description": "Ready"},
        503: {"model": _VersionedReadiness, "description": "Dependencies not ready"},
    },
)
async def readyz(s: ServicesDep) -> JSONResponse:
    """Readiness: the /health/ready checks plus the build version and shipped schema level."""
    body, status = await _readiness(s)
    body |= {"version": s.settings.version, "schema_version": s.settings.schema_version}
    return JSONResponse(body, status_code=status)


def install_error_handlers(app: FastAPI) -> None:
    """Install handlers that translate application and HTTP exceptions into API errors."""

    def reply(parts: tuple[int, dict[str, str], dict[str, object], str]) -> Response:
        status, headers, payload, media = parts
        # Same compact serialization as JSONResponse, so default bodies stay byte-identical.
        body = json.dumps(payload, ensure_ascii=False, allow_nan=False, separators=(",", ":"))
        return Response(body.encode(), status_code=status, headers=headers, media_type=media)

    def respond(request: Request, code: FailureCode) -> Response:
        return reply(render_failure(request.scope, code))

    @app.exception_handler(RejectedError)
    async def rejected(request: Request, error: RejectedError) -> Response:
        return respond(request, error.code)

    @app.exception_handler(RequestValidationError)
    async def invalid(request: Request, _: RequestValidationError) -> Response:
        return respond(request, FailureCode.INVALID_REQUEST)

    @app.exception_handler(StarletteHTTPException)
    async def http_error(request: Request, error: StarletteHTTPException) -> Response:
        missing = error.status_code == 404
        return reply(
            render_error(
                request.scope,
                "not_found" if missing else "invalid_request",
                error.status_code,
                "Not found." if missing else "Request not supported.",
                False,
            )
        )

    @app.exception_handler(Exception)
    async def unexpected(request: Request, _: Exception) -> Response:
        return respond(request, FailureCode.DEPENDENCY_UNAVAILABLE)

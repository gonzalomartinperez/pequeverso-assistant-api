"""Opt-in RFC 9457 problem details (contract 1.8, ADR-0013 amendment); the default is unchanged."""

from __future__ import annotations

import asyncio
import json
from typing import TYPE_CHECKING

import pytest

from app.domain.errors import RETRYABLE, FailureCode
from app.presentation.middleware import (
    _MESSAGES,
    RETRY_AFTER,
    STATUS,
    TITLES,
    render_failure,
    send_error,
    wants_problem,
)
from tests.support import JSON_HEADERS, client

if TYPE_CHECKING:
    from pathlib import Path

PROBLEM = "application/problem+json"


def _scope(*accept: str) -> dict[str, object]:
    return {"headers": [(b"accept", value.encode()) for value in accept], "state": {}}


@pytest.mark.parametrize(
    ("accept", "expected"),
    [
        ((), False),
        (("*/*",), False),
        (("application/*",), False),
        (("application/json",), False),
        ((PROBLEM,), True),
        (("APPLICATION/PROBLEM+JSON",), True),
        ((f"{PROBLEM};q=0",), False),
        ((f"{PROBLEM};q=0.000",), False),
        ((f"{PROBLEM};q=abc",), False),
        ((f"application/json, {PROBLEM}",), False),
        ((f"application/json;q=0.9, {PROBLEM};q=0.5",), False),
        ((f"application/json;q=0.5, {PROBLEM};q=0.9",), True),
        ((f"application/json;q=0, {PROBLEM}",), True),
        (("application/json", PROBLEM), False),
        (("application/json;q=0.5", PROBLEM), True),
        ((f"{PROBLEM};q=inf",), False),
        ((f"{PROBLEM};q=nan",), False),
        ((f"{PROBLEM};q=-1",), False),
        ((f"{PROBLEM};q=1.5",), False),
        ((f"{PROBLEM};q=1.0001",), False),
        ((f"{PROBLEM};q=0.1234",), False),
        ((f"{PROBLEM};q=1e0",), False),
        ((f"{PROBLEM};q= 0.5",), True),
        ((f"{PROBLEM};q=1",), True),
        ((f"{PROBLEM};q=1.000",), True),
        ((f"text/html, {PROBLEM}; charset=utf-8",), True),
    ],
)
def test_negotiation_matrix(accept: tuple[str, ...], expected: bool) -> None:
    assert wants_problem(_scope(*accept)) is expected  # type: ignore[arg-type]


@pytest.mark.parametrize("code", list(FailureCode))
def test_every_code_renders_the_adr_mapping(code: FailureCode) -> None:
    status, headers, body, media = render_failure(_scope(PROBLEM), code)  # type: ignore[arg-type]
    assert media == PROBLEM and status == STATUS[code]
    assert body == {
        "type": f"urn:pequeverso:error:{code.value}",
        "title": TITLES[code.value],
        "status": STATUS[code],
        "detail": _MESSAGES[code],
        "instance": "urn:request:unknown",
        "code": code.value,
        "retryable": code in RETRYABLE,
    }
    assert headers["Vary"] == "Accept"
    assert headers.get("Retry-After") == RETRY_AFTER.get(code)
    default = render_failure(_scope(), code)  # type: ignore[arg-type]
    assert default[3] == "application/json"
    assert set(default[2]["error"]) == {"code", "message", "retryable", "request_id"}  # type: ignore[call-overload]


def test_http_errors_default_and_opt_in(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        default = c.get("/api/v1/nope")
        assert default.status_code == 404
        assert default.headers["content-type"] == "application/json"
        assert "Accept" in default.headers["vary"]
        assert default.json()["error"]["code"] == "not_found"
        problem = c.get("/api/v1/nope", headers={"Accept": PROBLEM})
        assert problem.status_code == 404
        assert problem.headers["content-type"] == PROBLEM
        body = problem.json()
        assert body["type"] == "urn:pequeverso:error:not_found"
        assert body["instance"] == f"urn:request:{problem.headers['x-request-id']}"
        assert body["detail"] == "Not found." and body["status"] == 404
        # Middleware-level rejection (origin) and handler-level rejection (session) both negotiate.
        origin = c.post(
            "/api/v1/session",
            headers={
                "Content-Type": "application/json",
                "Origin": "https://evil.example",
                "Accept": PROBLEM,
            },
            json={},
        )
        assert origin.status_code == 403 and origin.headers["content-type"] == PROBLEM
        assert origin.json()["code"] == "origin_denied"
        expired = c.delete(
            "/api/v1/session", headers={**JSON_HEADERS, "Accept": PROBLEM, "X-CSRF-Token": "x"}
        )
        assert expired.status_code == 401 and expired.headers["content-type"] == PROBLEM
        assert expired.json()["code"] == "session_expired"
        invalid = c.post(
            "/api/v1/session", headers={**JSON_HEADERS, "Accept": PROBLEM}, content=b"{"
        )
        assert invalid.status_code == 422 and invalid.json()["code"] == "invalid_request"
        # Content-free: detail is one of the static messages, never framework or visitor text.
        static = set(_MESSAGES.values()) | {"Not found.", "Request not supported."}
        assert invalid.json()["detail"] in static


def test_send_error_writes_problem_headers() -> None:
    sent: list[dict[str, object]] = []

    async def send(message: dict[str, object]) -> None:
        sent.append(message)

    asyncio.run(send_error(_scope(PROBLEM), send, FailureCode.RATE_LIMITED))  # type: ignore[arg-type]
    start, body = sent
    headers = dict(start["headers"])  # type: ignore[call-overload]
    assert headers[b"content-type"] == PROBLEM.encode()
    assert headers[b"retry-after"] == b"600" and headers[b"vary"] == b"Accept"
    assert json.loads(body["body"])["status"] == 429  # type: ignore[arg-type]


def test_default_envelope_is_byte_for_byte_unchanged(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        handler = c.get("/api/v1/nope", headers={"X-Request-ID": "req-fixed-0001"})
        assert handler.content == (
            b'{"error":{"code":"not_found","message":"Not found.","retryable":false,'
            b'"request_id":"req-fixed-0001"}}'
        )
        middleware = c.post(
            "/api/v1/session",
            headers={
                "Content-Type": "application/json",
                "Origin": "https://evil.example",
                "X-Request-ID": "req-fixed-0002",
            },
            json={},
        )
        assert middleware.content == (
            b'{"error": {"code": "origin_denied", "message": "Origin not allowed.", '
            b'"retryable": false, "request_id": "req-fixed-0002"}}'
        )


def test_method_not_allowed_and_repeated_accept_lines(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        plain = c.get("/api/v1/messages")
        assert plain.status_code == 405 and plain.json()["error"]["code"] == "invalid_request"
        problem = c.get("/api/v1/messages", headers={"Accept": PROBLEM})
        assert problem.status_code == 405 and problem.headers["content-type"] == PROBLEM
        assert problem.json()["status"] == 405
        union = c.get("/api/v1/nope", headers=[("Accept", "application/json"), ("Accept", PROBLEM)])
        assert union.headers["content-type"] == "application/json"  # a tie keeps the envelope
        other = c.get("/api/v1/nope", headers=[("Accept", "text/html"), ("Accept", PROBLEM)])
        assert other.headers["content-type"] == PROBLEM


def test_rate_limit_before_the_stream_keeps_retry_after(tmp_path: Path) -> None:
    from tests.support import ScriptedProvider, answer_json, ask, mutation_headers, open_session

    with client(
        tmp_path, ScriptedProvider(output=answer_json("Hola.")), messages_per_session_per_day=1
    ) as c:
        csrf = open_session(c)
        assert ask(c, csrf, "Uno")[0] == 200
        default = c.post(
            "/api/v1/messages", headers=mutation_headers(csrf), json={"content": "Dos"}
        )
        assert default.status_code == 429 and default.headers["content-type"] == "application/json"
        problem = c.post(
            "/api/v1/messages",
            headers={**mutation_headers(csrf), "Accept": PROBLEM},
            json={"content": "Tres"},
        )
        assert problem.status_code == 429 and problem.headers["content-type"] == PROBLEM
        assert problem.headers["retry-after"] == default.headers["retry-after"] == "600"
        assert problem.json()["code"] == "rate_limited" and problem.json()["retryable"] is False


def test_with_problem_media_only_touches_error_envelopes() -> None:
    from app.presentation.problem import with_problem_media

    ref = {"$ref": "#/components/schemas/ErrorOut"}
    spec = {
        "paths": {
            "/x": {
                "post": {
                    "responses": {
                        "200": {"content": {"application/json": {"schema": ref}}},
                        "409": {"content": {"application/json": {"schema": ref}}},
                        "404": {"description": "bodyless"},
                        "422": {"content": {"application/json": {"schema": {"type": "object"}}}},
                    }
                }
            }
        }
    }
    responses = with_problem_media(spec)["paths"]["/x"]["post"]["responses"]
    assert PROBLEM in responses["409"]["content"]
    assert set(responses["200"]["content"]) == {"application/json"}
    assert "content" not in responses["404"]
    assert set(responses["422"]["content"]) == {"application/json"}

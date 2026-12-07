"""Every declared error status of the public spec is reachable or explicitly classified.

Generalizes the cancel contract test: real requests against the fixture app must return only a
status and media type declared for the operation, with a body that validates against the
declared schema. A declared status that no cheap request reaches needs a reason below, so a new
declaration or a new code cannot slip in unclassified.
"""

from __future__ import annotations

import json
from contextlib import ExitStack
from pathlib import Path
from typing import TYPE_CHECKING, Any

import pytest
from jsonschema import Draft202012Validator

from app.domain.errors import FailureCode
from app.presentation.middleware import STATUS
from tests.support import JSON_HEADERS, ScriptedProvider, answer_json, client, mutation_headers

if TYPE_CHECKING:
    from collections.abc import Callable

    from httpx import Response

SPEC = json.loads((Path(__file__).resolve().parents[1] / "contracts/openapi.json").read_text())
OPERATIONS = {
    f"{method.upper()} {path}": operation
    for path, item in SPEC["paths"].items()
    for method, operation in item.items()
}
EVENTS = "POST /api/v1/analytics/events"
ROUTER_DEFAULT = "declared by the router-wide error set; this operation has no such failure path"
ANALYTICS = "needs the analytics flag and a configured origin; covered by tests/test_product_analytics_http.py"
GOOD = answer_json("Hola, el kit incluye materiales.")

# (operation, status) -> why no cheap request reaches it (declared additively; removal is breaking).
UNREACHABLE: dict[tuple[str, str], str] = {
    **{
        ("GET /api/v1/availability", s): ROUTER_DEFAULT
        for s in ["401", "403", "409", "422", "429", "503"]
    },
    **{("POST /api/v1/session", s): ROUTER_DEFAULT for s in ["401", "409", "503"]},
    **{("DELETE /api/v1/session", s): ROUTER_DEFAULT for s in ["409", "422", "429"]},
    (
        "DELETE /api/v1/session",
        "503",
    ): "needs a cancel that exceeds its 10 s timeout; covered by tests/test_faults.py",
    **{
        ("POST /api/v1/runs/{run_id}/cancel", s): ROUTER_DEFAULT
        for s in ["409", "422", "429", "503"]
    },
    **{(EVENTS, s): ANALYTICS for s in ["408", "413", "415", "422", "429", "503"]},
}


def _declared(operation: str) -> dict[str, dict[str, Any]]:
    return OPERATIONS[operation]["responses"]


def _check(operation: str, response: Response, status: str) -> None:
    declared = _declared(operation)
    assert str(response.status_code) == status, (operation, response.status_code, response.text)
    content = declared[status].get("content", {})
    if not content:
        assert response.content == b"", (operation, status)
        return
    media = response.headers["content-type"].split(";")[0]
    assert media in content, (operation, status, media)
    schema = {"components": SPEC["components"], **content[media]["schema"]}
    errors = list(Draft202012Validator(schema).iter_errors(response.json()))
    assert not errors, (operation, status, errors)


def _session(c: Any) -> str:
    response = c.post("/api/v1/session", headers=JSON_HEADERS, json={})
    assert response.status_code in (200, 201)
    return str(response.json()["csrf_token"])


def _ask(c: Any, csrf: str, text: str, key: str) -> Response:
    return c.post("/api/v1/messages", headers=mutation_headers(csrf, key), json={"content": text})


def _drivers(tmp_path: Path, stack: ExitStack) -> dict[tuple[str, str], Callable[[], Response]]:
    s, d, m, x = (
        "POST /api/v1/session",
        "DELETE /api/v1/session",
        "POST /api/v1/messages",
        "POST /api/v1/runs/{run_id}/cancel",
    )
    state: dict[str, Any] = {}

    def main() -> Any:
        if "c" not in state:
            state["c"] = stack.enter_context(
                client(tmp_path / "main", ScriptedProvider(output=GOOD))
            )
            state["csrf"] = _session(state["c"])
        return state["c"], state["csrf"]

    def evil(path: str, method: str = "POST") -> Response:
        c, _ = main()
        headers = {**JSON_HEADERS, "Origin": "https://evil.example"}
        return c.request(method, path, headers=headers, json={})

    def session_422() -> Response:
        c, _ = main()
        return c.post("/api/v1/session", headers={"Origin": JSON_HEADERS["Origin"]}, content=b"x")

    def session_429() -> Response:
        with client(tmp_path / "limit", sessions_per_client_per_hour=1) as c:
            _session(c)
            c.cookies.clear()
            return c.post("/api/v1/session", headers=JSON_HEADERS, json={})

    def no_cookie(method: str, path: str) -> Response:
        with client(tmp_path / "anon") as c:
            return c.request(method, path, headers=mutation_headers("x", "key-00000001"), json={})

    def bad_csrf(method: str, path: str) -> Response:
        c, _ = main()
        return c.request(method, path, headers=mutation_headers("wrong", "key-00000002"), json={})

    def messages_422() -> Response:
        c, csrf = main()
        return c.post(
            "/api/v1/messages",
            headers={**JSON_HEADERS, "X-CSRF-Token": csrf},
            json={"content": "Hola"},
        )

    def messages_409() -> Response:
        c, csrf = main()
        assert _ask(c, csrf, "Uno", "key-idem-0001").status_code == 200
        return _ask(c, csrf, "Otra pregunta distinta", "key-idem-0001")

    def messages_429() -> Response:
        with client(
            tmp_path / "msglimit", ScriptedProvider(output=GOOD), messages_per_session_per_day=1
        ) as c:
            csrf = _session(c)
            assert _ask(c, csrf, "Uno", "key-rate-0001").status_code == 200
            return _ask(c, csrf, "Dos", "key-rate-0002")

    def messages_503() -> Response:
        with client(tmp_path / "off", assistant_enabled=False) as c:
            return _ask(c, _session(c), "Hola", "key-off-0001")

    def cancel_404() -> Response:
        c, csrf = main()
        return c.post("/api/v1/runs/run_missing/cancel", headers=mutation_headers(csrf))

    return {
        (s, "403"): lambda: evil("/api/v1/session"),
        (s, "422"): session_422,
        (s, "429"): session_429,
        (d, "401"): lambda: no_cookie("DELETE", "/api/v1/session"),
        (d, "403"): lambda: bad_csrf("DELETE", "/api/v1/session"),
        (m, "401"): lambda: no_cookie("POST", "/api/v1/messages"),
        (m, "403"): lambda: bad_csrf("POST", "/api/v1/messages"),
        (m, "422"): messages_422,
        (m, "409"): messages_409,
        (m, "429"): messages_429,
        (m, "503"): messages_503,
        (x, "401"): lambda: no_cookie("POST", "/api/v1/runs/run_x/cancel"),
        (x, "403"): lambda: bad_csrf("POST", "/api/v1/runs/run_x/cancel"),
        (x, "404"): cancel_404,
        (EVENTS, "403"): lambda: evil("/api/v1/analytics/events"),
        (EVENTS, "404"): lambda: main()[0].post(
            "/api/v1/analytics/events", headers=JSON_HEADERS, json={}
        ),
    }


def _error_statuses() -> list[tuple[str, str]]:
    return [
        (operation, status)
        for operation in OPERATIONS
        for status in _declared(operation)
        if status[0] in "45"
    ]


def test_every_declared_error_status_is_driven_or_classified() -> None:
    declared = set(_error_statuses())
    with ExitStack() as stack:
        driven = set(_drivers(Path("/nonexistent"), stack))
    assert not driven - declared, "a driver targets an undeclared status"
    assert not driven & UNREACHABLE.keys(), "a status is both driven and classified unreachable"
    assert declared == driven | UNREACHABLE.keys(), sorted(declared ^ (driven | UNREACHABLE.keys()))


def test_real_responses_match_the_declared_status_media_and_schema(tmp_path: Path) -> None:
    with ExitStack() as stack:
        for (operation, status), drive in sorted(_drivers(tmp_path, stack).items()):
            _check(operation, drive(), status)


# Codes that no declared operation can return over plain HTTP, with the reason.
NOT_HTTP_ERRORS = {
    FailureCode.GENERATION_FAILED: "emitted in-stream as run.failed after the 200 SSE response starts",
    FailureCode.TIMEOUT: "emitted in-stream as run.failed after the 200 SSE response starts",
}


def test_every_adr_0013_code_status_is_declared_or_explained() -> None:
    declared_statuses = {int(status) for _, status in _error_statuses()}
    for code in FailureCode:
        if code in NOT_HTTP_ERRORS:
            assert STATUS[code] not in declared_statuses, (
                code
            )  # in-stream only, see NOT_HTTP_ERRORS
        else:
            assert STATUS[code] in declared_statuses, (code, STATUS[code])


@pytest.mark.parametrize(("method", "path"), [("GET", "/api/v1/nope"), ("GET", "/api/v1/messages")])
def test_framework_errors_outside_the_operation_set_use_the_envelope(
    tmp_path: Path, method: str, path: str
) -> None:
    # Unknown routes and wrong methods are not operations; they still return the v1 envelope.
    with client(tmp_path) as c:
        response = c.request(method, path)
        assert response.status_code in (404, 405)
        assert set(response.json()["error"]) == {"code", "message", "retryable", "request_id"}

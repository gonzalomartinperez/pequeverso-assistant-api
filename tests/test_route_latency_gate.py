"""D6: the non-LLM routes stay fast (SLO-LATENCY, docs/reference/slo.md), measured in process.

`ratchets/route-latency.json` holds a conservative threshold derived from measurements (see its
description); it may only tighten. `POST /messages` is excluded: it streams the model answer.
"""

from __future__ import annotations

import json
import subprocess
import time
from pathlib import Path
from typing import TYPE_CHECKING

import pytest

from tests.support import JSON_HEADERS, client

if TYPE_CHECKING:
    from fastapi.testclient import TestClient

ROOT = Path(__file__).resolve().parents[1]
GATE = json.loads((ROOT / "ratchets/route-latency.json").read_text(encoding="utf-8"))
SLO_P95_SECONDS = 0.5  # SLO-LATENCY objective in docs/reference/slo.md
WARMUP = 20


MIN_REQUESTS = 200
MIN_ROUTES = {
    "GET /health/live",
    "GET /health/ready",
    "GET /api/v1/availability",
    "POST /api/v1/session",
}


def _p95(values: list[float]) -> float:
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(0.95 * len(ordered)))]


def _call(http: TestClient, route: str) -> float:
    method, path = route.split(" ", 1)
    started = time.perf_counter()
    response = http.request(
        method, path, headers=JSON_HEADERS, json={} if method == "POST" else None
    )
    elapsed = time.perf_counter() - started
    assert response.status_code in (200, 201), (route, response.status_code)
    return elapsed


def _measure(tmp_path: Path, route: str, requests: int, warmup: int) -> float:
    with client(tmp_path) as http:
        for _ in range(warmup):
            _call(http, route)
        return _p95([_call(http, route) for _ in range(requests)])


def _assert_gate(route: str, p95: float) -> None:
    assert p95 < GATE["p95_seconds_lt"], (route, p95)


def test_the_gate_threshold_is_at_most_the_slo_and_the_doc_names_it() -> None:
    assert 0 < GATE["p95_seconds_lt"] <= SLO_P95_SECONDS
    assert GATE["observed_p95_seconds_max"] < GATE["p95_seconds_lt"]
    slo = (ROOT / "docs/reference/slo.md").read_text(encoding="utf-8")
    assert "SLO-LATENCY" in slo and "0.5 s" in slo


def test_the_gate_cannot_be_weakened() -> None:
    assert GATE["requests_per_route"] >= MIN_REQUESTS
    assert WARMUP >= 20
    assert set(GATE["routes"]) >= MIN_ROUTES


def test_the_threshold_never_rises_above_the_base_revision() -> None:
    shown = subprocess.run(
        ["git", "show", "origin/develop:ratchets/route-latency.json"],  # noqa: S607
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    if shown.returncode != 0:
        pytest.skip("origin/develop is not available or has no route-latency gate yet")
    base = json.loads(shown.stdout)
    assert GATE["p95_seconds_lt"] <= base["p95_seconds_lt"]
    assert GATE["requests_per_route"] >= base["requests_per_route"]
    assert set(base["routes"]) <= set(GATE["routes"])


@pytest.mark.parametrize("route", GATE["routes"])
def test_non_llm_route_p95_stays_under_the_gate(tmp_path: Path, route: str) -> None:
    _assert_gate(route, _measure(tmp_path, route, GATE["requests_per_route"], WARMUP))


def test_the_gate_fails_for_a_slow_handler(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    import asyncio

    import app.presentation.http as http_module

    original = http_module._availability

    async def slow(chat):  # type: ignore[no-untyped-def]
        await asyncio.sleep(GATE["p95_seconds_lt"] + 0.05)
        return await original(chat)

    monkeypatch.setattr(http_module, "_availability", slow)
    p95 = _measure(tmp_path, "GET /api/v1/availability", requests=10, warmup=0)
    with pytest.raises(AssertionError):
        _assert_gate("GET /api/v1/availability", p95)

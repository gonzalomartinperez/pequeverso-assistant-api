"""D6: the non-LLM routes stay fast (SLO-LATENCY, docs/reference/slo.md), measured in process.

`ratchets/route-latency.json` holds a conservative threshold derived from measurements (see its
description); it may only tighten. `POST /messages` is excluded: it streams the model answer.
"""

from __future__ import annotations

import json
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


def test_the_gate_threshold_is_at_most_the_slo_and_the_doc_names_it() -> None:
    assert 0 < GATE["p95_seconds_lt"] <= SLO_P95_SECONDS
    assert GATE["observed_p95_seconds_max"] < GATE["p95_seconds_lt"]
    slo = (ROOT / "docs/reference/slo.md").read_text(encoding="utf-8")
    assert "SLO-LATENCY" in slo and "0.5 s" in slo


@pytest.mark.parametrize("route", GATE["routes"])
def test_non_llm_route_p95_stays_under_the_gate(tmp_path: Path, route: str) -> None:
    with client(tmp_path) as http:
        for _ in range(WARMUP):
            _call(http, route)
        timings = [_call(http, route) for _ in range(GATE["requests_per_route"])]
    assert _p95(timings) < GATE["p95_seconds_lt"], (route, _p95(timings))

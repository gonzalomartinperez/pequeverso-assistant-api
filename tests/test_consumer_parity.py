"""PVA-M5.4: revision 1.7 does not change what 1.6 consumers receive unless they opt in."""

from __future__ import annotations

import hashlib
from pathlib import Path
from typing import Any

import pytest

from tests.support import (
    ScriptedProvider,
    answer_json,
    client,
    mutation_headers,
    open_session,
    parse_sse,
)

CONTRACTS = Path(__file__).resolve().parents[1] / "contracts"

# SHA-256 of every consumer-facing artifact outside the public message wire, as published in
# revision 1.6 (commit 3bd3384). The private backoffice reads the ops artifacts, the storefront
# reads analytics ingest and error bodies: none of them may move with the assistant additions.
PINNED_1_6 = {
    "analytics-semantics.examples.json": "34052250e924003f7b4f060f271d2fbcaa5be847a8de78060cf9925f5b845b92",
    "examples/errors.json": "f463f1cbc0922069ec84e91b634bb977d6501ce60b288fc5e34618462b7a4545",
    "examples/ops.summary.json": "1f7ee66bf61575c38614e356af805ffed0eb3d76d16975dcddca62f0cf4cced9",
    "examples/ops.telemetry.json": "55bbfbbf0efc9ad76100f8cf5501e393df541b69cfe904265b9f0cbf2e388720",
    "examples/product-analytics.event.json": "ff47690610a5a39b0fd78a856ef00c1ab8044a351a6d097b5afbf454f3d8e83a",
    "examples/product-analytics.json": "3662d1a6ae8e5b34903baa6c57a0d0bec8a350f088eaefc607aeab2fec2e0292",
    "ops.schema.json": "ba87eb6af562e3f5eedf7d0fe9efaed1e5624651fc8df51c85ecc9b69420da35",
    "ops.telemetry.schema.json": "689c7b3cc976b0979e5a8616a7399269014d2a2b466a41ca9796e127bbc7daec",
    "product-analytics.schema.json": "cfa654b84562b48e18d1e8a4e10c3c24286762d48bdeb16ab4fd1cd7a5777561",
    "product-analytics.source.json": "1fe60b9d9af399bb5ad343d1c4167cb3ce6e25e38a24a62d04cb69c586f32560",
    "site-experience-pequeverso-v1.schema.json": "def87634702fec19fadb4a07c4bfad4bfea4176d25516982cca8f6b8b5e8aa1b",
}

LEGACY_EVENT_TYPES = {"run.started", "message.delta", "message.completed", "run.completed"}
LEGACY_MESSAGE_KEYS = {
    "id",
    "role",
    "content",
    "created_at",
    "products",
    "resources",
    "links",
    "sources",
    "follow_ups",
    "notices",
    "language",
}
GOOD = answer_json(
    "Para 4 años, empieza por **Los Sonidos de Mi Casa**.",
    references=[{"kind": "product", "id": "grafismo-fonetico"}],
    sources=["faq.grafismo-fonetico.05"],
    follow_ups=["¿Cuánto tiempo por día?"],
)


@pytest.mark.parametrize("name", sorted(PINNED_1_6))
def test_private_and_analytics_artifacts_are_unchanged_since_1_6(name: str) -> None:
    digest = hashlib.sha256((CONTRACTS / name).read_bytes()).hexdigest()
    assert digest == PINNED_1_6[name], f"{name} changed: bump the contract deliberately"


def test_a_legacy_client_sees_the_1_6_stream_even_with_every_flag_on(tmp_path: Path) -> None:
    flags: dict[str, Any] = {"flag_blocks_v2": True, "flag_progress_events": True}
    with client(tmp_path, ScriptedProvider(output=GOOD), **flags) as c:
        headers = mutation_headers(open_session(c))  # no X-Assistant-* opt-in headers
        with c.stream(
            "POST", "/api/v1/messages", headers=headers, json={"content": "Hola"}
        ) as response:
            events = parse_sse("".join(response.iter_text()))
    assert {e["type"] for e in events} <= LEGACY_EVENT_TYPES
    assert [e["sequence"] for e in events] == list(range(len(events)))
    message = next(e for e in events if e["type"] == "message.completed")["message"]
    assert set(message) == LEGACY_MESSAGE_KEYS


def test_problem_details_example_covers_every_code_and_the_envelope_pin_is_untouched() -> None:
    import json

    from app.domain.errors import FailureCode

    problems = json.loads((CONTRACTS / "examples/errors.problem.json").read_text())
    envelopes = json.loads((CONTRACTS / "examples/errors.json").read_text())
    assert set(problems) == set(envelopes) == {code.value for code in FailureCode}
    for code, body in problems.items():
        # Same facts as the pinned envelope, only the representation differs (ADR-0013 mapping).
        assert body["code"] == code == envelopes[code]["error"]["code"]
        assert body["detail"] == envelopes[code]["error"]["message"]
        assert body["retryable"] == envelopes[code]["error"]["retryable"]
        assert body["instance"] == "urn:request:" + envelopes[code]["error"]["request_id"]
    digest = hashlib.sha256((CONTRACTS / "examples/errors.json").read_bytes()).hexdigest()
    assert digest == PINNED_1_6["examples/errors.json"]


def test_a_consumer_that_sends_no_problem_accept_keeps_receiving_the_envelope(
    tmp_path: Path,
) -> None:
    with client(tmp_path) as c:
        for accept in (None, "*/*", "application/json, text/plain, */*"):
            headers = {"Accept": accept} if accept else {}
            response = c.get("/api/v1/nope", headers=headers)
            assert response.headers["content-type"] == "application/json"
            assert set(response.json()) == {"error"}

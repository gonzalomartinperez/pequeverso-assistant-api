"""PVA-M5-X: `blocks` and `capabilities` on the wire (contract 1.7), opt-in and flag-gated."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

import pytest

from tests.support import (
    JSON_HEADERS,
    ScriptedProvider,
    answer_json,
    client,
    mutation_headers,
    open_session,
    parse_sse,
)
from tests.test_draft_contract_schemas import _validator

GOOD = answer_json(
    "Para 4 años, empieza por **Los Sonidos de Mi Casa**.",
    references=[
        {"kind": "product", "id": "grafismo-fonetico"},
        {"kind": "resource", "id": "grafismo-fonetico/sonidos-de-mi-casa"},
    ],
    sources=["faq.grafismo-fonetico.05"],
    follow_ups=["¿Cuánto tiempo por día?"],
)


def _completed(
    tmp_path: Path, *, flag: bool, header: str | None, **overrides: Any
) -> dict[str, Any]:
    with client(tmp_path, ScriptedProvider(output=GOOD), flag_blocks_v2=flag, **overrides) as c:
        csrf = open_session(c)
        headers = mutation_headers(csrf)
        if header is not None:
            headers["X-Assistant-Blocks"] = header
        with c.stream(
            "POST", "/api/v1/messages", headers=headers, json={"content": "Hola"}
        ) as response:
            text = "".join(response.iter_text())
    events = parse_sse(text)
    done: dict[str, Any] = next(e for e in events if e["type"] == "message.completed")
    return done["message"]


def test_blocks_appear_only_with_the_flag_and_the_header(tmp_path: Path) -> None:
    on = _completed(tmp_path, flag=True, header="1")
    kinds = [b["type"] for b in on["blocks"]]
    assert kinds[0] == "text"
    assert {"product_card", "resource_card", "citation", "follow_ups"} <= set(kinds)
    _validator("blocks").validate(json.loads(json.dumps({"blocks": on["blocks"]})))
    assert on["products"], "legacy fields stay populated (dual write)"
    for flag, header in ((True, None), (True, "0"), (True, "true"), (False, "1")):
        assert "blocks" not in _completed(tmp_path, flag=flag, header=header)


def test_session_capabilities_follow_the_flags(tmp_path: Path) -> None:
    with client(tmp_path, flag_blocks_v2=True, flag_progress_events=True) as c:
        body = c.post("/api/v1/session", headers=JSON_HEADERS, json={}).json()
    assert body["capabilities"] == {
        "blocks": True,
        "progress": False,  # no run.progress yet: a flag alone never advertises a missing feature
        "memory": False,
        "feedback": False,
        "web": False,
    }
    assert body["contract_revision"] == "1.7"
    with client(tmp_path) as c:
        body = c.post("/api/v1/session", headers=JSON_HEADERS, json={}).json()
    assert not any(body["capabilities"].values())


def test_cors_allows_the_opt_in_headers(tmp_path: Path) -> None:
    with client(tmp_path) as c:
        response = c.options(
            "/api/v1/messages",
            headers={
                "Origin": "http://localhost:3000",
                "Access-Control-Request-Method": "POST",
                "Access-Control-Request-Headers": "x-assistant-blocks,x-assistant-progress",
            },
        )
    assert response.status_code == 200, response.text
    allowed = response.headers["access-control-allow-headers"].lower()
    assert "x-assistant-blocks" in allowed and "x-assistant-progress" in allowed


@pytest.mark.parametrize("name", ["stream.blocks.sse"])
def test_published_blocks_example_matches_the_schema(name: str) -> None:
    text = (Path(__file__).parents[1] / "contracts" / "examples" / name).read_text(encoding="utf-8")
    done = next(e for e in parse_sse(text) if e["type"] == "message.completed")
    _validator("blocks").validate({"blocks": done["message"]["blocks"]})


def test_card_price_equals_the_legacy_price_and_history_has_no_blocks(tmp_path: Path) -> None:
    message = _completed(tmp_path, flag=True, header="1")
    card = next(b for b in message["blocks"] if b["type"] == "product_card")
    legacy = message["products"][0]
    assert card["price"] == legacy["price"]
    assert card["product_id"] == legacy["id"]
    with client(tmp_path, ScriptedProvider(output=GOOD), flag_blocks_v2=True) as c:
        csrf = open_session(c)
        headers = mutation_headers(csrf) | {"X-Assistant-Blocks": "1"}
        with c.stream("POST", "/api/v1/messages", headers=headers, json={"content": "Hola"}) as r:
            "".join(r.iter_text())
        history = c.post("/api/v1/session", headers=JSON_HEADERS, json={}).json()["messages"]
    assert history and all("blocks" not in m for m in history)


def test_openapi_keeps_the_message_schema_and_adds_blocks() -> None:
    spec = json.loads((Path(__file__).parents[1] / "contracts" / "openapi.json").read_text())
    properties = spec["components"]["schemas"]["MessageOut"]["properties"]
    assert {"products", "resources", "links", "sources", "blocks"} <= set(properties)


def test_a_failing_builder_never_loses_the_answer() -> None:
    from datetime import UTC, datetime

    from app.application.chat import AnswerCompleted
    from app.domain.conversation import AnswerDetails, Message, Role
    from app.presentation.streaming import _wire
    from tests.support import FixedClock

    def boom(_: Message) -> None:
        raise RuntimeError("builder bug")

    message = Message(
        "m1", Role.ASSISTANT, "Hola", datetime(2026, 1, 1, tzinfo=UTC), AnswerDetails()
    )
    events = _wire(AnswerCompleted(message), "run_1", 0, FixedClock(), boom)
    assert [e.type for e in events] == ["message.completed", "run.completed"]
    assert events[0].message.blocks is None


def test_blocks_never_expose_a_price_the_legacy_entry_lacks() -> None:
    from dataclasses import replace
    from datetime import timedelta

    from app.application.answers import FinalizedAnswer, answer_rules, finalize
    from app.application.blocks import build_blocks
    from app.application.ports import Draft, DraftReference
    from app.domain.catalog import ActiveCatalog, PriceStatus
    from evals import graders

    catalog = graders.CATALOG
    active = ActiveCatalog(catalog, "sha", catalog.generated_at, timedelta(hours=168))
    final = finalize(
        Draft("Te sirve el kit.", (DraftReference("product", "grafismo-fonetico"),), (), ()),
        active,
        PriceStatus.VERIFIED,
        answer_rules(catalog, PriceStatus.VERIFIED, ()),
    )
    ref = final.details.products[0]
    assert ref.price is not None
    # The stored entry says one price; the catalog now says another: the card carries none.
    stale = replace(ref, price=replace(ref.price, amount="0.01", display="US$0,01"))
    details = replace(final.details, products=(stale,))
    blocks = build_blocks(
        FinalizedAnswer(final.content, details, (), 0), active, PriceStatus.VERIFIED, blocks_v2=True
    )
    assert next(b for b in blocks if b["type"] == "product_card")["price"] is None
    for block in blocks:
        if block["type"] == "citation":
            assert "US$" not in str(block.get("quote", ""))

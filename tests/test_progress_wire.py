"""PVA-M5-X: opt-in `run.progress` events (contract 1.7); content-free and sequence-safe."""

from __future__ import annotations

import json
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
from tests.test_draft_contract_schemas import _validator

GOOD = answer_json(
    "Para 4 años, empieza por **Los Sonidos de Mi Casa**.",
    references=[{"kind": "product", "id": "grafismo-fonetico"}],
    sources=["faq.grafismo-fonetico.05"],
    follow_ups=[],
)
QUESTION = "Mi hija de 4 años empieza con las letras, ¿qué me recomiendas?"


def _stream(tmp_path: Path, *, flag: bool, header: str | None) -> list[dict[str, Any]]:
    with client(tmp_path, ScriptedProvider(output=GOOD), flag_progress_events=flag) as c:
        headers = mutation_headers(open_session(c))
        if header is not None:
            headers["X-Assistant-Progress"] = header
        with c.stream(
            "POST", "/api/v1/messages", headers=headers, json={"content": QUESTION}
        ) as response:
            return parse_sse("".join(response.iter_text()))


def test_progress_phases_move_forward_and_carry_no_visitor_text(tmp_path: Path) -> None:
    events = _stream(tmp_path, flag=True, header="1")
    assert [e["sequence"] for e in events] == list(range(len(events)))
    progress = [e for e in events if e["type"] == "run.progress"]
    phases = [e["phase"] for e in progress]
    order = ["understanding", "reading", "writing", "verifying"]
    # Forward only; `writing` is skipped when nothing could be shown before final validation.
    assert phases == [p for p in order if p in phases]
    assert phases[:2] == ["understanding", "reading"] and phases[-1] == "verifying"
    assert events[0]["type"] == "run.started"
    assert events[1]["phase"] == "understanding"
    assert events[-2]["type"] == "message.completed" and events[-1]["type"] == "run.completed"
    for event in progress:
        _validator("run-progress").validate(event)
        assert QUESTION not in json.dumps(event)


@pytest.mark.parametrize(("flag", "header"), [(True, None), (True, "0"), (False, "1")])
def test_progress_is_dropped_without_both_opt_ins(
    tmp_path: Path, flag: bool, header: str | None
) -> None:
    events = _stream(tmp_path, flag=flag, header=header)
    assert "run.progress" not in {e["type"] for e in events}
    assert [e["sequence"] for e in events] == list(range(len(events)))


def test_published_progress_example_matches_the_schema() -> None:
    text = (Path(__file__).parents[1] / "contracts" / "examples" / "stream.progress.sse").read_text(
        encoding="utf-8"
    )
    events = parse_sse(text)
    assert [e["sequence"] for e in events] == list(range(len(events)))
    phases = [e["phase"] for e in events if e["type"] == "run.progress"]
    assert phases == ["understanding", "reading", "writing", "verifying"]
    for event in events:
        if event["type"] == "run.progress":
            _validator("run-progress").validate(event)


def test_static_runs_stream_no_progress_even_when_opted_in(tmp_path: Path) -> None:
    with client(tmp_path, ScriptedProvider(output=GOOD), flag_progress_events=True) as c:
        headers = mutation_headers(open_session(c)) | {"X-Assistant-Progress": "1"}
        body = {"content": "Mi tarjeta es 4111 1111 1111 1111"}
        with c.stream("POST", "/api/v1/messages", headers=headers, json=body) as response:
            events = parse_sse("".join(response.iter_text()))
    assert [e["type"] for e in events] == ["run.started", "message.completed", "run.completed"]
    assert [e["sequence"] for e in events] == [0, 1, 2]

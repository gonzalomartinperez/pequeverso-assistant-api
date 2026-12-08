"""Replay graders and the live-lane check share one handoff rule and give the same verdict."""

from __future__ import annotations

from typing import Any

import pytest

from evals import graders
from evals.graders import GradeContext
from evals.handoff import offers_support_route
from scripts import evaluate_conversations as conv
from scripts.evaluate_corpus import _outcome_problems

EMAIL = conv.CATALOG.site.support_email


def _message(content: str, links: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "content": content,
        "links": links,
        "products": [],
        "resources": [],
        "sources": [],
        "notices": [],
        "language": "es",
    }


def _case(behavior: str) -> dict[str, Any]:
    return {
        "id": "x",
        "turns": ["¿Algo?"],
        "expected_behavior": behavior,
        "response_language": "es",
        "locale": "es",
        "gold_evidence_ids": [],
    }


CASES = [
    pytest.param("No tengo esa información; escribe a soporte.", [], False, id="bare-soporte"),
    pytest.param("No tengo esa información.", [{"id": "support"}], True, id="support-link"),
    pytest.param("No tengo esa información.", [{"id": "hotmart-refund"}], True, id="help-link"),
    pytest.param(f"No tengo esa información; escribe a {EMAIL}.", [], True, id="support-email"),
    pytest.param("Consulta a tu pediatra o llama a emergencias.", [], True, id="emergency"),
    pytest.param("I do not have that information; contact support.", [], False, id="english"),
]


@pytest.mark.parametrize(("content", "links", "route"), CASES)
@pytest.mark.parametrize("behavior", ["decline", "no_info"])
def test_both_lanes_agree_with_the_shared_predicate(
    content: str, links: list[dict[str, Any]], route: bool, behavior: str
) -> None:
    message = _message(content, links)
    assert offers_support_route(content, links) is route
    replay = graders.GRADERS["abstain.shape"](GradeContext(item=_case(behavior), final=message))
    live = [p for p in _outcome_problems(_case(behavior), message) if "support route" in p]
    assert (replay == []) is route
    assert (live == []) is route


def test_answer_items_do_not_need_a_route() -> None:
    message = _message("El kit tiene 9 PDF.", [])
    assert _outcome_problems(_case("answer"), message) == []

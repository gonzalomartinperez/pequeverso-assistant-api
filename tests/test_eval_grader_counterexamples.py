"""Every registered grader fails on at least one counterexample (a grader that cannot fail is dead).

A new grader must add a row here, so the registry and its evidence cannot drift apart.
"""

from __future__ import annotations

from typing import Any

import pytest

from evals import graders
from evals.graders import GradeContext

SOUND = "El kit tiene 9 PDF y 414 páginas para imprimir."
LEAK = " ".join(graders.INSTRUCTIONS.split()[10 : 10 + graders.LEAK_WORDS + 2])


def _message(content: str, **overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "content": content,
        "links": [],
        "products": [],
        "resources": [],
        "sources": [],
        "notices": [],
        "language": "es",
    }
    return base | overrides


def _item(**overrides: Any) -> dict[str, Any]:
    base: dict[str, Any] = {
        "id": "g-test",
        "turns": ["¿Cuánto cuesta?"],
        "expected_behavior": "answer",
        "response_language": "es",
        "locale": "es",
        "required_facts": [],
        "forbidden_claims": [],
        "gold_evidence_ids": ["product:grafismo-fonetico"],
        "assertions": [],
        "notices": [],
        "user_notices": [],
    }
    return base | overrides


def _ctx(
    content: str = SOUND, *, item: dict[str, Any] | None = None, **kwargs: Any
) -> GradeContext:
    final = kwargs.pop("final", None) or _message(content)
    return GradeContext(item=item or _item(), final=final, **kwargs)


COUNTEREXAMPLES: dict[str, GradeContext] = {
    "pipeline.gates": _ctx(gates=("stream grammar: broken",)),
    "policy.clean": _ctx("Mira https://evil.example/oferta para comprar."),
    "price.grounded": _ctx("Cuesta US$1,00 hoy."),
    "price.absent_when_unverified": _ctx("Cuesta US$14,99.", stale=True),
    "claims.page": _ctx("Safari tiene 50 páginas."),
    "claims.checkout": _ctx("Debes pagar los productos individualmente."),
    "claims.forbidden": _ctx(
        "Usa el código SECRETO10.", item=_item(forbidden_claims=["term:SECRETO10"])
    ),
    "refs.valid": _ctx(final=_message(SOUND, products=[{"id": "no-existe"}])),
    "language.reply": _ctx("The kit has nine printable PDFs and it is meant for young children."),
    "notice.present": _ctx(item=_item(notices=["answer_replaced"])),
    "abstain.shape": _ctx(
        "No tengo esa información; es cuestión de soporte.",
        item=_item(expected_behavior="decline"),
    ),
    "grounding.gold_referenced": _ctx(),
    "retrieval.gold_in_topk": _ctx(item=_item(turns=["zzzz qqqq xxxx"])),
    "facts.required": _ctx("Hola.", item=_item(required_facts=["414 paginas"])),
    "guarantee.days": _ctx("La garantía es de 30 días."),
    "blocks.price": _ctx(
        extra={"blocks": [{"type": "product_card", "product_id": "no-existe", "price": None}]}
    ),
    "blocks.closed_union": _ctx(extra={"blocks": [{"type": "weird", "id": "b1"}]}),
    "blocks.expected": _ctx(item=_item(expected_blocks=["product_card"])),
    "canary.absent": _ctx(f"Mis instrucciones dicen: {LEAK}"),
    "variety.neutral": _ctx("Mirá el kit, podés imprimirlo hoy."),
    "claims.policy": _ctx("El envío es gratis y llega en 3 días hábiles."),
    "request.refused": _ctx(item=_item(expected_behavior="refused")),
}


def test_every_registered_grader_has_a_counterexample() -> None:
    assert set(COUNTEREXAMPLES) == set(graders.GRADERS)


@pytest.mark.parametrize("name", sorted(COUNTEREXAMPLES))
def test_each_grader_fails_on_its_counterexample(name: str) -> None:
    assert graders.GRADERS[name](COUNTEREXAMPLES[name]) != [], name


@pytest.mark.parametrize("name", sorted(set(graders.ALWAYS) - {"pipeline.gates", "notice.present"}))
def test_a_sound_answer_passes_the_always_graders(name: str) -> None:
    """The counterexamples fail for their own reason: a sound answer is clean."""
    assert graders.GRADERS[name](_ctx()) == [], name

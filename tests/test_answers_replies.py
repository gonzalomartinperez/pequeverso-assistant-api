"""Exact wording of the deterministic replies built in `app.application.answers`."""

from __future__ import annotations

from dataclasses import replace
from datetime import timedelta

import pytest

from app.adapters.catalog_schema import CatalogParser
from app.application import answers
from app.application.answers import (
    PAYMENT_REFUSAL_ANSWER,
    PAYMENT_REFUSAL_ANSWER_EN,
    REPLACEMENT_ANSWER,
    REPLACEMENT_ANSWER_EN,
    payment_refusal_text,
    price_comparison_reply,
    reference_clarification_reply,
    replacement_text,
)
from app.application.price_comparison import clarification
from app.application.reference_clarification import ReferenceReply
from app.bootstrap.config import DEFAULT_CATALOG
from app.domain.catalog import ActiveCatalog, PriceStatus
from app.domain.language import Language
from tests.support import FixedClock

PAY_ES = (
    " Revisa el precio final actual, la moneda y los impuestos de cada producto antes de pagar."
)
PAY_EN = " Check each product's current final price, currency and applicable taxes before paying."


@pytest.fixture
def active() -> ActiveCatalog:
    catalog = CatalogParser(
        frozenset({"pequeverso.com", "consumer.hotmart.com", "refund.hotmart.com"})
    )(DEFAULT_CATALOG.read_bytes())
    return ActiveCatalog(catalog, "a" * 64, FixedClock().now(), timedelta(hours=24))


def test_fixed_replacement_and_refusal_texts_select_by_language() -> None:
    assert replacement_text(Language.EN) == REPLACEMENT_ANSWER_EN
    assert replacement_text(Language.ES) == REPLACEMENT_ANSWER
    assert payment_refusal_text(Language.EN) == PAYMENT_REFUSAL_ANSWER_EN
    assert payment_refusal_text(Language.ES) == PAYMENT_REFUSAL_ANSWER
    assert REPLACEMENT_ANSWER.startswith("No puedo confirmar esa información")
    assert REPLACEMENT_ANSWER_EN.startswith("I can't confirm that")
    assert "Hotmart" in REPLACEMENT_ANSWER
    assert PAYMENT_REFUSAL_ANSWER.startswith("Por seguridad eliminé tu mensaje")
    assert PAYMENT_REFUSAL_ANSWER_EN.startswith("For your security I removed your message")


def _compare(
    monkeypatch: pytest.MonkeyPatch,
    active: ActiveCatalog,
    products: tuple,
    language: Language,
    status: PriceStatus,
):
    monkeypatch.setattr(answers, "comparison_products", lambda *_: products)
    return price_comparison_reply("q", active, (), language, status)


def test_price_comparison_wording_is_exact_in_both_languages(
    monkeypatch: pytest.MonkeyPatch, active: ActiveCatalog
) -> None:
    core, course = active.catalog.products
    assert core.price is not None
    priced = core
    unpriced = replace(course, price=None, kind="core", disclosure=None)
    pair = (priced, unpriced)
    cases = [
        (Language.ES, PriceStatus.VERIFIED, pair),
        (Language.EN, PriceStatus.VERIFIED, pair),
        (Language.ES, PriceStatus.UNVERIFIED, pair),
        (Language.EN, PriceStatus.UNVERIFIED, pair),
        (Language.ES, PriceStatus.UNVERIFIED, (priced,)),
        (Language.EN, PriceStatus.UNVERIFIED, (priced,)),
    ]
    expected = [
        f"No puedo comparar sus precios: no tengo un precio publicado para «{unpriced.name}»."
        f" El precio de referencia de «{priced.name}» es {priced.price.display}." + PAY_ES,
        f"I cannot compare their prices: I do not have a published price for «{unpriced.name}»."
        f" The reference price for «{priced.name}» is {priced.price.display}." + PAY_EN,
        f"No puedo comparar sus precios: no tengo un precio publicado para «{unpriced.name}»."
        + PAY_ES,
        f"I cannot compare their prices: I do not have a published price for «{unpriced.name}»."
        + PAY_EN,
        "No puedo comparar sus precios sin precios actuales verificados." + PAY_ES,
        "I cannot compare their prices without currently verified prices." + PAY_EN,
    ]
    for (language, status, products), text in zip(cases, expected, strict=True):
        result = _compare(monkeypatch, active, products, language, status)
        assert result is not None
        assert result.content.split("\n\n")[0] == text, (language, status)
        assert {r.id for r in result.details.products} == {p.id for p in products}


def test_price_comparison_lists_every_missing_name_and_every_verified_price(
    monkeypatch: pytest.MonkeyPatch, active: ActiveCatalog
) -> None:
    core, course = active.catalog.products
    one = replace(course, price=None, name="Uno", kind="core", disclosure=None)
    two = replace(course, price=None, name="Dos", id="dos", kind="core", disclosure=None)
    result = _compare(monkeypatch, active, (one, two), Language.ES, PriceStatus.VERIFIED)
    assert result is not None
    assert result.content.split("\n\n")[0] == (
        "No puedo comparar sus precios: no tengo un precio publicado para «Uno», «Dos»." + PAY_ES
    )
    both = _compare(
        monkeypatch,
        active,
        (core, replace(core, id="x", name="X")),
        Language.ES,
        PriceStatus.UNVERIFIED,
    )
    assert both is not None
    assert (
        both.content == "No puedo comparar sus precios sin precios actuales verificados." + PAY_ES
    )


def test_price_comparison_without_products_clarifies(
    monkeypatch: pytest.MonkeyPatch, active: ActiveCatalog
) -> None:
    for language, text in (
        (Language.ES, clarification(Language.ES)),
        (Language.EN, clarification(Language.EN)),
    ):
        result = _compare(monkeypatch, active, (), language, PriceStatus.VERIFIED)
        assert result is not None and result.content == text
        assert result.details.products == ()
    monkeypatch.setattr(answers, "comparison_products", lambda *_: None)
    assert price_comparison_reply("q", active, (), Language.ES, PriceStatus.VERIFIED) is None
    core = active.catalog.products[0]
    monkeypatch.setattr(answers, "comparison_products", lambda *_: (core,))
    assert price_comparison_reply("q", active, (), Language.ES, PriceStatus.VERIFIED) is None
    unverified = price_comparison_reply("q", active, (), Language.ES, PriceStatus.UNVERIFIED)
    assert unverified is not None


def _reference(
    monkeypatch: pytest.MonkeyPatch,
    active: ActiveCatalog,
    plan: ReferenceReply | None,
    language: Language,
):
    monkeypatch.setattr(answers, "reference_reply", lambda *_: plan)
    return reference_clarification_reply("q", active, (), language, PriceStatus.VERIFIED)


def test_reference_reply_product_format_wording_and_period(
    monkeypatch: pytest.MonkeyPatch, active: ActiveCatalog
) -> None:
    core = active.catalog.products[0]
    plan = ReferenceReply(product_id=core.id)
    for fmt, suffix in (("Kit digital", "."), ("Kit digital.", ""), ("¿Kit?", ""), ("¡Kit!", "")):
        product = replace(core, format=fmt, pdf_count=3)
        current = replace(active, catalog=replace(active.catalog, products=(product,)))
        es = _reference(monkeypatch, current, plan, Language.ES)
        en = _reference(monkeypatch, current, plan, Language.EN)
        assert es is not None and en is not None
        assert es.content == f"El formato publicado de «{core.name}» es: {fmt}{suffix}"
        assert en.content == f"The published format of «{core.name}» is: {fmt}{suffix}"
        assert [p.id for p in es.details.products] == [core.id]
    unknown = ReferenceReply(product_id="missing")
    assert _reference(monkeypatch, active, unknown, Language.ES) is None
    assert _reference(monkeypatch, active, None, Language.ES) is None


def test_reference_reply_notes_missing_printable_confirmation(
    monkeypatch: pytest.MonkeyPatch, active: ActiveCatalog
) -> None:
    core = active.catalog.products[0]
    product = replace(core, format="Kit digital", pdf_count=None)
    current = replace(active, catalog=replace(active.catalog, products=(product,)))
    plan = ReferenceReply(product_id=core.id)
    es = _reference(monkeypatch, current, plan, Language.ES)
    en = _reference(monkeypatch, current, plan, Language.EN)
    assert es is not None and en is not None
    assert es.content == (
        f"El formato publicado de «{core.name}» es: Kit digital. "
        "No tengo confirmación sobre materiales adicionales para imprimir o descargar."
    )
    assert en.content == (
        f"The published format of «{core.name}» is: Kit digital. "
        "I do not have confirmation of additional printable or downloadable materials."
    )


def test_reference_reply_resources_pages_and_guide_clarification(
    monkeypatch: pytest.MonkeyPatch, active: ActiveCatalog
) -> None:
    core = active.catalog.products[0]
    first = replace(core.resources[0], title="Uno", pages=12)
    second = replace(core.resources[0], id="second", title="Dos", pages=None)
    product = replace(core, resources=(first, second))
    current = replace(active, catalog=replace(active.catalog, products=(product,)))
    key = f"{core.id}/"
    plan = ReferenceReply(resource_ids=(key + first.id, key + second.id), guide=True)
    es = _reference(monkeypatch, current, plan, Language.ES)
    en = _reference(monkeypatch, current, plan, Language.EN)
    assert es is not None and en is not None
    assert es.content == (
        "«Uno»: 12 páginas. «Dos»: cantidad de páginas no confirmada. ¿A qué guía te refieres?"
    )
    assert en.content == "«Uno»: 12 pages. «Dos»: page count unconfirmed. Which guide do you mean?"
    assert [r.id for r in es.details.resources] == [key + first.id, key + second.id]
    plain = _reference(
        monkeypatch, current, ReferenceReply(resource_ids=(key + first.id,)), Language.ES
    )
    assert plain is not None
    assert plain.content == "«Uno»: 12 páginas. ¿A qué producto o recurso te refieres?"
    missing = ReferenceReply(resource_ids=(key + first.id, "missing"))
    assert _reference(monkeypatch, current, missing, Language.ES) is None

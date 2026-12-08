"""Money guarantees of embedding accounting: exact reservations, charges, bounds and refusals."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

import pytest

from app.application.embedding_budget import SharedEmbeddingAccounting
from app.domain.budget import BudgetPolicy, Usage
from app.domain.errors import FailureCode, RejectedError
from app.domain.knowledge import EmbeddingPurpose

PER_MILLION = Decimal(2)  # USD per million tokens: exactly 2 micro-USD per token


class Clock:
    def now(self) -> datetime:
        return datetime(2026, 10, 17, 12, 30, tzinfo=UTC)


class RecordingLedger:
    def __init__(self, accept: bool = True) -> None:
        self.accept = accept
        self.calls: list[tuple[str, tuple[Any, ...]]] = []

    async def reserve(self, *args: Any) -> bool:
        self.calls.append(("reserve", args))
        return self.accept

    async def settle(self, *args: Any) -> None:
        self.calls.append(("settle", args))

    async def mark_unreported(self, *args: Any) -> None:
        self.calls.append(("mark_unreported", args))


def _accounting(ledger: RecordingLedger) -> SharedEmbeddingAccounting:
    policy = BudgetPolicy(1000, Decimal(0), 1000)
    return SharedEmbeddingAccounting(ledger, Clock(), policy, PER_MILLION)  # type: ignore[arg-type]


def test_reservation_is_the_worst_case_cost_of_the_bound_and_the_smallest_bound_is_allowed() -> (
    None
):
    ledger = RecordingLedger()
    accounting = _accounting(ledger)
    one = asyncio.run(accounting.reserve(1, EmbeddingPurpose.QUERY))
    many = asyncio.run(accounting.reserve(500, EmbeddingPurpose.INDEX))
    (_, first), (_, second) = ledger.calls
    assert first[0] == one and first[1] == 2  # 1 token * 2 micro-USD
    assert second[0] == many and second[1] == 1000
    assert first[2:4] == ("2026-10", "2026-10-17")  # month and day buckets from the clock


@pytest.mark.parametrize("bound", [0, -1, True, 1.5, "10"])
def test_reservation_needs_a_positive_integer_token_bound(bound: Any) -> None:
    ledger = RecordingLedger()
    with pytest.raises(
        ValueError, match=r"^embedding reservation requires a positive token bound$"
    ):
        asyncio.run(_accounting(ledger).reserve(bound, EmbeddingPurpose.QUERY))
    assert ledger.calls == []  # nothing is reserved on a refused request


def test_an_unknown_purpose_is_refused_before_touching_the_ledger() -> None:
    ledger = RecordingLedger()
    with pytest.raises(TypeError, match=r"^unknown embedding purpose$"):
        asyncio.run(_accounting(ledger).reserve(10, "query"))  # type: ignore[arg-type]
    assert ledger.calls == []


def test_operation_ids_carry_the_purpose_and_are_unique() -> None:
    ledger = RecordingLedger()
    accounting = _accounting(ledger)
    ids = [asyncio.run(accounting.reserve(1, EmbeddingPurpose.INDEX)) for _ in range(3)]
    ids.append(asyncio.run(accounting.reserve(1, EmbeddingPurpose.QUERY)))
    assert len(set(ids)) == 4
    assert all(i.startswith("embedding:index:") for i in ids[:3])
    assert ids[3].startswith("embedding:query:")


def test_over_budget_reservation_is_rejected_with_the_budget_code() -> None:
    accounting = _accounting(RecordingLedger(accept=False))
    with pytest.raises(RejectedError) as raised:
        asyncio.run(accounting.reserve(10, EmbeddingPurpose.QUERY))
    assert raised.value.code is FailureCode.BUDGET_EXHAUSTED


def test_settle_charges_exact_usage_with_no_output_tokens_and_the_embedding_model() -> None:
    ledger = RecordingLedger()
    accounting = _accounting(ledger)
    operation = asyncio.run(accounting.reserve(100, EmbeddingPurpose.INDEX))
    asyncio.run(accounting.settle(operation, 40))
    asyncio.run(accounting.settle(operation, 0))  # zero tokens is a valid report
    (_, _), (_, charged), (_, zero) = ledger.calls
    assert charged == (operation, 80, Usage(40, 0), "text-embedding-3-small")
    assert zero == (operation, 0, Usage(0, 0), "text-embedding-3-small")


@pytest.mark.parametrize("tokens", [-1, True, 2.5, "7", None])
def test_settle_refuses_a_bad_token_count(tokens: Any) -> None:
    ledger = RecordingLedger()
    accounting = _accounting(ledger)
    operation = asyncio.run(accounting.reserve(100, EmbeddingPurpose.INDEX))
    ledger.calls.clear()
    with pytest.raises(ValueError, match=r"^embedding usage requires a nonnegative token count$"):
        asyncio.run(accounting.settle(operation, tokens))
    assert ledger.calls == []


@pytest.mark.parametrize(
    "operation",
    [
        "generation",
        "embedding:index:xyz",
        "embedding:other:" + "a" * 32,
        "embedding:query:" + "A" * 32,
        "embedding:index:" + "a" * 32 + "\n",
        "x" + "embedding:index:" + "a" * 32,
    ],
)
def test_only_embedding_operation_ids_can_be_settled_or_marked(operation: str) -> None:
    ledger = RecordingLedger()
    accounting = _accounting(ledger)
    with pytest.raises(ValueError, match=r"^not an embedding operation$"):
        asyncio.run(accounting.settle(operation, 1))
    with pytest.raises(ValueError, match=r"^not an embedding operation$"):
        asyncio.run(accounting.mark_unreported(operation))
    assert ledger.calls == []


def test_mark_unreported_forwards_the_same_operation_id() -> None:
    ledger = RecordingLedger()
    accounting = _accounting(ledger)
    operation = asyncio.run(accounting.reserve(5, EmbeddingPurpose.QUERY))
    asyncio.run(accounting.mark_unreported(operation))
    assert ledger.calls[-1] == ("mark_unreported", (operation,))

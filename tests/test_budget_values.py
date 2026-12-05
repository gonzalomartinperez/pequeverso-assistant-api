"""Exact behaviour of the integer micro-dollar spend policy (boundaries and messages)."""

from __future__ import annotations

from decimal import Decimal

import pytest

from app.domain.budget import (
    MICRO,
    PER_MILLION,
    BudgetPolicy,
    Pricing,
    Usage,
    cost_micro,
    from_micro,
    to_micro,
    worst_case_micro,
)

D = Decimal


def _pricing(inp: str = "1", cached: str = "2", write: str = "3", out: str = "5") -> Pricing:
    return Pricing(D(inp), D(cached), D(write), D(out))


def test_micro_constants_and_conversions_round_up() -> None:
    assert D(1_000_000) == MICRO
    assert D(1_000_000) == PER_MILLION
    assert to_micro(D("1")) == 1_000_000
    assert to_micro(D("0.0000001")) == 1
    assert to_micro(D("0.0000011")) == 2
    assert to_micro(D(0)) == 0
    assert from_micro(1_500_000) == D("1.5")
    assert from_micro(1) == D("0.000001")


@pytest.mark.parametrize("field", ["input", "cached_input", "cache_write", "output"])
def test_pricing_rejects_negative_and_non_finite_per_field(field: str) -> None:
    base = {"input": D(1), "cached_input": D(1), "cache_write": D(1), "output": D(1)}
    for bad in (D(-1), D("NaN"), D("Infinity")):
        with pytest.raises(
            ValueError, match=f"^pricing\\.{field} must be a finite, non-negative amount$"
        ):
            Pricing(**{**base, field: bad})
    assert getattr(Pricing(**{**base, field: D(0)}), field) == D(0)


def test_usage_validation_boundaries_and_messages() -> None:
    assert Usage(0, 0).reasoning_tokens == 0
    Usage(10, 5, cached_input_tokens=6, cache_write_tokens=4, reasoning_tokens=5)
    for kwargs in (
        {"input_tokens": -1, "output_tokens": 0},
        {"input_tokens": 0, "output_tokens": -1},
        {"input_tokens": 5, "output_tokens": 0, "cached_input_tokens": -1},
        {"input_tokens": 5, "output_tokens": 0, "cache_write_tokens": -1},
        {"input_tokens": 5, "output_tokens": 5, "reasoning_tokens": -1},
    ):
        with pytest.raises(ValueError, match=r"^token counts cannot be negative$"):
            Usage(**kwargs)
    with pytest.raises(ValueError, match=r"^reasoning tokens are part of the output tokens$"):
        Usage(1, 1, reasoning_tokens=2)
    with pytest.raises(
        ValueError, match=r"^cached and cache-write tokens are part of the input tokens$"
    ):
        Usage(10, 0, cached_input_tokens=6, cache_write_tokens=5)
    with pytest.raises(ValueError, match=r"cached and cache-write"):
        Usage(10, 0, cached_input_tokens=11)
    with pytest.raises(ValueError, match=r"cached and cache-write"):
        Usage(10, 0, cache_write_tokens=11)


def test_cost_micro_prices_each_token_class_separately() -> None:
    pricing = _pricing("1", "2", "3", "5")
    # 1M tokens of one class at a time: cost equals the USD-per-million rate.
    assert cost_micro(Usage(1_000_000, 0), pricing) == 1_000_000
    assert cost_micro(Usage(1_000_000, 0, cached_input_tokens=1_000_000), pricing) == 2_000_000
    assert cost_micro(Usage(1_000_000, 0, cache_write_tokens=1_000_000), pricing) == 3_000_000
    assert cost_micro(Usage(0, 1_000_000), pricing) == 5_000_000
    mixed = Usage(100, 40, cached_input_tokens=30, cache_write_tokens=20, reasoning_tokens=10)
    # (50*1 + 30*2 + 20*3 + 40*5) / 1e6 USD = 370e-6 USD -> 370 micro
    assert cost_micro(mixed, pricing) == 370
    assert cost_micro(Usage(0, 0), pricing) == 0
    assert cost_micro(Usage(1, 0), pricing) == 1  # rounds up, never down


def test_worst_case_uses_dearest_input_rate_and_output() -> None:
    assert worst_case_micro(1_000_000, 0, _pricing("1", "2", "3", "5")) == 3_000_000
    assert worst_case_micro(1_000_000, 0, _pricing("4", "2", "3", "5")) == 4_000_000
    assert worst_case_micro(0, 1_000_000, _pricing("1", "2", "3", "5")) == 5_000_000
    assert worst_case_micro(200, 100, _pricing("1", "2", "3", "5")) == 1100
    assert worst_case_micro(1, 0, _pricing("1", "2", "3", "5")) == 3


def test_policy_validation_and_cutoffs() -> None:
    for monthly, daily in ((0, 1), (1, 0), (-1, 1), (1, -1)):
        with pytest.raises(ValueError, match=r"^budget limits must be positive$"):
            BudgetPolicy(monthly, D("0.1"), daily)
    for margin in (D("-0.01"), D(1), D("1.5")):
        with pytest.raises(ValueError, match=r"^safety margin must be in \[0, 1\)$"):
            BudgetPolicy(100, margin, 100)
    BudgetPolicy(1, D(0), 1)
    BudgetPolicy(1, D("0.999"), 1)
    policy = BudgetPolicy(1_000, D("0.25"), 900)
    assert policy.monthly_cutoff_micro == 750
    assert policy.daily_cutoff_micro == 750  # limited by the monthly cutoff
    assert BudgetPolicy(1_000, D("0.25"), 500).daily_cutoff_micro == 500
    assert BudgetPolicy(1_000, D(0), 1_000).monthly_cutoff_micro == 1_000
    assert BudgetPolicy(999, D("0.5"), 999).monthly_cutoff_micro == 499  # truncates


def test_allows_is_inclusive_at_each_cutoff_and_checks_both() -> None:
    policy = BudgetPolicy(1_000, D("0.2"), 500)  # monthly cutoff 800, daily cutoff 500
    assert policy.allows(month_spent=700, day_spent=400, reservation=100)
    assert not policy.allows(month_spent=701, day_spent=400, reservation=100)
    assert not policy.allows(month_spent=700, day_spent=401, reservation=100)
    assert not policy.allows(month_spent=0, day_spent=0, reservation=801)
    assert policy.allows(month_spent=0, day_spent=0, reservation=500)
    assert not policy.allows(month_spent=0, day_spent=0, reservation=501)
    assert policy.allows(month_spent=0, day_spent=0, reservation=0)

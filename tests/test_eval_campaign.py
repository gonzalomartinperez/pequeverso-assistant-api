"""Offline live-campaign harness: 3-trial accounting, partial failure and spend stop (no real calls)."""

from __future__ import annotations

import pytest

from evals import campaign, runner, schema

ITEMS = [i for i in schema.load() if i["status"] == "active"][:3]
CALLS_PER_TRIAL = {item["id"]: len(item["turns"]) for item in ITEMS}


def _provider(**kwargs: object) -> campaign.SyntheticProvider:
    return campaign.SyntheticProvider(runner.CASSETTES, **kwargs)  # type: ignore[arg-type]


def test_three_trial_accounting_passes_every_item_and_charges_each_call() -> None:
    provider = _provider(cost_per_call_micro_usd=1_000)
    report = campaign.run_campaign(ITEMS, provider, cap_micro_usd=10**9, reserve_micro_usd=10_000)
    per_trial = sum(CALLS_PER_TRIAL.values())
    assert report["trials"] == 3
    assert report["trial_results"] == 3 * len(ITEMS)
    assert report["pass_pow_k_items"] == len(ITEMS)
    assert report["pass_pow_k"] == 1.0
    assert report["model_calls"] == 3 * per_trial
    assert report["spent_micro_usd"] == 3 * per_trial * 1_000
    assert report["stop_reason"] is None
    assert report["incomplete_items"] == 0


def test_a_provider_failure_fails_that_trial_and_the_campaign_continues() -> None:
    first = ITEMS[0]["id"]
    provider = _provider(fail_calls=frozenset({2}))  # the second call: trial 2 of the first item
    report = campaign.run_campaign(ITEMS, provider, cap_micro_usd=10**9, reserve_micro_usd=1)
    assert report["failed_trials"] == 1
    assert report["errored_trials"] == 1
    assert report["failed_items"] == [first]
    assert report["pass_pow_k_items"] == len(ITEMS) - 1
    assert report["complete_items"] == len(ITEMS)  # the failed trial still counted as run
    assert report["stop_reason"] is None


def test_the_spend_cap_stops_before_it_is_crossed_and_leaves_items_incomplete() -> None:
    provider = _provider(cost_per_call_micro_usd=1_000)
    cap = 4_000  # affords four single-call trials
    report = campaign.run_campaign(ITEMS, provider, cap_micro_usd=cap, reserve_micro_usd=1_000)
    assert report["stop_reason"] == "spend_cap"
    assert report["spent_micro_usd"] <= cap
    assert report["incomplete_items"] >= 1
    assert report["pass_pow_k_items"] < len(ITEMS)  # an incomplete item never counts as passed


@pytest.mark.parametrize("cap", [0, 500])
def test_a_cap_below_one_trial_runs_nothing(cap: int) -> None:
    provider = _provider(cost_per_call_micro_usd=1_000)
    report = campaign.run_campaign(ITEMS, provider, cap_micro_usd=cap, reserve_micro_usd=1_000)
    assert report["trial_results"] == 0
    assert report["model_calls"] == 0
    assert report["stop_reason"] == "spend_cap"
    assert report["pass_pow_k"] == 0.0

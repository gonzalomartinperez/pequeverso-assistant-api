"""Offline harness for the pre-release live campaign: k trials per item, pass^k, a hard spend stop.

The live lane (`docs/master-plan/assistant-quality.md` section 8) runs every golden item k = 3
times and passes only if every trial of every item passes (pass^k). Running it needs owner
authorization and spend, so this module holds only the orchestration and accounting, and is tested
with a synthetic provider that replays authored cassettes, charges a fixed cost per model call and
can fail on demand. It never reads a key and never calls a real provider; the paid wiring stays
gated (G3).
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Protocol

from evals import runner
from evals.cassette import ReplayProvider

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator

    from app.ai.provider import ModelChunk, ModelRequest

TRIALS = 3


class Metered(Protocol):
    """A provider that reports what it has charged so far, in micro-USD."""

    spent_micro_usd: int


@dataclass
class SyntheticProvider(ReplayProvider):
    """Replay authored cassettes with a fixed synthetic cost per call and injectable failures."""

    cost_per_call_micro_usd: int = 1_000
    fail_calls: frozenset[int] = frozenset()
    """1-based indexes of model calls (across the whole campaign) that raise a provider error."""
    calls: int = 0
    spent_micro_usd: int = 0

    @property
    def model(self) -> str:
        """Return the provider name reported in run metrics."""
        return "synthetic-campaign"

    async def stream(self, request: ModelRequest) -> AsyncGenerator[ModelChunk]:
        """Charge the call, fail when scheduled, otherwise replay the cassette."""
        self.calls += 1
        self.spent_micro_usd += self.cost_per_call_micro_usd  # a failed call is still billed
        if self.calls in self.fail_calls:
            raise ConnectionError("synthetic provider failure")
        async for chunk in super().stream(request):
            yield chunk


@dataclass
class ItemTrials:
    """The trials one item ran: pass or fail per trial, with the problems of failed ones."""

    item_id: str
    results: list[bool] = field(default_factory=list)
    problems: list[dict[str, list[str]]] = field(default_factory=list)

    def complete(self, trials: int) -> bool:
        """Return whether every planned trial ran."""
        return len(self.results) >= trials

    def passed(self, trials: int) -> bool:
        """Return whether all planned trials ran and all passed."""
        return self.complete(trials) and all(self.results)


def run_campaign(
    items: list[dict[str, Any]],
    provider: SyntheticProvider,
    *,
    trials: int = TRIALS,
    cap_micro_usd: int,
    reserve_micro_usd: int,
) -> dict[str, Any]:
    """Run each item `trials` times, item by item, stopping before a trial the cap cannot cover.

    A trial is skipped (and the campaign stops with `stop_reason == "spend_cap"`) when the money
    already spent plus the per-trial reserve would exceed the cap, so the cap is never crossed.
    A provider failure fails that trial (`errored_trials`) and the campaign continues. An item
    that did not run all its trials is incomplete and never counts as passed.
    """
    records = {item["id"]: ItemTrials(item["id"]) for item in items}
    stop_reason: str | None = None
    errored = 0
    for item in items:
        for _ in range(trials):
            if provider.spent_micro_usd + reserve_micro_usd > cap_micro_usd:
                stop_reason = "spend_cap"
                break
            result = runner.run_items([item], provider)[0]
            record = records[item["id"]]
            record.results.append(result["passed"])
            if not result["passed"]:
                record.problems.append(result["problems"])
                if any("no final message" in p for ps in result["problems"].values() for p in ps):
                    errored += 1
        if stop_reason:
            break
    complete = [r for r in records.values() if r.complete(trials)]
    passed = [r for r in records.values() if r.passed(trials)]
    return {
        "trials": trials,
        "items": len(items),
        "complete_items": len(complete),
        "incomplete_items": len(items) - len(complete),
        "pass_pow_k_items": len(passed),
        "pass_pow_k": len(passed) / len(items) if items else 0.0,
        "trial_results": sum(len(r.results) for r in records.values()),
        "failed_trials": sum(not ok for r in records.values() for ok in r.results),
        "errored_trials": errored,
        "model_calls": provider.calls,
        "spent_micro_usd": provider.spent_micro_usd,
        "cap_micro_usd": cap_micro_usd,
        "stop_reason": stop_reason,
        "failed_items": sorted(
            r.item_id for r in records.values() if r.complete(trials) and not r.passed(trials)
        ),
    }

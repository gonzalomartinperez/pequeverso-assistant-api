"""Perf baseline derivation: only with enough real samples, never raised."""

from __future__ import annotations

import json
from pathlib import Path

from scripts import perf_baseline as pb

ROOT = Path(__file__).resolve().parents[1]


def sample(ttfe: float, gap: float, ttfd: float | None = None) -> dict[str, float]:
    report: dict[str, object] = {
        "ttfe_seconds": {"p95": ttfe},
        "gap_seconds": {"p95": gap},
    }
    if ttfd is not None:
        report["ttfd_seconds"] = {"p95": ttfd}
    return pb.extract(report)  # type: ignore[arg-type]


def test_extract_skips_missing_first_delta_distribution() -> None:
    assert set(sample(0.2, 0.05)) == {"ttfe_p95_seconds", "gap_p95_seconds"}
    assert "ttfd_p95_seconds" in sample(0.2, 0.05, 0.3)


def test_fewer_than_ten_samples_never_enable_a_baseline() -> None:
    derived = pb.derive([sample(0.2, 0.05)] * 9)
    assert not any(info["enabled"] for info in derived.values())
    assert pb.apply({"a": 1}, derived) == {"a": 1}


def test_ten_samples_enable_the_worst_observed_value() -> None:
    samples = [sample(0.1 + i / 100, 0.05) for i in range(10)]
    derived = pb.derive(samples)
    assert derived["ttfe_p95_seconds"] == {
        "samples": 10,
        "worst": 0.19,
        "baseline": 0.2375,
        "enabled": True,
    }
    assert derived["ttfd_p95_seconds"]["enabled"] is False
    assert pb.apply({}, derived)["ttfe_p95_seconds"] == 0.2375
    assert 0.2375 * 1.2 >= 1.5 * 0.19 - 1e-9  # scorecard budget is at least 1.5x the worst run


def test_an_existing_baseline_never_rises() -> None:
    derived = pb.derive([sample(0.5, 0.05)] * 10)
    assert pb.apply({"ttfe_p95_seconds": 0.3}, derived)["ttfe_p95_seconds"] == 0.3


def test_committed_baselines_stay_below_the_absolute_limits() -> None:
    perf = json.loads((ROOT / "ratchets/perf.json").read_text())
    assert perf["ttfe_p95_seconds"] * 1.2 >= 1.5 * 0.2782  # worst observed p95
    assert perf["gap_p95_seconds"] * 1.2 >= 1.5 * 0.0755
    assert perf["ttfe_p95_seconds"] * 1.2 < 1.5 and perf["gap_p95_seconds"] * 1.2 < 0.5
    assert "ttfd_p95_seconds" not in perf  # only one scheduled run reports it

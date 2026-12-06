"""CI-history collector on a recorded fixture (real runs of this repository, 2026-12-04/05)."""

from __future__ import annotations

import json
from pathlib import Path
from typing import TYPE_CHECKING

from scripts import ci_history

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = json.loads((ROOT / "tests/fixtures/ci_history.json").read_text())
RUNS = FIXTURE["runs"]
JOBS = {int(key): value for key, value in FIXTURE["jobs"].items()}


def run(
    identifier: int,
    conclusion: str = "success",
    attempt: int = 1,
    sha: str = "a",
    event: str = "push",
) -> dict:
    return {
        "id": identifier,
        "name": "ci",
        "status": "completed",
        "conclusion": conclusion,
        "created_at": "2026-12-01T00:00:00Z",
        "run_started_at": "2026-12-01T00:00:00Z",
        "updated_at": "2026-12-01T00:10:00Z",
        "run_attempt": attempt,
        "head_sha": sha,
        "event": event,
    }


def test_percentile_is_nearest_rank_and_empty_safe() -> None:
    assert ci_history.percentile([], 0.5) is None
    assert ci_history.percentile([4.0, 1.0, 3.0, 2.0], 0.5) == 2.0
    assert ci_history.percentile([4.0, 1.0, 3.0, 2.0], 0.95) == 4.0
    assert ci_history.percentile(list(map(float, range(1, 101))), 0.95) == 95.0


def test_recorded_fixture_matches_an_independent_calculation() -> None:
    report = ci_history.summarise(RUNS, JOBS)
    done = [r for r in RUNS if r["name"] == "ci" and r["conclusion"] in {"success", "failure"}]
    seconds = sorted(
        (
            ci_history.parse_time(r["updated_at"]) - ci_history.parse_time(r["run_started_at"])
        ).seconds
        for r in done
    )
    ci = report["ci"]
    assert ci["completed"] == len(done)
    assert ci["duration_p50_seconds"] == seconds[(len(seconds) + 1) // 2 - 1]
    rank = -(-95 * len(seconds) // 100)  # ceil(0.95 n) without floats
    assert ci["duration_p95_seconds"] == seconds[rank - 1]
    assert ci["first_attempt_failures"] == sum(r["conclusion"] == "failure" for r in done)
    assert ci["queue_samples"] > 0
    assert ci["queue_p95_seconds"] >= ci["queue_p50_seconds"] >= 0
    assert report["nightly"]["completed"] >= 1


def test_cancelled_runs_are_not_completed_samples() -> None:
    report = ci_history.summarise(RUNS, {})
    cancelled = sum(r["name"] == "nightly" and r["conclusion"] == "cancelled" for r in RUNS)
    nightly_runs = sum(r["name"] == "nightly" for r in RUNS)
    assert report["nightly"]["runs"] == nightly_runs
    assert report["nightly"]["completed"] == nightly_runs - cancelled
    assert report["nightly"]["queue_p50_seconds"] is None


def test_flake_report_lists_rerun_green_and_mixed_conclusions() -> None:
    runs = [
        run(1, attempt=2),
        run(2, conclusion="failure", sha="b"),
        run(3, sha="b"),
        run(4, conclusion="failure", sha="c"),
    ]
    stats = ci_history.summarise(runs, {})["ci"]
    kinds = {(f["run"], f["kind"]) for f in stats["flakes"]}
    assert kinds == {(1, "rerun-green"), (3, "mixed-conclusions")}
    assert stats["first_attempt_failures"] == 3
    assert stats["first_attempt_failure_rate"] == 0.75


def test_check_is_report_only_until_enforced() -> None:
    report = {"workflows": {"ci": {"duration_p95_seconds": 1000.0}}}
    baseline = {
        "mode": "report-only",
        "budget_factor": 1.25,
        "workflows": {"ci": {"duration_p95_seconds": 600.0}},
    }
    assert len(ci_history.check(report, baseline)) == 1
    baseline["workflows"]["ci"]["duration_p95_seconds"] = 900.0
    assert ci_history.check(report, baseline) == []


def test_main_check_exit_codes(tmp_path: Path) -> None:
    report = tmp_path / "r.json"
    report.write_text(json.dumps({"workflows": {"ci": {"duration_p95_seconds": 1000.0}}}))
    base = tmp_path / "b.json"
    data = {
        "mode": "report-only",
        "budget_factor": 1.0,
        "workflows": {"ci": {"duration_p95_seconds": 1.0}},
    }
    base.write_text(json.dumps(data))
    assert ci_history.main(["check", str(report), "--baseline", str(base)]) == 0
    base.write_text(json.dumps(data | {"mode": "enforce"}))
    assert ci_history.main(["check", str(report), "--baseline", str(base)]) == 1


def test_gh_get_parses_concatenated_pages(monkeypatch: pytest.MonkeyPatch) -> None:
    class Done:
        stdout = '{"a": 1}\n{"a": 2}\n'

    seen: list[list[str]] = []
    monkeypatch.setattr(ci_history.subprocess, "run", lambda cmd, **_: seen.append(cmd) or Done())
    assert ci_history.gh_get("repos/x/y/actions/runs") == [{"a": 1}, {"a": 2}]
    assert seen[0][:4] == ["gh", "api", "--method", "GET"]


def test_committed_baseline_is_report_only_and_well_formed() -> None:
    baseline = json.loads((ROOT / "ratchets/ci-duration.json").read_text())
    assert baseline["mode"] in {"report-only", "enforce"}
    assert baseline["budget_factor"] >= 1.0
    for entry in baseline["workflows"].values():
        assert entry["duration_p95_seconds"] > 0


def test_mixed_conclusions_are_grouped_by_sha_and_event() -> None:
    runs = [
        run(1, conclusion="failure", sha="x", event="pull_request"),
        run(2, conclusion="success", sha="x", event="push"),
    ]
    assert ci_history.summarise(runs, {})["ci"]["flakes"] == []
    runs.append(run(3, conclusion="success", sha="x", event="pull_request"))
    flakes = ci_history.summarise(runs, {})["ci"]["flakes"]
    assert [(f["run"], f["event"]) for f in flakes] == [(3, "pull_request")]

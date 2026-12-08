"""Scorecard aggregation (PVA-M2.12): statuses, axes and failure on a regressed baseline."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from scripts import scorecard
from scripts.scorecard import Metric

GOLDEN_OK = {"overall": {"items": 60, "passed": 60}}
LOAD = {  # a 2026-11-14 nightly measurement
    "ttfe_seconds": {"p95": 0.247},
    "ttfd_seconds": {"p95": 0.3},
    "gap_seconds": {"p95": 0.076},
    "error_rate": 0.0,
}


def test_metric_status_by_direction() -> None:
    assert Metric("a", "D2", 3, 5, "max", "x").status == "ok"
    assert Metric("a", "D2", 6, 5, "max", "x").status == "regressed"
    assert Metric("a", "D3", 80, 76, "min", "x").status == "ok"
    assert Metric("a", "D3", 70, 76, "min", "x").status == "regressed"
    assert Metric("a", "D3", None, 76, "min", "x").status == "unmeasured"
    assert Metric("a", "D3", 80, None, "min", "x").status == "unmeasured"


def test_axes_pass_only_when_every_metric_is_ok() -> None:
    metrics = [
        Metric("golden_items", "P3", 60, 60, "min", "x"),
        Metric("golden_pass_percent", "P3", 100, 100, "min", "x"),
        Metric("branch_coverage_percent", "D3", None, 76, "min", "x"),
    ]
    document = scorecard.build(metrics, "sha", "2026-11-14T00:00:00Z")
    assert document["axes"]["P3"]["automatic_pass"] is True
    assert document["axes"]["D3"]["automatic_pass"] is False
    assert document["axes"]["D1"]["automatic_pass"] is False
    assert document["unmeasured"] == ["branch_coverage_percent"]
    assert document["regressions"] == []


def run(tmp_path: Path, golden: dict[str, object], *extra: str) -> tuple[int, dict]:
    path = tmp_path / "golden.json"
    path.write_text(json.dumps(golden), encoding="utf-8")
    load = tmp_path / "load.json"
    load.write_text(json.dumps(LOAD), encoding="utf-8")
    out = tmp_path / "scorecard.json"
    code = scorecard.main(
        ["--skip-static", "--golden", str(path), "--load", str(load), "--out", str(out), *extra]
    )
    return code, json.loads(out.read_text(encoding="utf-8"))


def test_committed_baselines_pass_with_a_green_golden_run(tmp_path: Path) -> None:
    code, document = run(tmp_path, GOLDEN_OK)
    assert code == 0
    assert document["metrics"]["golden_pass_percent"]["status"] == "ok"


def test_a_failing_golden_item_is_a_regression(tmp_path: Path) -> None:
    code, document = run(tmp_path, {"overall": {"items": 60, "passed": 59}})
    assert code == 1
    assert document["regressions"] == ["golden_pass_percent"]


def test_a_deliberately_regressed_baseline_fails_the_job(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    ratchets = tmp_path / "ratchets"
    ratchets.mkdir()
    for name in ("golden.json", "coverage.json", "mutation.json", "perf.json"):
        source = scorecard.RATCHETS / name
        if source.is_file():
            (ratchets / name).write_text(source.read_text(encoding="utf-8"), encoding="utf-8")
    golden = json.loads((ratchets / "golden.json").read_text(encoding="utf-8"))
    golden["items"] = 61  # a baseline the current set cannot meet
    (ratchets / "golden.json").write_text(json.dumps(golden), encoding="utf-8")
    monkeypatch.setattr(scorecard, "RATCHETS", ratchets)
    code, document = run(tmp_path, GOLDEN_OK)
    assert code == 1
    assert "golden_items" in document["regressions"]


def test_load_metrics_use_a_twenty_percent_budget(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(
        scorecard, "_ratchet", lambda name: {"ttfe_p95_seconds": 1.0, "gap_p95_seconds": 0.1}
    )
    by_name = {m.name: m for m in scorecard.load_metrics(LOAD)}
    assert by_name["ttfe_p95_seconds"].status == "ok"  # 0.247 <= 1.2
    assert by_name["gap_p95_seconds"].status == "ok"  # 0.076 <= 0.12
    slow = {**LOAD, "gap_seconds": {"p95": 0.2}}
    assert {m.name: m for m in scorecard.load_metrics(slow)}[
        "gap_p95_seconds"
    ].status == "regressed"  # 0.2 > 0.12
    assert by_name["load_error_percent"].status == "ok"


def test_nightly_workflow_is_pinned_least_privilege_and_secret_free() -> None:
    import re

    import yaml

    text = (scorecard.ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8")
    workflow = yaml.safe_load(text)
    events = workflow.get("on", workflow.get(True))
    assert set(events) == {"schedule", "workflow_dispatch", "push", "pull_request"}
    assert events["push"] == {"branches": ["develop"]}
    assert set(events["pull_request"]["paths"]) == {
        ".github/workflows/nightly.yml",
        "scripts/scorecard.py",
    }
    assert workflow["permissions"] == {}
    assert "secrets." not in text
    assert workflow["env"]["AI_PROVIDER"] == "fixture"
    assert workflow["env"]["ALLOW_PAID_AI"] == "false"
    assert set(workflow["jobs"]) == {"nightly", "schemathesis", "scorecard-inputs"}
    for name, each in workflow["jobs"].items():
        # Only the inputs job may read the Actions API and code-scanning alerts, and only that.
        expected = {"contents": "read"} | (
            {"actions": "read", "security-events": "read"} if name == "scorecard-inputs" else {}
        )
        assert each["permissions"] == expected
        assert each["timeout-minutes"] <= 75
        for step in each["steps"]:
            if "uses" in step:
                assert re.fullmatch(r"[\w./-]+@[a-f0-9]{40}", step["uses"]), step["uses"]
    job = workflow["jobs"]["nightly"]
    runs = "\n".join(step.get("run", "") for step in job["steps"])
    for command in (
        "pytest -q -n auto --cov",
        "HYPOTHESIS_PROFILE",
        "evals.runner golden --replay",
        "tests.load.sse_load --streams 12 --duration 900",
        "scripts.scorecard",
    ):
        assert command in runs or command in text, command


def test_coverage_uses_the_static_floor_and_fails_closed_without_branch_data() -> None:
    floor = scorecard._ratchet("coverage.json")["static_branch_floor"]
    above = {"files": {"app/x.py": {}}, "totals": {"num_branches": 100, "covered_branches": 99}}
    below = {"files": {"app/x.py": {}}, "totals": {"num_branches": 100, "covered_branches": 1}}
    lost = {"files": {}, "totals": {"num_branches": 0, "covered_branches": 0}}
    (ok,) = scorecard.coverage_metrics(above)
    assert (ok.name, ok.baseline, ok.status) == ("static_branch_coverage_percent", floor, "ok")
    assert scorecard.coverage_metrics(below)[0].status == "regressed"
    assert scorecard.coverage_metrics(lost)[0].status == "unmeasured"


def test_a_requested_input_that_was_not_produced_fails(tmp_path: Path) -> None:
    golden = tmp_path / "golden.json"
    golden.write_text(json.dumps(GOLDEN_OK), encoding="utf-8")
    out = tmp_path / "scorecard.json"
    missing = tmp_path / "sse-load.json"
    argv = ["--skip-static", "--golden", str(golden), "--load", str(missing), "--out", str(out)]
    assert scorecard.main(argv) == 1
    assert json.loads(out.read_text(encoding="utf-8"))["missing_inputs"][0] == str(missing)


def test_an_unusable_requested_input_fails(tmp_path: Path) -> None:
    lost = tmp_path / "coverage.json"
    lost.write_text(json.dumps({"files": {}, "totals": {"num_branches": 0}}), encoding="utf-8")
    code, document = run(tmp_path, GOLDEN_OK, "--coverage", str(lost))
    assert code == 1
    assert "static_branch_coverage_percent (unmeasured)" in document["missing_inputs"]
    garbage = tmp_path / "golden-bad.json"
    garbage.write_text("", encoding="utf-8")
    out = tmp_path / "out.json"
    assert scorecard.main(["--skip-static", "--golden", str(garbage), "--out", str(out)]) == 1


def test_load_fails_on_a_harness_check_or_no_completed_run() -> None:
    failing = {**LOAD, "checks": {"observations": True, "rss_growth": False}}
    by_name = {m.name: m for m in scorecard.load_metrics(failing)}
    assert by_name["load_checks_failed"].status == "regressed"
    assert by_name["ttfe_p95_seconds"].baseline <= scorecard.LOAD_LIMITS["ttfe_p95_seconds"]
    dead = {
        **LOAD,
        "ttfe_seconds": {"p95": None},
        "ttfd_seconds": {"p95": None},
        "gap_seconds": {"p95": None},
    }
    assert {m.status for m in scorecard.load_metrics(dead)[:3]} == {"unmeasured"}


def test_import_contracts_are_parsed_from_lint_imports(monkeypatch: pytest.MonkeyPatch) -> None:
    import subprocess

    real = subprocess.run

    def fake(stdout: str):
        def run(command, *args, **kwargs):
            if str(command[0]).endswith("lint-imports"):
                return subprocess.CompletedProcess(command, 1, stdout=stdout, stderr="")
            return real(command, *args, **kwargs)

        return run

    monkeypatch.setattr(scorecard.subprocess, "run", fake("Contracts: 9 kept, 1 broken."))
    by_name = {m.name: m for m in scorecard.static_metrics()}
    assert by_name["import_contracts_broken"].status == "regressed"
    monkeypatch.setattr(scorecard.subprocess, "run", fake(""))
    by_name = {m.name: m for m in scorecard.static_metrics()}
    assert by_name["import_contracts_broken"].status == "unmeasured"


def test_a_load_report_from_before_ttfd_reads_as_unmeasured_not_zero() -> None:
    old = {k: v for k, v in LOAD.items() if k != "ttfd_seconds"}
    by_name = {m.name: m for m in scorecard.load_metrics(old)}
    assert by_name["ttfd_p95_seconds"].status == "unmeasured"


def test_every_axis_has_a_criterion_and_unmeasured_ones_block_the_m6_claim(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    metrics = [
        *scorecard.axis_metrics(),
        Metric("d1", "D1", 0, 0, "max", "x"),
        Metric("d2", "D2", 0, 0, "max", "x"),
        Metric("d3", "D3", 1, 1, "min", "x"),
        Metric("d6", "D6", 0, 1, "max", "x"),
        Metric("p2", "P2", 0, 1, "max", "x"),
        Metric("p3", "P3", 1, 1, "min", "x"),
    ]
    document = scorecard.build(metrics, "sha", "t")
    assert set(document["axes"]) == set(scorecard.AXES)
    assert all(document["axes"][axis]["criteria"] for axis in scorecard.AXES)
    claim = document["m6_pass_claim"]
    assert claim["allowed"] is False
    assert {"open_security_alerts", "consumer_decoder_job_green"} <= set(
        claim["blockers"]
    )  # no inputs


def test_m6_claim_is_blocked_when_an_axis_has_no_metric_and_open_only_when_all_ok() -> None:
    partial = scorecard.build([Metric("d1", "D1", 0, 0, "max", "x")], "sha", "t")
    assert "axis D2 has no criterion" in partial["m6_pass_claim"]["blockers"]
    everything = [Metric(f"m_{axis}", axis, 1, 1, "min", "x") for axis in scorecard.AXES]
    assert scorecard.build(everything, "sha", "t")["m6_pass_claim"] == {
        "allowed": True,
        "blockers": [],
    }
    everything[3] = Metric("m_D4", "D4", None, 1, "min", "x")
    assert scorecard.build(everything, "sha", "t")["m6_pass_claim"]["allowed"] is False


def test_a_failing_check_command_is_a_regression_not_a_pass(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 1.0)
    stale = {m.name: m for m in scorecard.axis_metrics()}["docs_numbers_stale"]
    assert stale.status == "regressed"


def test_check_status_reports_unrunnable_and_timed_out_commands_as_unmeasured(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import subprocess

    def missing(*_args: object, **_kwargs: object) -> None:
        raise FileNotFoundError

    def slow(*_args: object, **kwargs: object) -> None:
        assert kwargs["timeout"] == scorecard.CHECK_TIMEOUT_SECONDS
        raise subprocess.TimeoutExpired("cmd", 1)

    monkeypatch.setattr(scorecard.subprocess, "run", missing)
    assert scorecard._check_status(["nope"]) is None
    monkeypatch.setattr(scorecard.subprocess, "run", slow)
    assert scorecard._check_status(["slow"]) is None


def test_axis_metrics_are_included_in_a_static_run_and_skipped_with_skip_static(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    monkeypatch.setattr(scorecard, "static_metrics", list)
    monkeypatch.setattr(scorecard, "retrieval_metrics", list)
    out = tmp_path / "s.json"
    scorecard.main(["--out", str(out)])
    with_axes = json.loads(out.read_text(encoding="utf-8"))
    assert {"docs_numbers_stale", "open_security_alerts"} <= set(with_axes["metrics"])
    scorecard.main(["--skip-static", "--out", str(out)])
    skipped = json.loads(out.read_text(encoding="utf-8"))
    assert "docs_numbers_stale" not in skipped["metrics"]
    assert "axis D5 has no criterion" in skipped["m6_pass_claim"]["blockers"]


def test_slo_alert_criterion_compares_the_document_with_the_rule_file(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs/reference").mkdir(parents=True)
    (tmp_path / "deploy/monitoring").mkdir(parents=True)
    monkeypatch.setattr(scorecard, "ROOT", tmp_path)
    assert scorecard._slo_alerts_missing() is None  # nothing to compare: unmeasured
    slo = tmp_path / "docs/reference/slo.md"
    slo.write_text(
        "| `PequeversoApiAvailabilityBurnFast` | x |\n| `PequeversoApiErrorBurnSlow` | y |\n"
    )
    rules = tmp_path / "deploy/monitoring/alerts.yml"
    rules.write_text(
        "groups:\n- name: g\n  rules:\n  - alert: PequeversoApiAvailabilityBurnFast\n    expr: up\n"
    )
    assert scorecard._slo_alerts_missing() == 1.0
    rules.write_text(
        "groups:\n- name: g\n  rules:\n  - alert: PequeversoApiAvailabilityBurnFast\n    expr: up\n"
        "  - alert: PequeversoApiErrorBurnSlow\n    expr: up\n"
    )
    assert scorecard._slo_alerts_missing() == 0.0
    slo.write_text("no alerts promised")
    assert scorecard._slo_alerts_missing() is None


def test_the_committed_slo_document_and_alert_rules_agree() -> None:
    assert scorecard._slo_alerts_missing() == 0.0


def test_ci_history_ratio_uses_the_worst_baselined_workflow(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = {
        "mode": "enforce",
        "budget_factor": 1.25,
        "workflows": {
            "ci": {"duration_p95_seconds": 100.0},
            "nightly": {"duration_p95_seconds": 200.0},
        },
    }
    monkeypatch.setattr(scorecard, "_ratchet", lambda _name: baseline)
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    report = {
        "workflows": {
            "ci": {"duration_p95_seconds": 110.0},
            "nightly": {"duration_p95_seconds": 300.0},
        }
    }
    assert scorecard.ci_history_ratio(report) == 1.5
    assert scorecard.ci_history_ratio(None) is None
    assert scorecard.ci_history_ratio({"workflows": {}}) is None
    metrics = {m.name: m for m in scorecard.axis_metrics(report)}
    assert metrics["ci_p95_to_baseline_ratio"].status == "regressed"  # 1.5 > 1.25 budget
    within = {
        "workflows": {
            "ci": {"duration_p95_seconds": 120.0},
            "nightly": {"duration_p95_seconds": 210.0},
        }
    }
    assert {m.name: m for m in scorecard.axis_metrics(within)}[
        "ci_p95_to_baseline_ratio"
    ].status == "ok"
    assert {m.name: m for m in scorecard.axis_metrics()}[
        "ci_p95_to_baseline_ratio"
    ].status == "unmeasured"


def test_perf_relative_baselines_criterion_reads_the_committed_ratchet(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    metric = {m.name: m for m in scorecard.axis_metrics()}["perf_relative_baselines_enabled"]
    assert metric.value == 2.0 and metric.status == "ok"


def test_a_comment_naming_an_alert_does_not_define_it(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    (tmp_path / "docs/reference").mkdir(parents=True)
    (tmp_path / "deploy/monitoring").mkdir(parents=True)
    monkeypatch.setattr(scorecard, "ROOT", tmp_path)
    (tmp_path / "docs/reference/slo.md").write_text("| `PequeversoApiFooBurn` | x |")
    (tmp_path / "deploy/monitoring/alerts.yml").write_text(
        "# alert: PequeversoApiFooBurn\ngroups:\n- name: g\n  rules: []\n"
    )
    assert scorecard._slo_alerts_missing() == 1.0


def test_ci_history_ratio_is_unmeasured_when_any_baselined_workflow_is_missing(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    baseline = {
        "workflows": {"ci": {"duration_p95_seconds": 100.0}, "nightly": {"duration_p95_seconds": 0}}
    }
    monkeypatch.setattr(scorecard, "_ratchet", lambda _name: baseline)
    assert scorecard.ci_history_ratio({"workflows": {"ci": {"duration_p95_seconds": 90.0}}}) is None
    baseline["workflows"]["nightly"]["duration_p95_seconds"] = 200.0
    assert scorecard.ci_history_ratio({"workflows": {"ci": {"duration_p95_seconds": 90.0}}}) is None
    both = {
        "workflows": {
            "ci": {"duration_p95_seconds": 90.0},
            "nightly": {"duration_p95_seconds": None},
        }
    }
    assert scorecard.ci_history_ratio(both) is None
    both["workflows"]["nightly"]["duration_p95_seconds"] = 100.0
    assert scorecard.ci_history_ratio(both) == 0.9


def test_consumer_green_reads_the_decoder_report() -> None:
    report = {
        "outcomes": [
            {"consumer": "storefront", "case": "a", "status": "ok"},
            {"consumer": "storefront", "case": "b", "status": "known-gap"},
            {"consumer": "backoffice", "case": "c", "status": "ok"},
        ]
    }
    assert scorecard.consumer_green(report, "storefront") is None  # a tracked gap: unmeasured
    assert scorecard.consumer_green(report, "backoffice") == 1.0
    assert scorecard.consumer_green(report, "unknown") is None
    assert scorecard.consumer_green(None, "storefront") is None


def test_p5_and_p6_become_measured_with_a_consumer_report(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    report = {
        "outcomes": [
            {"consumer": "storefront", "case": "a", "status": "ok"},
            {"consumer": "backoffice", "case": "c", "status": "failed"},
        ]
    }
    by_name = {m.name: m for m in scorecard.axis_metrics(None, report)}
    assert by_name["consumer_decoder_job_green"].status == "ok"
    assert by_name["ops_consumer_decoder_job_green"].status == "regressed"
    assert {m.name: m for m in scorecard.axis_metrics()}["consumer_decoder_job_green"].status == (
        "unmeasured"
    )


def test_nightly_passes_the_inputs_job_artifacts_to_the_scorecard() -> None:
    import yaml

    text = (scorecard.ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8")
    jobs = yaml.safe_load(text)["jobs"]
    assert jobs["nightly"]["needs"] == "scorecard-inputs"
    assert "--ci-history" in text and "--consumers" in text and "--alerts" in text
    inputs = "\\n".join(step.get("run", "") for step in jobs["scorecard-inputs"]["steps"])
    assert "scripts.ci_history collect" in inputs and "consumer-decoders.yml" in inputs
    assert all(step.get("continue-on-error") for step in jobs["scorecard-inputs"]["steps"][1:4])
    assert "scripts.code_scanning_alerts collect" in inputs
    assert "--branch develop" in inputs and "consumers-raw" in inputs and "-le 1048576" in inputs


def test_untrusted_reports_never_crash_and_are_unmeasured() -> None:
    for bad in (
        {"outcomes": "x"},
        {"outcomes": ["x"]},
        {"outcomes": [{"consumer": "storefront", "status": "weird"}]},
        {"outcomes": 3},
        [],
    ):
        assert scorecard.consumer_green(bad, "storefront") is None  # type: ignore[arg-type]
    assert scorecard.ci_history_ratio({"workflows": []}) is None
    assert scorecard.ci_history_ratio({"workflows": {"ci": "x"}}) is None
    assert scorecard.ci_history_ratio({"workflows": {"ci": {"duration_p95_seconds": "90"}}}) is None
    assert scorecard.ci_history_ratio({"workflows": {"ci": {"duration_p95_seconds": True}}}) is None


def _write(tmp_path: Path, name: str, data: object) -> Path:
    path = tmp_path / name
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


def test_main_stays_green_with_unmeasured_axes_and_fails_on_a_regressed_ci_ratio(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    monkeypatch.setattr(scorecard, "static_metrics", list)
    monkeypatch.setattr(scorecard, "retrieval_metrics", list)
    gap = {"outcomes": [{"consumer": "storefront", "case": "x", "status": "known-gap"}]}
    out = tmp_path / "s.json"
    argv = ["--consumers", str(_write(tmp_path, "c.json", gap)), "--out", str(out)]
    assert scorecard.main(argv) == 0  # unmeasured P5/P6/D4 never fail the nightly
    document = json.loads(out.read_text(encoding="utf-8"))
    assert "consumer_decoder_job_green" in document["unmeasured"]
    assert document["m6_pass_claim"]["allowed"] is False
    baseline = json.loads((scorecard.RATCHETS / "ci-duration.json").read_text(encoding="utf-8"))
    slow = {
        "workflows": {
            name: {"duration_p95_seconds": entry["duration_p95_seconds"] * 3}
            for name, entry in baseline["workflows"].items()
        }
    }
    history = _write(tmp_path, "h.json", slow)
    # The committed baseline is report-only: the ratio is informational, never a regression.
    assert scorecard.main(["--ci-history", str(history), "--out", str(out)]) == 0
    document = json.loads(out.read_text(encoding="utf-8"))
    assert document["metrics"]["ci_p95_to_baseline_ratio"]["status"] == "informational"
    assert "ci_p95_to_baseline_ratio" not in document["regressions"]
    assert "ci_p95_to_baseline_ratio" not in document["m6_pass_claim"]["blockers"]
    monkeypatch.setattr(scorecard, "_ci_duration_mode", lambda: "enforce")
    assert scorecard.main(["--ci-history", str(history), "--out", str(out)]) == 1
    assert "ci_p95_to_baseline_ratio" in json.loads(out.read_text(encoding="utf-8"))["regressions"]


def test_the_consumer_run_selection_filter_ignores_forks_prs_and_cancelled_runs() -> None:
    import re
    import shutil
    import subprocess

    jq = shutil.which("jq")
    if jq is None:
        pytest.skip("jq is not installed")
    text = (scorecard.ROOT / ".github/workflows/nightly.yml").read_text(encoding="utf-8")
    expression = re.search(r"--jq '([^']+)'", text)
    assert expression is not None
    runs = [
        {
            "databaseId": 1,
            "conclusion": "success",
            "event": "pull_request",
            "headBranch": "develop",
        },
        {"databaseId": 2, "conclusion": "failure", "event": "push", "headBranch": "feature"},
        {"databaseId": 3, "conclusion": "cancelled", "event": "push", "headBranch": "develop"},
        {"databaseId": 4, "conclusion": "failure", "event": "schedule", "headBranch": "develop"},
        {"databaseId": 5, "conclusion": "success", "event": "push", "headBranch": "develop"},
    ]
    done = subprocess.run(  # noqa: S603
        [jq, "-r", expression.group(1)],
        input=json.dumps(runs),
        capture_output=True,
        text=True,
        check=True,
    )
    assert done.stdout.strip() == "4"  # newest eligible run, red runs included
    none = subprocess.run(  # noqa: S603
        [jq, "-r", expression.group(1)], input="[]", capture_output=True, text=True, check=True
    )
    assert none.stdout.strip() == ""


def test_complexity_metrics_compare_tooling_against_its_baseline(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    from scripts import complexity_ratchet

    baseline = {"scripts/old.py::big": 13, "app/x.py::shipped": 11}
    monkeypatch.setattr(complexity_ratchet, "load_counts", lambda: baseline)
    real = scorecard._ratchet
    monkeypatch.setattr(
        scorecard,
        "_ratchet",
        lambda name: {"functions": {}, "tooling": {}} if name == "complexity.json" else real(name),
    )

    def run(found: dict[str, int]) -> dict[str, float | None]:
        monkeypatch.setattr(complexity_ratchet, "findings", lambda: found)
        monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
        metrics = {m.name: m for m in scorecard.static_metrics()}
        return {
            "count": metrics["functions_above_complexity_10"].value,
            "max": metrics["max_function_complexity"].value,
        }

    # Baselined tooling at the same complexity is not a violation.
    assert run({"scripts/old.py::big": 13}) == {"count": 0.0, "max": 0.0}
    # A new tooling function, an increase, and any shipped function above the baseline all count.
    assert run({"scripts/old.py::big": 14, "scripts/new.py::f": 11}) == {"count": 2.0, "max": 14.0}
    assert run({"app/y.py::z": 12}) == {"count": 1.0, "max": 12.0}


def test_open_security_alerts_use_the_codeql_count_and_openssf_is_informational(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    metrics = {m.name: m for m in scorecard.axis_metrics(None, None, {"codeql": 0, "scorecard": 4})}
    assert metrics["open_security_alerts"].status == "ok"
    assert metrics["open_openssf_scorecard_alerts"].status == "informational"
    worse = {m.name: m for m in scorecard.axis_metrics(None, None, {"codeql": 2, "scorecard": 0})}
    assert worse["open_security_alerts"].status == "regressed"
    for bad in (None, {}, {"codeql": "0"}, {"codeql": True}, {"codeql": -1}, {"codeql": 1.5}):
        unmeasured = {m.name: m for m in scorecard.axis_metrics(None, None, bad)}
        assert unmeasured["open_security_alerts"].status == "unmeasured"


def test_error_contract_cases_come_from_the_status_sweep_tables(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    assert scorecard.error_contract_cases() == scorecard._error_contract_floor()
    metric = {m.name: m for m in scorecard.axis_metrics()}["error_contract_cases_checked"]
    assert metric.status == "ok"


def test_error_contract_cases_are_unmeasured_when_the_sweep_is_incomplete(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    import importlib

    sweep = importlib.import_module("tests.test_openapi_status_sweep")
    trimmed = dict(sweep.UNREACHABLE)
    trimmed.popitem()
    monkeypatch.setattr(sweep, "UNREACHABLE", trimmed)
    assert scorecard.error_contract_cases() is None

    def boom(*_args: object) -> None:
        raise RuntimeError("cannot load")

    monkeypatch.setattr(importlib, "import_module", boom)
    assert scorecard.error_contract_cases() is None


def test_the_status_sweep_driver_contract_is_pinned(
    capsys: pytest.CaptureFixture[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    import importlib
    import inspect
    from contextlib import ExitStack

    sweep = importlib.import_module("tests.test_openapi_status_sweep")
    assert list(inspect.signature(sweep._drivers).parameters) == ["tmp_path", "stack"]
    with ExitStack() as stack:
        drivers = sweep._drivers(Path("/nonexistent"), stack)
    assert drivers
    assert all(
        isinstance(key, tuple) and len(key) == 2 and callable(call) for key, call in drivers.items()
    )
    assert all(isinstance(reason, str) and reason for reason in sweep.UNREACHABLE.values())
    # An empty reason makes the criterion unmeasured; a load failure names the exception type.
    monkeypatch.setitem(sweep.UNREACHABLE, next(iter(sweep.UNREACHABLE)), "")
    assert scorecard.error_contract_cases() is None
    monkeypatch.setattr(importlib, "import_module", lambda _name: (_ for _ in ()).throw(KeyError()))
    assert scorecard.error_contract_cases() is None
    assert "KeyError" in capsys.readouterr().err


def test_other_tool_alerts_are_informational(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(scorecard, "_check_status", lambda _command: 0.0)
    metrics = {m.name: m for m in scorecard.axis_metrics(None, None, {"codeql": 0, "other": 5})}
    assert metrics["open_other_tool_alerts"].status == "informational"

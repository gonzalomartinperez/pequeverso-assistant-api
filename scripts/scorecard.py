r"""Scorecard aggregation (PVA-M2.12): measured inputs to `scorecard.json`, failing on regression.

Each metric has a committed baseline in `ratchets/` and a direction (`min`: must stay at or above the
baseline, `max`: at or below). The scorecard maps metrics to the rubric axes of
`docs/master-plan/scorecard.md` and reports, per axis, which automatic criteria pass. A metric without
an input in this run is `unmeasured` (never a pass); a metric worse than its baseline is a regression and
makes the exit code 1. Judgement axes (narrative quality, CRO) are scored by an independent evaluator,
not here.

    uv run python -m scripts.scorecard --golden golden.json --coverage coverage.json \\
        --load sse-load.json --out scorecard.json
"""

from __future__ import annotations

import argparse
import importlib
import json
import re
import subprocess
import sys
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Literal

import yaml

ROOT = Path(__file__).resolve().parents[1]
RATCHETS = ROOT / "ratchets"
SCHEMA_VERSION = 1
Direction = Literal["min", "max"]


@dataclass(frozen=True)
class Metric:
    """One measured value against its committed baseline."""

    name: str
    axis: str
    value: float | None
    baseline: float | None
    direction: Direction
    source: str
    informational: bool = False
    """Report only: the value is printed and recorded but can never regress or block."""

    @property
    def status(self) -> str:
        """Return `unmeasured`, `informational`, `regressed` or `ok`."""
        if self.value is None or self.baseline is None:
            return "unmeasured"
        if self.informational:
            return "informational"
        worse = (
            self.value < self.baseline if self.direction == "min" else self.value > self.baseline
        )
        return "regressed" if worse else "ok"


def _ratchet(name: str) -> dict[str, Any] | None:
    path = RATCHETS / name
    if not path.is_file():
        return None
    data: dict[str, Any] = json.loads(path.read_text(encoding="utf-8"))
    return data


def _read(path: Path | None) -> dict[str, Any] | None:
    """Return a JSON report, or None when absent or unreadable (main fails on requested ones)."""
    if path is None or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError, UnicodeDecodeError:
        return None
    return data if isinstance(data, dict) else None


# --- measurements (each returns metrics; a missing input yields `unmeasured`) ----------------------


def static_metrics() -> list[Metric]:
    """Ruff legacy findings, complexity and import contracts, measured from the working tree."""
    from scripts import complexity_ratchet, ruff_ratchet

    ruff = _ratchet("ruff.json")
    complexity = _ratchet("complexity.json")
    # Shipped code (app, contracts) is absolute: any function above 10 counts. Tooling (evals,
    # scripts) is measured against its committed baseline, like scripts/complexity_ratchet.py: only
    # a new function or an increase over the baselined complexity counts.
    allowed = complexity_ratchet.load_counts() if complexity is not None else {}
    functions = {
        key: found
        for key, found in complexity_ratchet.findings().items()
        if found > allowed.get(key, 0)
    }
    contracts = subprocess.run(
        [str(Path(sys.executable).parent / "lint-imports"), "--no-cache"],
        cwd=ROOT,
        capture_output=True,
        text=True,
        check=False,
    )
    broken = re.search(r"Contracts: \d+ kept, (\d+) broken", contracts.stdout)
    return [
        Metric(
            "ruff_legacy_findings",
            "D2",
            float(len(ruff_ratchet.findings())),
            None if ruff is None else float(ruff["total"]),
            "max",
            "scripts/ruff_ratchet.py",
        ),
        Metric(
            "functions_above_complexity_10",
            "D2",
            float(len(functions)),
            None if complexity is None else 0.0,
            "max",
            "scripts/complexity_ratchet.py",
        ),
        Metric(
            "max_function_complexity",
            "D2",
            float(max(functions.values(), default=0)),
            None if complexity is None else 0.0,
            "max",
            "scripts/complexity_ratchet.py",
        ),
        Metric(
            "import_contracts_broken",
            "D1",
            None if broken is None else float(broken[1]),
            0.0,
            "max",
            "lint-imports",
        ),
    ]


def coverage_metrics(report: dict[str, Any] | None) -> list[Metric]:
    """Static-lane branch coverage against `static_branch_floor` in `ratchets/coverage.json`.

    The nightly job runs the static suite only (no PostgreSQL or Neo4j), so it is compared with the
    static floor; the combined floor is enforced by the CI database job. A report without branch
    data is `unmeasured`, never a pass.
    """
    from scripts import coverage_gate

    floors = _ratchet("coverage.json")
    value = None
    if report is not None:
        try:
            value = coverage_gate.branch_percent(report)
        except SystemExit:
            value = None
    baseline = None if floors is None else float(floors["static_branch_floor"])
    return [Metric("static_branch_coverage_percent", "D3", value, baseline, "min", "coverage.py")]


def golden_metrics(report: dict[str, Any] | None) -> list[Metric]:
    """Golden replay: 100% of the items in `ratchets/golden.json` must pass."""
    golden = _ratchet("golden.json")
    items = passed = unused = None
    if report is not None:
        items = float(report["overall"]["items"])
        passed = 100.0 * report["overall"]["passed"] / max(1, report["overall"]["items"])
        unused = float(len(report.get("unused_cassettes", [])))
    return [
        Metric("golden_unused_cassettes", "P3", unused, 0.0, "max", "evals/runner.py"),
        Metric(
            "golden_items",
            "P3",
            items,
            None if golden is None else float(golden["items"]),
            "min",
            "evals/runner.py",
        ),
        Metric(
            "golden_pass_percent",
            "P3",
            passed,
            None if golden is None else float(golden["pass_percent"]),
            "min",
            "evals/runner.py",
        ),
    ]


# Absolute harness limits (tests/load/sse_load.py), the ceiling until ratchets/perf.json records a
# measured baseline (then the baseline plus a 20% budget, never above these limits).
LOAD_LIMITS = {"ttfe_p95_seconds": 1.5, "ttfd_p95_seconds": 2.5, "gap_p95_seconds": 0.5}


def load_metrics(report: dict[str, Any] | None) -> list[Metric]:
    """SSE load (fixture provider): latencies, error rate and the harness's own threshold checks."""
    perf = _ratchet("perf.json") or {}
    values: dict[str, float | None] = dict.fromkeys(LOAD_LIMITS)
    error = failed = None
    if report is not None:
        values = {
            "ttfe_p95_seconds": report["ttfe_seconds"]["p95"],
            # Reports from before PVA-M5.1 carry no first-delta distribution: unmeasured, not zero.
            "ttfd_p95_seconds": report.get("ttfd_seconds", {}).get("p95"),
            "gap_p95_seconds": report["gap_seconds"]["p95"],
        }
        error = 100.0 * float(report["error_rate"])
        # observations, premature closes and RSS growth: any False check counts.
        failed = float(sum(value is False for value in report.get("checks", {}).values()))
    source = "tests/load/sse_load.py"
    metrics = []
    for name, value in values.items():
        limit = LOAD_LIMITS[name]
        base = min(limit, float(perf[name]) * 1.2) if name in perf else limit
        metrics.append(Metric(name, "D6", value, base, "max", source))
        if name == "ttfd_p95_seconds":  # streaming UX is judged by the same first-delta budget
            metrics.append(Metric("streaming_ttfd_p95_seconds", "P2", value, base, "max", source))
    metrics.append(Metric("load_error_percent", "D6", error, 0.5, "max", source))
    metrics.append(Metric("load_checks_failed", "D6", failed, 0.0, "max", source))
    return metrics


def mutation_metrics() -> list[Metric]:
    """Read the committed mutation scores per module (measured by the weekly run)."""
    mutation = _ratchet("mutation.json")
    if mutation is None:
        return [Metric("mutation_score_min_module", "D3", None, None, "min", "mutmut")]
    scores = [float(v) for v in mutation.get("modules", {}).values()]
    value = min(scores) if scores else None
    return [
        Metric(
            "mutation_score_min_module",
            "D3",
            value,
            float(mutation.get("pr_break", 60)),
            "min",
            "ratchets/mutation.json",
        )
    ]


def retrieval_metrics() -> list[Metric]:
    """Lexical retrieval recall@3 over the corpus against `ratchets/retrieval.json`."""
    from scripts import evaluate_corpus

    retrieval = _ratchet("retrieval.json")
    measured = evaluate_corpus.retrieval(evaluate_corpus.load())
    value = measured["overall"].get(f"recall_at_{evaluate_corpus.K}")
    baseline = (
        None if retrieval is None else retrieval["overall"].get(f"recall_at_{evaluate_corpus.K}")
    )
    return [
        Metric(
            f"retrieval_recall_at_{evaluate_corpus.K}",
            "P3",
            value,
            baseline,
            "min",
            "scripts/evaluate_corpus.py",
        )
    ]


AXES = {
    "D1": "Architecture",
    "D2": "Code quality",
    "D3": "Tests",
    "D4": "CI/CD",
    "D5": "Security and supply chain",
    "D6": "Performance",
    "D7": "Observability",
    "D8": "Docs and DX",
    "P1": "Error and response contract clarity",
    "P2": "Streaming UX",
    "P3": "Assistant message quality",
    "P4": "Contract docs and examples",
    "P5": "Parity with the storefront",
    "P6": "Parity with the backoffice and ops",
}


CHECK_TIMEOUT_SECONDS = 300


def _slo_alerts_missing() -> float | None:
    """Burn-rate alerts that `docs/reference/slo.md` promises but `alerts.yml` does not define.

    Reads the alert table of the SLO document (backticked `Pequeverso...Burn...` names) and the
    `alert:` names of the deployed rule file; the result is the size of the difference, so a
    document that promises no burn-rate alert at all is unmeasured, never a pass.
    """
    slo = ROOT / "docs" / "reference" / "slo.md"
    alerts = ROOT / "deploy" / "monitoring" / "alerts.yml"
    if not slo.is_file() or not alerts.is_file():
        return None
    promised = set(re.findall(r"`(Pequeverso\w*Burn\w*)`", slo.read_text(encoding="utf-8")))
    rules = yaml.safe_load(alerts.read_text(encoding="utf-8")) or {}
    defined = {
        str(rule["alert"])
        for group in rules.get("groups", [])
        for rule in group.get("rules", [])
        if isinstance(rule, dict) and "alert" in rule
    }
    return float(len(promised - defined)) if promised else None


def consumer_green(report: dict[str, Any] | None, consumer: str) -> float | None:
    """1.0 when every decoder case of the consumer decoded (`ok`), 0.0 when one failed.

    The report is untrusted input: any malformed shape, a tracked `known-gap` or an unknown status
    makes the criterion unmeasured (it can never pass, and it blocks the M6 claim) rather than a
    regression that fails the nightly or a crash.
    """
    outcomes = report.get("outcomes") if isinstance(report, dict) else None
    if not isinstance(outcomes, list):
        return None
    statuses = []
    for item in outcomes:
        if not isinstance(item, dict):
            return None
        if item.get("consumer") == consumer:
            statuses.append(item.get("status"))
    if not statuses or any(status not in {"ok", "failed"} for status in statuses):
        return None
    return 1.0 if all(status == "ok" for status in statuses) else 0.0


def _ci_duration_mode() -> str:
    """Return the declared mode of ratchets/ci-duration.json (`report-only` unless `enforce`)."""
    data = _ratchet("ci-duration.json")
    return str(data.get("mode", "report-only")) if data else "report-only"


def _ci_budget_factor() -> float | None:
    data = _ratchet("ci-duration.json")
    return None if data is None else float(data.get("budget_factor", 1.25))


def _number(value: object) -> float | None:
    """Return a positive real number from untrusted JSON (booleans and strings are not numbers)."""
    if isinstance(value, bool) or not isinstance(value, int | float) or value <= 0:
        return None
    return float(value)


def ci_history_ratio(report: dict[str, Any] | None) -> float | None:
    """Worst current-to-baseline p95 ratio over the baselined workflows of a ci-history report.

    Unmeasured (None) for a missing or malformed report, a baselined workflow absent from it or with
    a missing, non-numeric or non-positive p95, and a baseline that is not a positive number.
    """
    baseline = _ratchet("ci-duration.json")
    workflows = report.get("workflows") if isinstance(report, dict) else None
    if baseline is None or not isinstance(workflows, dict):
        return None
    ratios = []
    for name, base in baseline.get("workflows", {}).items():
        entry = workflows.get(name)
        current = _number(entry.get("duration_p95_seconds")) if isinstance(entry, dict) else None
        reference = _number(base.get("duration_p95_seconds")) if isinstance(base, dict) else None
        if current is None or reference is None:
            return None
        ratios.append(current / reference)
    return round(max(ratios), 4) if ratios else None


def _perf_relative_baselines() -> float | None:
    perf = _ratchet("perf.json")
    if perf is None:
        return None
    return float(sum(key in perf for key in LOAD_LIMITS))


def _ci_duration_workflows() -> float | None:
    data = _ratchet("ci-duration.json")
    return None if data is None else float(len(data.get("workflows", {})))


def _check_status(command: list[str]) -> float | None:
    """Return 0.0 when a repository check command passes, 1.0 when it fails, None if unrunnable."""
    try:
        done = subprocess.run(
            command, cwd=ROOT, capture_output=True, check=False, timeout=CHECK_TIMEOUT_SECONDS
        )
    except OSError, subprocess.TimeoutExpired:
        return None
    return float(done.returncode != 0)


def _error_contract_floor() -> float | None:
    data = _ratchet("error-contract.json")
    value = data.get("cases_driven") if data else None
    return None if isinstance(value, bool) or not isinstance(value, int) else float(value)


def _count(report: dict[str, Any] | None, key: str) -> float | None:
    """Return a non-negative whole count from an untrusted report (None when absent or invalid)."""
    value = report.get(key) if isinstance(report, dict) else None
    if isinstance(value, bool) or not isinstance(value, int) or value < 0:
        return None
    return float(value)


def error_contract_cases() -> float | None:
    """Count the declared error statuses driven by real requests in the status sweep test.

    Measured only when every declared 4xx/5xx status of the public spec is either driven or
    classified unreachable with a non-empty reason (the sweep's own completeness check); otherwise, or when
    the sweep cannot be loaded, it is unmeasured. Deterministic: it reads the sweep's tables.
    """
    from contextlib import ExitStack

    try:
        sweep = importlib.import_module("tests.test_openapi_status_sweep")

        with ExitStack() as stack:
            driven = set(sweep._drivers(Path("/nonexistent"), stack))
        declared = set(sweep._error_statuses())
        classified = set(sweep.UNREACHABLE)
    except Exception as error:  # an unloadable sweep is an unmeasured input, never a crash
        print(f"error-contract sweep unavailable ({type(error).__name__})", file=sys.stderr)
        return None
    reasons = sweep.UNREACHABLE.values()
    if driven & classified or declared != driven | classified or not all(reasons):
        return None
    return float(len(driven))


def axis_metrics(
    ci_history: dict[str, Any] | None = None,
    consumers: dict[str, Any] | None = None,
    alerts: dict[str, Any] | None = None,
) -> list[Metric]:
    """Real inputs for the axes beyond the original five, or an explicit `unmeasured` marker.

    A `None` value means no automatic input exists yet; it can never pass, and it blocks any
    claim that the scorecard passes (`m6_pass_claim`). Nothing here is estimated.
    """
    python = sys.executable
    return [
        Metric(
            "ci_duration_workflows_baselined",
            "D4",
            _ci_duration_workflows(),
            1.0,
            "min",
            "ratchets/ci-duration.json",
        ),
        Metric(
            "open_security_alerts",
            "D5",
            _count(alerts, "codeql"),
            0.0,
            "max",
            "open CodeQL code-scanning alerts (--alerts)",
        ),
        Metric(
            "open_openssf_scorecard_alerts",
            "D5",
            _count(alerts, "scorecard"),
            0.0,
            "max",
            "open OpenSSF Scorecard alerts (--alerts); informational, owner-only items",
            informational=True,
        ),
        Metric(
            "ci_p95_to_baseline_ratio",
            "D4",
            ci_history_ratio(ci_history),
            _ci_budget_factor(),
            "max",
            "scripts/ci_history.py report (--ci-history)",
            informational=_ci_duration_mode() != "enforce",
        ),
        Metric(
            "slo_alerts_missing",
            "D7",
            _slo_alerts_missing(),
            0.0,
            "max",
            "docs/reference/slo.md vs deploy/monitoring/alerts.yml",
        ),
        Metric(
            "perf_relative_baselines_enabled",
            "D6",
            _perf_relative_baselines(),
            2.0,
            "min",
            "ratchets/perf.json",
        ),
        Metric(
            "docs_numbers_stale",
            "D8",
            _check_status([python, "-m", "scripts.docs_numbers", "--check"]),
            0.0,
            "max",
            "scripts/docs_numbers.py",
        ),
        Metric(
            "open_other_tool_alerts",
            "D5",
            _count(alerts, "other"),
            0.0,
            "max",
            "open alerts of other code-scanning tools (--alerts); informational",
            informational=True,
        ),
        Metric(
            "error_contract_cases_checked",
            "P1",
            error_contract_cases(),
            _error_contract_floor(),
            "min",
            "tests/test_openapi_status_sweep.py tables",
        ),
        Metric(
            "contract_artifacts_stale",
            "P4",
            _check_status([python, "-m", "contracts.export", "--check"]),
            0.0,
            "max",
            "contracts/export.py",
        ),
        Metric(
            "consumer_decoder_job_green",
            "P5",
            consumer_green(consumers, "storefront"),
            1.0,
            "min",
            "consumer-decoders.yml report (--consumers)",
        ),
        Metric(
            "ops_consumer_decoder_job_green",
            "P6",
            consumer_green(consumers, "backoffice"),
            1.0,
            "min",
            "consumer-decoders.yml report (--consumers)",
        ),
    ]


def build(metrics: list[Metric], revision: str, generated_at: str) -> dict[str, Any]:
    """Assemble the scorecard document."""
    axes = {}
    for axis, title in AXES.items():
        members = [m for m in metrics if m.axis == axis]
        axes[axis] = {
            "title": title,
            "criteria": {m.name: m.status for m in members},
            "automatic_pass": bool(members)
            and all(m.status in {"ok", "informational"} for m in members),
        }
    blockers = sorted(m.name for m in metrics if m.status not in {"ok", "informational"}) + [
        f"axis {axis} has no criterion" for axis in AXES if not any(m.axis == axis for m in metrics)
    ]
    return {
        "schema_version": SCHEMA_VERSION,
        # Judgement axes (message quality review, CRO) are scored elsewhere; this only says whether
        # the automatic inputs alone could support a "scorecard passes" claim. Never true while
        # anything is unmeasured or regressed.
        "m6_pass_claim": {"allowed": not blockers, "blockers": blockers},
        "revision": revision,
        "generated_at": generated_at,
        "metrics": {m.name: {**asdict(m), "status": m.status} for m in metrics},
        "axes": axes,
        "regressions": sorted(m.name for m in metrics if m.status == "regressed"),
        "unmeasured": sorted(m.name for m in metrics if m.status == "unmeasured"),
    }


def _revision() -> str:
    result = subprocess.run(
        ["git", "-C", str(ROOT), "rev-parse", "HEAD"], capture_output=True, text=True, check=False
    )
    return result.stdout.strip() or "unknown"


Collector = Callable[[], list[Metric]]
# Metrics that must be measured when their input group is requested (mutation is read from the
# committed ratchet and may legitimately be unmeasured until PVA-M2.9 records a baseline).
GROUPS = {
    "coverage": ("static_branch_coverage_percent",),
    "golden": ("golden_items", "golden_pass_percent", "golden_unused_cassettes"),
    "load": (
        "ttfe_p95_seconds",
        "ttfd_p95_seconds",
        "gap_p95_seconds",
        "load_error_percent",
        "load_checks_failed",
    ),
    "static": (
        "ruff_legacy_findings",
        "functions_above_complexity_10",
        "max_function_complexity",
        "import_contracts_broken",
    ),
}


def main(argv: list[str] | None = None) -> int:
    """Measure, write `scorecard.json` and fail on any regression."""
    parser = argparse.ArgumentParser(description="Aggregate quality inputs into scorecard.json.")
    parser.add_argument("--coverage", type=Path, help="coverage.py JSON report")
    parser.add_argument("--golden", type=Path, help="evals.runner golden replay report")
    parser.add_argument("--load", type=Path, help="tests.load.sse_load report")
    parser.add_argument("--ci-history", type=Path, help="scripts.ci_history collect report (D4)")
    parser.add_argument(
        "--consumers", type=Path, help="tests/js/consumer-decoders.mts report (P5 and P6)"
    )
    parser.add_argument(
        "--alerts", type=Path, help="scripts.code_scanning_alerts collect report (D5)"
    )
    parser.add_argument("--generated-at", default="", help="timestamp to record (ISO 8601)")
    parser.add_argument("--out", type=Path, default=Path("scorecard.json"))
    parser.add_argument("--skip-static", action="store_true", help="skip the working-tree metrics")
    args = parser.parse_args(argv)
    metrics = [
        *([] if args.skip_static else static_metrics()),
        *coverage_metrics(_read(args.coverage)),
        *golden_metrics(_read(args.golden)),
        *load_metrics(_read(args.load)),
        *mutation_metrics(),
        *([] if args.skip_static else retrieval_metrics()),
        *(
            []
            if args.skip_static
            else axis_metrics(_read(args.ci_history), _read(args.consumers), _read(args.alerts))
        ),
    ]
    document = build(metrics, _revision(), args.generated_at)
    # A requested input that was not produced or is unusable (a crashed step, no branch data, no
    # completed run) fails, as does an unmeasured static metric: never a silent pass.
    requested = {
        "coverage": args.coverage is not None,
        "golden": args.golden is not None,
        "load": args.load is not None,
        "static": not args.skip_static,
    }
    missing = [
        str(path) for path in (args.coverage, args.golden, args.load) if path and not path.is_file()
    ]
    missing += [
        f"{name} (unmeasured)"
        for group, names in GROUPS.items()
        if requested[group]
        for name in names
        if name in document["metrics"] and document["metrics"][name]["status"] == "unmeasured"
    ]
    document["missing_inputs"] = missing
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    for name in document["regressions"]:
        metric = document["metrics"][name]
        sys.stderr.write(
            f"regression: {name} = {metric['value']} ({metric['direction']} baseline {metric['baseline']})\n"
        )
    claim = document["m6_pass_claim"]
    sys.stdout.write(
        f"m6 pass claim: {'allowed' if claim['allowed'] else 'BLOCKED'}"
        f" ({len(claim['blockers'])} blockers: {', '.join(claim['blockers']) or 'none'})\n"
    )
    sys.stdout.write(
        f"scorecard: {len(metrics)} metrics, {len(document['regressions'])} regressions, "
        f"{len(document['unmeasured'])} unmeasured -> {args.out}\n"
    )
    for path in missing:
        sys.stderr.write(f"missing input: {path}\n")
    return 1 if document["regressions"] or missing else 0


if __name__ == "__main__":
    raise SystemExit(main())

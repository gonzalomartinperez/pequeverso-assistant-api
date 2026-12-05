"""CI-history collector (read-only `gh api`): rolling duration, queue time and flake report.

Collects workflow runs of the last `--days` days (default 30) and reports, per workflow:
run count, duration p50/p95 (seconds, `updated_at - run_started_at` of the latest attempt), queue
time p50/p95 (`job.started_at - job.created_at`, sampled from the newest `--jobs-per-workflow`
runs), the first-attempt failure rate and a flake report. The GitHub API exposes only the latest
attempt of a run, so a run with `run_attempt > 1` is counted as a first-attempt failure, and one
whose latest attempt succeeded is listed as a flake. Two runs of the same workflow, commit and event with
opposite conclusions are listed as well.

`ratchets/ci-duration.json` is report-only: `check` prints a warning per workflow whose p95
exceeds `baseline p95 x budget_factor` and exits 0 until its `mode` is set to `enforce`.

Usage: `python -m scripts.ci_history collect --repo OWNER/REPO --out report.json` and
`python -m scripts.ci_history check report.json`. Only GET requests are made.
"""

from __future__ import annotations

import argparse
import json
import math
import subprocess
import sys
from collections import defaultdict
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
BASELINE = ROOT / "ratchets" / "ci-duration.json"
SCHEMA = 1


def parse_time(value: str) -> datetime:
    return datetime.fromisoformat(value)


def percentile(values: list[float], fraction: float) -> float | None:
    """Nearest-rank percentile; None for an empty sample."""
    if not values:
        return None
    ordered = sorted(values)
    rank = max(1, math.ceil(fraction * len(ordered)))
    return round(ordered[rank - 1], 1)


def run_seconds(run: dict[str, Any]) -> float | None:
    if run.get("status") != "completed" or not run.get("run_started_at"):
        return None
    return (parse_time(run["updated_at"]) - parse_time(run["run_started_at"])).total_seconds()


def job_queue_seconds(job: dict[str, Any]) -> float | None:
    if not job.get("started_at") or not job.get("created_at"):
        return None
    return max(0.0, (parse_time(job["started_at"]) - parse_time(job["created_at"])).total_seconds())


def flakes(runs: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """List runs that went green only after a re-run, and commits with opposite conclusions."""
    found = [
        {"run": run["id"], "kind": "rerun-green", "attempts": run["run_attempt"]}
        for run in runs
        if run.get("run_attempt", 1) > 1 and run.get("conclusion") == "success"
    ]
    by_key: dict[tuple[str, str], list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        if run.get("conclusion") in {"success", "failure"} and run.get("head_sha"):
            by_key[(run["head_sha"], run.get("event", ""))].append(run)
    for (sha, event), group in sorted(by_key.items()):
        if {run["conclusion"] for run in group} == {"success", "failure"}:
            found.append(
                {
                    "run": max(run["id"] for run in group),
                    "kind": "mixed-conclusions",
                    "sha": sha,
                    "event": event,
                }
            )
    return found


def summarise(
    runs: list[dict[str, Any]], jobs_by_run: dict[int, list[dict[str, Any]]]
) -> dict[str, Any]:
    """Per-workflow statistics from run and job records (pure: recorded fixtures work)."""
    grouped: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in runs:
        grouped[run["name"]].append(run)
    report: dict[str, Any] = {}
    for name, items in sorted(grouped.items()):
        done = [run for run in items if run.get("conclusion") in {"success", "failure"}]
        durations = [d for run in done if (d := run_seconds(run)) is not None]
        queues = [
            q
            for run in items
            for job in jobs_by_run.get(run["id"], [])
            if (q := job_queue_seconds(job)) is not None
        ]
        first_failures = [
            run for run in done if run.get("run_attempt", 1) > 1 or run["conclusion"] == "failure"
        ]
        report[name] = {
            "runs": len(items),
            "completed": len(done),
            "duration_p50_seconds": percentile(durations, 0.5),
            "duration_p95_seconds": percentile(durations, 0.95),
            "queue_samples": len(queues),
            "queue_p50_seconds": percentile(queues, 0.5),
            "queue_p95_seconds": percentile(queues, 0.95),
            "first_attempt_failures": len(first_failures),
            "first_attempt_failure_rate": round(len(first_failures) / len(done), 4)
            if done
            else None,
            "flakes": flakes(done),
        }
    return report


def gh_get(path: str) -> list[Any]:
    """GET through `gh api --paginate` (read-only); returns the concatenated JSON values."""
    out = subprocess.run(
        ["gh", "api", "--method", "GET", "--paginate", path],
        check=True,
        capture_output=True,
        text=True,
    ).stdout
    decoder, index, values = json.JSONDecoder(), 0, []
    while index < len(out):
        while index < len(out) and out[index].isspace():
            index += 1
        if index >= len(out):
            break
        value, index = decoder.raw_decode(out, index)
        values.append(value)
    return values


def collect(repo: str, days: int, jobs_per_workflow: int, now: datetime) -> dict[str, Any]:
    since = (now - timedelta(days=days)).strftime("%Y-%m-%d")
    runs = [
        run
        for page in gh_get(f"repos/{repo}/actions/runs?created=>={since}&per_page=100")
        for run in page["workflow_runs"]
    ]
    newest: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for run in sorted(runs, key=lambda item: item["created_at"], reverse=True):
        if run.get("status") == "completed" and len(newest[run["name"]]) < jobs_per_workflow:
            newest[run["name"]].append(run)
    jobs_by_run = {
        run["id"]: [
            job
            for page in gh_get(f"repos/{repo}/actions/runs/{run['id']}/jobs?per_page=100")
            for job in page["jobs"]
        ]
        for items in newest.values()
        for run in items
    }
    return {
        "schema_version": SCHEMA,
        "repo": repo,
        "window_days": days,
        "generated_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
        "workflows": summarise(runs, jobs_by_run),
    }


def check(report: dict[str, Any], baseline: dict[str, Any]) -> list[str]:
    """Return one message per workflow whose p95 exceeds its budget (empty when within)."""
    factor = float(baseline["budget_factor"])
    messages = []
    for name, base in baseline["workflows"].items():
        current = report["workflows"].get(name, {}).get("duration_p95_seconds")
        limit = base["duration_p95_seconds"] * factor
        if current is not None and current > limit:
            messages.append(f"{name}: p95 {current}s exceeds {limit:.1f}s (baseline x {factor})")
    return messages


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    gather = sub.add_parser("collect")
    gather.add_argument("--repo", required=True)
    gather.add_argument("--days", type=int, default=30)
    gather.add_argument("--jobs-per-workflow", type=int, default=20)
    gather.add_argument("--out", type=Path, required=True)
    verify = sub.add_parser("check")
    verify.add_argument("report", type=Path)
    verify.add_argument("--baseline", type=Path, default=BASELINE)
    args = parser.parse_args(argv)
    if args.command == "collect":
        report = collect(args.repo, args.days, args.jobs_per_workflow, datetime.now(UTC))
        args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(f"wrote {args.out}: {len(report['workflows'])} workflows")
        return 0
    baseline = json.loads(args.baseline.read_text(encoding="utf-8"))
    messages = check(json.loads(args.report.read_text(encoding="utf-8")), baseline)
    for message in messages:
        print(("::error::" if baseline["mode"] == "enforce" else "::warning::") + message)
    return 1 if messages and baseline["mode"] == "enforce" else 0


if __name__ == "__main__":
    sys.exit(main())

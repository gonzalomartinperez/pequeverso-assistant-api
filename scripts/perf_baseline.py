"""Derive the relative SSE-load perf baseline from real nightly artifacts (read-only `gh api`).

`scripts/scorecard.py` already applies `min(absolute limit, baseline x 1.2)` once `ratchets/perf.json`
carries `ttfe_p95_seconds`, `ttfd_p95_seconds` or `gap_p95_seconds`. This script decides whether
that is justified without inventing numbers: it downloads the `nightly-scorecard` artifact of each
scheduled nightly run (only `sse-load.json` is read, in memory), and a metric gets a baseline only
when at least `MINIMUM` scheduled runs report it. The baseline is the worst observed p95 times 1.25 (a 1.5x budget after the scorecard's 1.2), because
runner variance is large (two runs differed 2.2x in PVA-M2.12) and a median x 1.2 would flake. With
fewer samples the metric stays on its absolute limit and `--check` says so.

Usage: `python -m scripts.perf_baseline --repo OWNER/REPO` prints the derivation and, with
`--write`, updates `ratchets/perf.json` (never raises an existing baseline).
"""

from __future__ import annotations

import argparse
import io
import json
import subprocess
import zipfile
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
PERF = ROOT / "ratchets" / "perf.json"
MINIMUM = 10
# The scorecard multiplies a baseline by 1.2, so storing worst x 1.25 gives a budget of 1.5x the
# worst observed p95: 20% headroom over the worst run would flake the nightly (runner variance ~2x).
HEADROOM = 1.25
METRICS = {
    "ttfe_p95_seconds": ("ttfe_seconds", "p95"),
    "ttfd_p95_seconds": ("ttfd_seconds", "p95"),
    "gap_p95_seconds": ("gap_seconds", "p95"),
}


def extract(report: dict[str, Any]) -> dict[str, float]:
    """Return the p95 values a load report carries (older reports have no first-delta distribution)."""
    found: dict[str, float] = {}
    for name, (group, key) in METRICS.items():
        value = report.get(group, {}).get(key)
        if isinstance(value, int | float):
            found[name] = float(value)
    return found


def derive(samples: list[dict[str, float]], minimum: int = MINIMUM) -> dict[str, dict[str, Any]]:
    """Per metric: sample count, worst observed value and whether it may become a baseline."""
    result: dict[str, dict[str, Any]] = {}
    for name in METRICS:
        values = [sample[name] for sample in samples if name in sample]
        result[name] = {
            "samples": len(values),
            "worst": round(max(values), 4) if values else None,
            "baseline": round(max(values) * HEADROOM, 4) if values else None,
            "enabled": len(values) >= minimum,
        }
    return result


def apply(perf: dict[str, Any], derived: dict[str, dict[str, Any]]) -> dict[str, Any]:
    """Return perf with enabled baselines added; an existing baseline never moves up."""
    updated = dict(perf)
    for name, info in derived.items():
        if not info["enabled"]:
            continue
        previous = updated.get(name)
        updated[name] = info["baseline"] if previous is None else min(previous, info["baseline"])
    return updated


def gh_json(path: str) -> bytes:
    return subprocess.run(
        ["gh", "api", "--method", "GET", path],
        check=True,
        capture_output=True,
    ).stdout


def nightly_samples(repo: str) -> list[tuple[int, dict[str, float]]]:
    listing = json.loads(
        gh_json(f"repos/{repo}/actions/artifacts?name=nightly-scorecard&per_page=100")
    )
    samples: list[tuple[int, dict[str, float]]] = []
    for artifact in listing["artifacts"]:
        run = artifact["workflow_run"]["id"]
        if artifact["expired"]:
            continue
        info = json.loads(gh_json(f"repos/{repo}/actions/runs/{run}"))
        if info["event"] != "schedule" or info["conclusion"] != "success":
            continue
        archive = zipfile.ZipFile(
            io.BytesIO(gh_json(f"repos/{repo}/actions/artifacts/{artifact['id']}/zip"))
        )
        names = [n for n in archive.namelist() if n.endswith("sse-load.json")]
        if names:
            samples.append((run, extract(json.loads(archive.read(names[0])))))
    return samples


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--repo", required=True)
    parser.add_argument("--write", action="store_true")
    args = parser.parse_args(argv)
    samples = nightly_samples(args.repo)
    derived = derive([values for _, values in samples])
    print(json.dumps({"runs": [run for run, _ in samples], "metrics": derived}, indent=2))
    if args.write:
        perf = json.loads(PERF.read_text(encoding="utf-8"))
        PERF.write_text(json.dumps(apply(perf, derived), indent=2) + "\n", encoding="utf-8")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

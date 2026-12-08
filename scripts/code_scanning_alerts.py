"""Count open GitHub code-scanning alerts by tool (read-only, GET only).

Used by the nightly `scorecard-inputs` job (D5, `open_security_alerts`). The API output is treated
as untrusted data: only tool names are read (through `--jq`), each is validated as short text, and
only counts are written. Any failure writes nothing, so the scorecard reports the input as
unmeasured instead of crashing or guessing.

Usage: `python3 -m scripts.code_scanning_alerts collect --repo OWNER/REPO --out alerts.json`
"""

from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from collections import Counter
from pathlib import Path

REPO = re.compile(r"[\w.-]+/[\w.-]+")
TOOL = re.compile(r"[\w .-]{1,64}")
CODEQL = "CodeQL"
OPENSSF = "Scorecard"  # the OpenSSF Scorecard SARIF tool name


def cause(error: subprocess.CalledProcessError) -> str:
    """Map a failed `gh api` call to a fixed cause by HTTP status; never echo its output."""
    match = re.search(r"HTTP (\d{3})", str(error.stderr or ""))
    status = match[1] if match else ""
    return {
        "403": "HTTP 403: the token lacks security-events: read",
        "404": "HTTP 404: code scanning is not enabled for this repository",
    }.get(status, "gh api failed")


def count_tools(lines: str) -> dict[str, int]:
    """Return open alert counts: CodeQL, OpenSSF Scorecard and every other tool together."""
    tools: Counter[str] = Counter()
    for line in lines.splitlines():
        if not line.strip():
            continue
        if TOOL.fullmatch(line.strip()) is None:
            raise ValueError("unexpected tool name in the alert list")
        tools[line.strip()] += 1
    other = sum(count for name, count in tools.items() if name not in {CODEQL, OPENSSF})
    return {"codeql": tools[CODEQL], "scorecard": tools[OPENSSF], "other": other}


def collect(repo: str) -> dict[str, int]:
    """Fetch the open alerts of `repo` (needs `security-events: read`) and count them by tool."""
    if REPO.fullmatch(repo) is None:
        raise ValueError("repo must look like OWNER/REPO")
    out = subprocess.run(
        [
            "gh",
            "api",
            "--method",
            "GET",
            "--paginate",
            f"repos/{repo}/code-scanning/alerts?state=open&per_page=100",
            "--jq",
            ".[].tool.name",
        ],
        check=True,
        capture_output=True,
        text=True,
        timeout=120,
    ).stdout
    return count_tools(out)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    one = sub.add_parser("collect", help="write open alert counts by tool")
    one.add_argument("--repo", required=True)
    one.add_argument("--out", type=Path, required=True)
    args = parser.parse_args(argv)
    try:
        counts = collect(args.repo)
        args.out.write_text(json.dumps({"schema_version": 1, **counts}, indent=2), encoding="utf-8")
    except subprocess.CalledProcessError as error:
        print(
            f"::warning title=code scanning::alerts unavailable ({cause(error)}); left unmeasured"
        )
        return 1
    except (OSError, ValueError, subprocess.SubprocessError) as error:
        print(
            f"::warning title=code scanning::alerts unavailable ({type(error).__name__}); "
            "left unmeasured"
        )
        return 1
    print(f"open code-scanning alerts: {counts}")
    return 0


if __name__ == "__main__":
    sys.exit(main())

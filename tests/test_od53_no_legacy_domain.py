"""OD-53: the retired domain must not appear in any tracked file.

Only the planning documents that state the rule may name it. The allowlist is by exact path,
and the forbidden name is built from parts so this file does not contain it.
"""

from __future__ import annotations

import subprocess
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
LEGACY = "digital" + "products" + "team"
PLAN_ALLOWLIST = frozenset(
    {
        "docs/master-plan/RESUME.md",
        "docs/master-plan/docs-and-community.md",
        "docs/master-plan/owner-decisions-existing.md",
        "docs/master-plan/owner-decisions.md",
        "docs/master-plan/roadmap.md",
    }
)


def _tracked() -> list[str]:
    out = subprocess.run(
        ["git", "ls-files", "-z"],  # noqa: S607
        cwd=ROOT,
        check=True,
        capture_output=True,
    ).stdout
    return [raw.decode() for raw in out.split(b"\0") if raw]


def _mentions_legacy(rel: str) -> bool:
    path = ROOT / rel
    if path.is_symlink() or not path.is_file():
        return False
    text = path.read_bytes().decode("utf-8", errors="ignore").lower()
    return LEGACY in text or LEGACY in rel.lower()


def test_no_tracked_file_outside_the_plan_mentions_the_legacy_domain() -> None:
    offenders = [rel for rel in _tracked() if rel not in PLAN_ALLOWLIST and _mentions_legacy(rel)]
    assert offenders == []


def test_allowlist_has_no_stale_entries() -> None:
    tracked = set(_tracked())
    stale = sorted(rel for rel in PLAN_ALLOWLIST if rel not in tracked or not _mentions_legacy(rel))
    assert stale == []

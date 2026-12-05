"""Package-specific copyleft licence allowlist (ADR-0015).

The shared dependency-review job accepts only a global SPDX allow-list, so it cannot say "LGPL is
fine for psycopg only". This check closes that gap: every installed distribution that declares a
copyleft licence family must be listed in `ratchets/licence-exceptions.json` for exactly that
family, and `dev` exceptions must not be runtime dependencies. Any other LGPL, MPL, GPL, EPL or
similar package fails, even though the global allow-list admits the SPDX identifier.

Usage: `python -m scripts.licence_check` (inspects the current environment).
"""

from __future__ import annotations

import argparse
import json
import re
import sys
import tomllib
from importlib import metadata
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXCEPTIONS = ROOT / "ratchets" / "licence-exceptions.json"
# Ordered: the first matching pattern names the family. Only the head of the free-text License
# field is read, because some packages paste a whole licence text there.
FAMILIES: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("AGPL", re.compile(r"\bAGPL|Affero", re.IGNORECASE)),
    ("LGPL-3.0", re.compile(r"LGPL[-_ ]?v?3|Lesser General Public License v3", re.IGNORECASE)),
    ("LGPL", re.compile(r"\bLGPL|Lesser General Public", re.IGNORECASE)),
    ("GPL", re.compile(r"(?<![A-Z])GPL|GNU General Public", re.IGNORECASE)),
    ("MPL-2.0", re.compile(r"\bMPL[-_ ]?2|Mozilla Public License 2", re.IGNORECASE)),
    ("MPL", re.compile(r"\bMPL|Mozilla Public", re.IGNORECASE)),
    ("EPL", re.compile(r"\bEPL|Eclipse Public", re.IGNORECASE)),
    ("CDDL", re.compile(r"\bCDDL", re.IGNORECASE)),
    ("EUPL", re.compile(r"\bEUPL", re.IGNORECASE)),
    ("SSPL", re.compile(r"\bSSPL", re.IGNORECASE)),
)
HEAD = 200


def normalise(name: str) -> str:
    return re.sub(r"[-_.]+", "-", name).lower()


def copyleft_families(declared: list[str]) -> set[str]:
    """Return every copyleft family named in the declared licence strings."""
    found: set[str] = set()
    for text in declared:
        for family, pattern in FAMILIES:
            if pattern.search(text):
                found.add(family)
                break
    return found


def declared_licences(dist: metadata.Distribution) -> list[str]:
    meta = dist.metadata
    values = [meta.get("License-Expression") or "", (meta.get("License") or "")[:HEAD]]
    values += [c for c in meta.get_all("Classifier", []) if c.startswith("License ::")]
    # An expression such as "MPL-2.0 AND (Apache-2.0 OR MIT)" is one string; split the operators.
    return [part for value in values for part in re.split(r"\s+(?:AND|OR)\s+|[()]", value) if part]


def load_exceptions(path: Path) -> dict[str, tuple[frozenset[str], str]]:
    data = json.loads(path.read_text(encoding="utf-8"))
    result: dict[str, tuple[frozenset[str], str]] = {}
    for name, entry in data["exceptions"].items():
        if entry["scope"] not in {"runtime", "dev"} or not entry["families"]:
            raise ValueError(f"{name}: scope must be runtime or dev and families non-empty")
        result[normalise(name)] = (frozenset(entry["families"]), entry["scope"])
    return result


def runtime_roots(pyproject: Path) -> set[str]:
    """Names of the direct runtime dependencies (extras and version specifiers removed)."""
    project = tomllib.loads(pyproject.read_text(encoding="utf-8"))["project"]
    return {
        normalise(re.split(r"[\s\[<>=!~;@]", dep, maxsplit=1)[0])
        for dep in project.get("dependencies", [])
    }


def check(
    dists: list[metadata.Distribution],
    exceptions: dict[str, tuple[frozenset[str], str]],
    runtime: set[str],
) -> list[str]:
    """Return one failure line per violation."""
    failures: list[str] = []
    seen: set[str] = set()
    for dist in dists:
        name = normalise(dist.metadata["Name"] or "")
        families = copyleft_families(declared_licences(dist))
        if not families or name in seen:
            continue
        seen.add(name)
        allowed = exceptions.get(name)
        if allowed is None:
            failures.append(
                f"{name}: {sorted(families)} has no package-specific exception (ADR-0015)"
            )
        elif not families <= allowed[0]:
            failures.append(
                f"{name}: {sorted(families - allowed[0])} is outside its recorded exception"
            )
        elif allowed[1] == "dev" and name in runtime:
            failures.append(f"{name}: dev-only exception but a direct runtime dependency")
    return failures


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exceptions", type=Path, default=EXCEPTIONS)
    parser.add_argument("--pyproject", type=Path, default=ROOT / "pyproject.toml")
    args = parser.parse_args()
    dists = list(metadata.distributions())
    failures = check(dists, load_exceptions(args.exceptions), runtime_roots(args.pyproject))
    for line in failures:
        print("licence check failed:", line, file=sys.stderr)
    if failures:
        return 1
    print(f"Licence allowlist ok: {len(dists)} distributions inspected.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())

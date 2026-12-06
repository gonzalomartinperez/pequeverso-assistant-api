"""Package-specific licence allowlist: unrelated copyleft packages must fail (ADR-0015)."""

from __future__ import annotations

import json
import subprocess
import sys
from importlib import metadata
from pathlib import Path

import pytest

from scripts.licence_check import (
    EXCEPTIONS,
    check,
    copyleft_families,
    load_exceptions,
    runtime_roots,
)

ROOT = Path(__file__).resolve().parents[1]


def fake(tmp_path: Path, name: str, *lines: str) -> None:
    info = tmp_path / f"{name.replace('-', '_')}-1.0.dist-info"
    info.mkdir()
    (info / "METADATA").write_text(
        "\n".join(["Metadata-Version: 2.4", f"Name: {name}", "Version: 1.0", *lines]) + "\n"
    )


def run(tmp_path: Path, runtime: set[str] | None = None) -> list[str]:
    dists = list(metadata.distributions(path=[str(tmp_path)]))
    return check(dists, load_exceptions(EXCEPTIONS), runtime or set())


def test_unrelated_lgpl_package_fails_even_though_the_spdx_id_is_globally_allowed(
    tmp_path: Path,
) -> None:
    fake(tmp_path, "unrelated-lib", "License-Expression: LGPL-3.0-only")
    failures = run(tmp_path)
    assert failures
    assert "unrelated-lib" in failures[0]


@pytest.mark.parametrize(
    "line",
    [
        "License-Expression: MPL-2.0",
        "Classifier: License :: OSI Approved :: Mozilla Public License 2.0 (MPL 2.0)",
        "License: GNU General Public License v3",
        "Classifier: License :: OSI Approved :: GNU Affero General Public License v3",
    ],
)
def test_other_copyleft_declarations_fail(tmp_path: Path, line: str) -> None:
    fake(tmp_path, "somebody-else", line)
    assert run(tmp_path)


def test_listed_package_passes_only_for_its_recorded_family(tmp_path: Path) -> None:
    fake(tmp_path, "psycopg", "License-Expression: LGPL-3.0-only")
    assert run(tmp_path) == []
    other = tmp_path / "other"
    other.mkdir()
    fake(other, "psycopg", "License-Expression: AGPL-3.0-only")
    assert "outside its recorded exception" in run(other)[0]


def test_dev_exception_cannot_become_a_runtime_dependency(tmp_path: Path) -> None:
    fake(tmp_path, "hypothesis", "License-Expression: MPL-2.0")
    assert run(tmp_path) == []
    assert "runtime" in run(tmp_path, runtime={"hypothesis"})[0]


def test_permissive_and_mixed_expressions_are_not_flagged() -> None:
    assert copyleft_families(["MIT", "Apache-2.0", "BSD-3-Clause"]) == set()
    assert copyleft_families(["MPL-2.0", "Apache-2.0"]) == {"MPL-2.0"}


def test_actual_environment_satisfies_the_allowlist() -> None:
    done = subprocess.run(
        [sys.executable, "-m", "scripts.licence_check"], cwd=ROOT, capture_output=True, text=True
    )
    assert done.returncode == 0, done.stderr


def test_exceptions_file_matches_adr_and_runtime_group() -> None:
    data = json.loads(EXCEPTIONS.read_text())["exceptions"]
    adr = (ROOT / "docs/decisions/ADR-0015-dependency-licence-exceptions.md").read_text()
    for name in data:
        assert name in adr
    assert not {n for n, e in data.items() if e["scope"] == "dev"} & runtime_roots(
        ROOT / "pyproject.toml"
    )


def test_ci_runs_the_check_in_the_static_job() -> None:
    assert "python -m scripts.licence_check" in (ROOT / ".github/workflows/ci.yml").read_text()

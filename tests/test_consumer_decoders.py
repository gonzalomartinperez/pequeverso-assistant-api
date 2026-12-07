"""T18: the consumer decoder runner reports failures, tracked gaps and closed gaps distinctly."""

from __future__ import annotations

import json
import shutil
import subprocess
from pathlib import Path

import pytest
import yaml

ROOT = Path(__file__).resolve().parents[1]
RUNNER = ROOT / "tests/js/consumer-decoders.mts"
PINS = ROOT / ".github/consumer-pins.json"
WORKFLOW = ROOT / ".github/workflows/consumer-decoders.yml"
node = shutil.which("node")


def _consumers(tmp_path: Path, *, reject: str = "") -> tuple[Path, Path]:
    """Stub consumers: the storefront decoder rejects events whose type equals `reject`."""
    sse = tmp_path / "sf/src/features/assistant/adapters"
    sse.mkdir(parents=True)
    (sse / "sse.ts").write_text(
        "export function validateEvent(value: unknown, frameType: string): unknown {\n"
        f'  if (frameType === "{reject}") throw new Error("invalid {reject}");\n'
        "  return value;\n}\n"
    )
    (sse / "validate.ts").write_text(
        "export function parseErrorBody(value: any): { code: string; retryable: boolean } | null {\n"
        "  const e = value?.error;\n"
        '  return e && typeof e.code === "string" && typeof e.retryable === "boolean"\n'
        "    ? { code: e.code, retryable: e.retryable } : null;\n}\n"
    )
    ops = tmp_path / "bo/src/features/operations/adapters"
    ops.mkdir(parents=True)
    (ops / "validate.ts").write_text(
        "export function parseOpsSummary(value: unknown): unknown { return value; }\n"
    )
    return tmp_path / "sf", tmp_path / "bo"


def _run(tmp_path: Path, pins: dict, reject: str = "") -> subprocess.CompletedProcess[str]:
    storefront, backoffice = _consumers(tmp_path, reject=reject)
    pins_file = tmp_path / "pins.json"
    pins_file.write_text(json.dumps(pins))
    assert node is not None
    return subprocess.run(  # noqa: S603
        [
            node,
            str(RUNNER),
            "--storefront",
            str(storefront),
            "--backoffice",
            str(backoffice),
            "--pins",
            str(pins_file),
        ],
        capture_output=True,
        text=True,
        check=False,
        timeout=60,
    )


BASE = {"storefront": {"sha": "a"}, "backoffice": {"sha": "b"}}
PROBLEM_GAP = {
    "consumer": "storefront",
    "case": "errors.problem.json",
    "tracking": "opt-in problem+json is not decoded by the envelope-only parseErrorBody",
}


@pytest.mark.skipif(node is None, reason="node is not installed")
def test_all_cases_decoding_passes(tmp_path: Path) -> None:
    done = _run(tmp_path, BASE | {"known_gaps": [PROBLEM_GAP]})
    assert done.returncode == 0, done.stdout + done.stderr
    assert "ok         storefront:stream.progress.sse" in done.stdout


@pytest.mark.skipif(node is None, reason="node is not installed")
def test_an_untracked_progress_rejection_fails_the_run(tmp_path: Path) -> None:
    done = _run(tmp_path, BASE | {"known_gaps": [PROBLEM_GAP]}, reject="run.progress")
    assert done.returncode == 1
    assert "failed     storefront:stream.progress.sse" in done.stdout


@pytest.mark.skipif(node is None, reason="node is not installed")
def test_a_tracked_gap_is_visible_but_does_not_fail(tmp_path: Path) -> None:
    gap = {
        "consumer": "storefront",
        "case": "stream.progress.sse",
        "tracking": "owner decision G4",
    }
    done = _run(tmp_path, BASE | {"known_gaps": [gap, PROBLEM_GAP]}, reject="run.progress")
    assert done.returncode == 0
    assert "known-gap  storefront:stream.progress.sse" in done.stdout
    assert "::warning title=consumer gap::" in done.stdout


@pytest.mark.skipif(node is None, reason="node is not installed")
def test_a_gap_that_now_decodes_fails_so_the_pin_file_is_updated(tmp_path: Path) -> None:
    gap = {"consumer": "storefront", "case": "stream.progress.sse", "tracking": "x"}
    done = _run(tmp_path, BASE | {"known_gaps": [gap, PROBLEM_GAP]})
    assert done.returncode == 1
    assert "gap-closed storefront:stream.progress.sse" in done.stdout


def test_pins_are_full_shas_and_the_workflow_is_read_only_and_pinned() -> None:
    pins = json.loads(PINS.read_text())
    for name in ("storefront", "backoffice"):
        assert len(pins[name]["sha"]) == 40 and pins[name]["repository"].count("/") == 1
    text = WORKFLOW.read_text()
    workflow = yaml.safe_load(text)
    assert workflow["permissions"] == {}
    assert all(job["permissions"] == {"contents": "read"} for job in workflow["jobs"].values())
    assert "pull_request_target" not in workflow[True]
    assert "secrets." not in text and "persist-credentials: true" not in text
    assert text.count("persist-credentials: false") == 3
    assert "git push" not in text and "gh pr" not in text


def test_workflow_validates_pins_before_output_and_installs_nothing() -> None:
    text = WORKFLOW.read_text()
    assert text.index("bad $key sha") < text.index('>> "$GITHUB_OUTPUT"')
    assert "[0-9a-f]{40}" in text
    for forbidden in ("npm ci", "npm install", "pnpm", "yarn", "npx ", "uv sync", "pip install"):
        assert forbidden not in text


@pytest.mark.skipif(node is None, reason="node is not installed")
def test_problem_details_are_a_visible_gap_until_the_consumer_decodes_them(tmp_path: Path) -> None:
    done = _run(tmp_path, BASE | {"known_gaps": []})
    assert done.returncode == 1  # untracked: the opt-in shape is not decoded by the envelope parser
    assert "failed     storefront:errors.problem.json" in done.stdout
    assert "ok         storefront:errors.json" in done.stdout
    tracked = _run(tmp_path / "t", BASE | {"known_gaps": [PROBLEM_GAP]})
    assert tracked.returncode == 0
    assert "known-gap  storefront:errors.problem.json" in tracked.stdout


def test_the_real_pins_record_the_problem_details_gap() -> None:
    pins = json.loads(PINS.read_text())
    gaps = {(gap["consumer"], gap["case"]) for gap in pins["known_gaps"]}
    assert ("storefront", "errors.problem.json") in gaps

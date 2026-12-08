"""The code-scanning alert counter treats the API output as untrusted and never guesses."""

from __future__ import annotations

import json
import subprocess
from typing import TYPE_CHECKING

import pytest

from scripts import code_scanning_alerts as alerts

if TYPE_CHECKING:
    from pathlib import Path


def test_alerts_are_counted_by_tool() -> None:
    lines = "CodeQL\nScorecard\nScorecard\nSemgrep OSS\n\n"
    assert alerts.count_tools(lines) == {"codeql": 1, "scorecard": 2, "other": 1}
    assert alerts.count_tools("") == {"codeql": 0, "scorecard": 0, "other": 0}


@pytest.mark.parametrize("bad", ['{"x": 1}', "<html>", "a" * 200, "CodeQL; rm -rf /"])
def test_unexpected_tool_names_are_rejected(bad: str) -> None:
    with pytest.raises(ValueError, match="unexpected tool name"):
        alerts.count_tools(bad)


def test_repo_argument_is_validated() -> None:
    with pytest.raises(ValueError, match="OWNER/REPO"):
        alerts.collect("not a repo; echo")


def test_main_writes_counts_and_failures_write_nothing(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    out = tmp_path / "alerts.json"
    monkeypatch.setattr(alerts, "collect", lambda _repo: {"codeql": 0, "scorecard": 3, "other": 0})
    assert alerts.main(["collect", "--repo", "o/r", "--out", str(out)]) == 0
    assert json.loads(out.read_text(encoding="utf-8"))["scorecard"] == 3
    out.unlink()

    def fail(_repo: str) -> dict[str, int]:
        raise subprocess.CalledProcessError(1, "gh")

    monkeypatch.setattr(alerts, "collect", fail)
    assert alerts.main(["collect", "--repo", "o/r", "--out", str(out)]) == 1
    assert not out.exists()


def test_the_api_call_is_read_only(monkeypatch: pytest.MonkeyPatch) -> None:
    seen: list[list[str]] = []

    def run(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
        seen.append(command)
        return subprocess.CompletedProcess(command, 0, stdout="CodeQL\n")

    monkeypatch.setattr(subprocess, "run", run)
    assert alerts.collect("o/r")["codeql"] == 1
    assert seen[0][:4] == ["gh", "api", "--method", "GET"]
    assert "code-scanning/alerts?state=open" in " ".join(seen[0])


@pytest.mark.parametrize(
    ("stderr", "expected"),
    [
        ("gh: Forbidden (HTTP 403) secret-token-text", "HTTP 403"),
        ("gh: Not Found (HTTP 404)", "HTTP 404"),
        ("weird failure with HTTP 500", "gh api failed"),
        ("", "gh api failed"),
    ],
)
def test_failures_map_to_a_fixed_cause_without_echoing_stderr(stderr: str, expected: str) -> None:
    error = subprocess.CalledProcessError(1, "gh", stderr=stderr)
    text = alerts.cause(error)
    assert text.startswith(expected)
    assert "secret-token-text" not in text and "weird failure" not in text


def test_a_write_failure_leaves_the_input_unmeasured(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    monkeypatch.setattr(alerts, "collect", lambda _repo: {"codeql": 0, "scorecard": 0, "other": 0})
    # The output path is a directory, so the write raises OSError.
    assert alerts.main(["collect", "--repo", "o/r", "--out", str(tmp_path)]) == 1
    assert "IsADirectoryError" in capsys.readouterr().out

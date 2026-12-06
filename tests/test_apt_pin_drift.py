"""Apt pin drift check (report only): fixtures for parsing, drift and the never-blocking exit."""

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from scripts import apt_pin_drift as drift

if TYPE_CHECKING:
    import pytest

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = ROOT / "tests/fixtures/debian-packages-sample.txt"
DOCKERFILE = """FROM python:3.14.10-slim-trixie@sha256:abc AS runtime
RUN apt-get -o Acquire::Retries=2 update \\
    && apt-get install -y --no-install-recommends zlib1g=1:1.3.dfsg+really1.3.1-1+deb13u1 \\
        libc6=2.41-12+deb13u5 openssl=3.5.10-1~deb13u1 \\
    && rm -rf /var/lib/apt/lists/*
RUN echo "a=b" && apt-get install other-without-pin
"""


def test_pins_are_read_from_the_install_block_only() -> None:
    assert drift.pins(DOCKERFILE) == {
        "zlib1g": "1:1.3.dfsg+really1.3.1-1+deb13u1",
        "libc6": "2.41-12+deb13u5",
        "openssl": "3.5.10-1~deb13u1",
    }
    assert drift.suite(DOCKERFILE) == "trixie"


def test_the_real_dockerfile_has_pins_and_a_suite() -> None:
    text = (ROOT / "infra/docker/app/Dockerfile").read_text()
    assert len(drift.pins(text)) >= 1
    assert drift.suite(text) in {"trixie", "bookworm", "forky"}


def test_a_dropped_version_is_reported_with_its_replacement() -> None:
    available = drift.parse_packages(SAMPLE.read_text())
    report = drift.drift(drift.pins(DOCKERFILE), available)
    assert [item["package"] for item in report] == ["openssl"]
    assert report[0]["pinned"] == "3.5.10-1~deb13u1"
    assert report[0]["available"] == ["3.5.11-1~deb13u1"]


def test_a_pin_that_is_still_available_is_not_drift() -> None:
    available = drift.parse_packages(SAMPLE.read_text())
    assert (
        drift.drift(
            {"libc6": "2.41-12+deb13u5", "zlib1g": "1:1.3.dfsg+really1.3.1-1+deb13u1"}, available
        )
        == []
    )


def test_a_package_missing_from_the_archive_is_drift() -> None:
    assert drift.drift({"ghost": "1"}, {})[0]["available"] == []


def test_indexes_are_merged_across_pockets() -> None:
    merged = drift.merge({"a": {"1"}}, {"a": {"2"}, "b": {"3"}})
    assert merged == {"a": {"1", "2"}, "b": {"3"}}


def test_main_warns_but_always_exits_zero(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(DOCKERFILE)
    assert drift.main(["--dockerfile", str(dockerfile), "--packages", str(SAMPLE)]) == 0
    out = capsys.readouterr().out
    assert "::warning title=apt pin drift::openssl=3.5.10-1~deb13u1 is gone" in out
    assert "3 pinned, 1 drifted (report only)" in out


def test_unreachable_indexes_do_not_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(DOCKERFILE)

    def offline(_url: str) -> str:
        raise OSError("no network")

    monkeypatch.setattr(drift, "fetch_index", offline)
    assert drift.main(["--dockerfile", str(dockerfile)]) == 0
    assert "unavailable" in capsys.readouterr().out


def test_no_pins_and_no_suite_are_reported_not_failed(
    tmp_path: Path, capsys: pytest.CaptureFixture[str]
) -> None:
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text("FROM scratch\n")
    assert drift.main(["--dockerfile", str(dockerfile)]) == 0
    dockerfile.write_text("RUN apt-get install -y curl=1.0\n")
    assert drift.main(["--dockerfile", str(dockerfile)]) == 0
    assert "cannot read the Debian suite" in capsys.readouterr().out


def test_workflow_is_scheduled_read_only_and_never_edits_the_dockerfile() -> None:
    text = (ROOT / ".github/workflows/apt-pin-drift.yml").read_text()
    workflow = yaml.safe_load(text)
    assert "schedule" in workflow[True] and workflow["permissions"] == {}
    assert workflow["jobs"]["drift"]["permissions"] == {"contents": "read"}
    assert "secrets." not in text and "persist-credentials: false" in text
    assert "git push" not in text and "pull_request_target" not in text


def test_corrupt_or_truncated_indexes_never_fail(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    import lzma

    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(DOCKERFILE)
    truncated = lzma.compress(b"Package: a\nVersion: 1\n\n" * 50)[:-20]

    def broken(_url: str) -> str:
        return lzma.decompress(truncated).decode()

    monkeypatch.setattr(drift, "fetch_index", broken)
    assert drift.main(["--dockerfile", str(dockerfile)]) == 0
    assert "unavailable" in capsys.readouterr().out


def test_a_tiny_index_is_not_trusted(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
) -> None:
    dockerfile = tmp_path / "Dockerfile"
    dockerfile.write_text(DOCKERFILE)
    monkeypatch.setattr(drift, "fetch_index", lambda _url: "Package: a\nVersion: 1\n")
    assert drift.main(["--dockerfile", str(dockerfile)]) == 0
    out = capsys.readouterr().out
    assert "look truncated" in out
    assert "is gone" not in out


def test_pins_stop_at_shell_operators_and_skip_variables() -> None:
    text = (
        "FROM python:3.13-slim-trixie AS build\n"
        "RUN apt-get install -y aa=1.0 && echo bb=2 ; cc=3 | dd=4\n"
        "RUN apt-get install -y ee=${VERSION} ff=5.0\n"
    )
    assert drift.pins(text) == {"aa": "1.0", "ff": "5.0"}


def test_each_pin_uses_the_suite_of_its_own_stage() -> None:
    text = (
        "FROM debian:bookworm AS one\nRUN apt-get install -y aa=1\n"
        "FROM debian:trixie AS two\nRUN apt-get install -y bb=2\n"
    )
    assert drift.pins_by_suite(text) == {"bookworm": {"aa": "1"}, "trixie": {"bb": "2"}}


def test_the_updates_pocket_is_read() -> None:
    assert any("{suite}-updates" in url for url in drift.INDEXES)

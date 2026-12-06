"""Report-only drift check for exact Debian package pins in the application Dockerfile.

`apt-get install pkg=version` pins fail the image build the day Debian publishes a security update
and drops the old version from the archive. This script reads the pins of
`infra/docker/app/Dockerfile`, downloads the `Packages` indexes of the base image's suite and of
its `-security` pocket (read-only HTTP GETs), and reports every pin whose exact version is no longer
available, together with the version that replaced it. It always exits 0 (it warns, it never blocks
a merge), and prints GitHub `::warning` annotations so the owner hears before a pull request breaks.

Usage: `python3 -m scripts.apt_pin_drift` (CI) or `--packages FILE` to read local indexes.
"""

from __future__ import annotations

import argparse
import lzma
import re
import sys
import urllib.request
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parents[1]
DOCKERFILE = ROOT / "infra" / "docker" / "app" / "Dockerfile"
INDEXES = (
    "https://deb.debian.org/debian/dists/{suite}/main/binary-amd64/Packages.xz",
    "https://security.debian.org/debian-security/dists/{suite}-security/main/binary-amd64/Packages.xz",
)
PIN = re.compile(r"(?<![\w:+.=-])([a-z0-9][a-z0-9+.-]+)=([^\s\\&;]+)")
SUITE = re.compile(r"^FROM\s+\S+-(bookworm|trixie|forky)\b", re.MULTILINE)


def apt_install_blocks(dockerfile: str) -> list[str]:
    """Return the text of every RUN instruction that installs packages with apt-get."""
    text = dockerfile.replace("\\\n", " ")
    return [line for line in text.splitlines() if "apt-get" in line and " install " in line]


def pins(dockerfile: str) -> dict[str, str]:
    """Map package name to its exact pinned version."""
    found: dict[str, str] = {}
    for block in apt_install_blocks(dockerfile):
        install = block.split(" install ", 1)[1]
        found.update(PIN.findall(install))
    return found


def suite(dockerfile: str) -> str | None:
    match = SUITE.search(dockerfile)
    return match.group(1) if match else None


def parse_packages(text: str) -> dict[str, set[str]]:
    """Parse a Debian `Packages` index into package name to the set of available versions."""
    available: dict[str, set[str]] = {}
    for stanza in text.split("\n\n"):
        name = version = None
        for line in stanza.splitlines():
            if line.startswith("Package: "):
                name = line[9:].strip()
            elif line.startswith("Version: "):
                version = line[9:].strip()
        if name and version:
            available.setdefault(name, set()).add(version)
    return available


def drift(pinned: dict[str, str], available: dict[str, set[str]]) -> list[dict[str, Any]]:
    """Return one entry per pin whose exact version is not available any more."""
    report: list[dict[str, Any]] = []
    for name, version in sorted(pinned.items()):
        versions = available.get(name, set())
        if version not in versions:
            report.append({"package": name, "pinned": version, "available": sorted(versions)})
    return report


def fetch_index(url: str) -> str:
    # The URLs are fixed https constants above; nothing from the Dockerfile is interpolated into them.
    with urllib.request.urlopen(url, timeout=60) as response:  # noqa: S310
        data: bytes = response.read()
    return lzma.decompress(data).decode("utf-8", errors="replace")


def merge(*indexes: dict[str, set[str]]) -> dict[str, set[str]]:
    merged: dict[str, set[str]] = {}
    for index in indexes:
        for name, versions in index.items():
            merged.setdefault(name, set()).update(versions)
    return merged


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--dockerfile", type=Path, default=DOCKERFILE)
    parser.add_argument("--packages", type=Path, action="append", help="local Packages index")
    args = parser.parse_args(argv)
    text = args.dockerfile.read_text(encoding="utf-8")
    pinned = pins(text)
    if not pinned:
        print("::warning title=apt pins::no exact apt pins found; the check has nothing to do")
        return 0
    if args.packages:
        indexes = [parse_packages(path.read_text(encoding="utf-8")) for path in args.packages]
    else:
        release = suite(text)
        if release is None:
            print("::warning title=apt pins::cannot read the Debian suite from the Dockerfile FROM")
            return 0
        try:
            indexes = [parse_packages(fetch_index(url.format(suite=release))) for url in INDEXES]
        except OSError as error:
            print(f"::warning title=apt pins::package indexes unreachable ({error}); not checked")
            return 0
    report = drift(pinned, merge(*indexes))
    for item in report:
        newer = ", ".join(item["available"]) or "not in the archive"
        print(
            f"::warning title=apt pin drift::{item['package']}={item['pinned']} is gone; "
            f"available: {newer}. The next image build will fail until the pin is updated."
        )
    print(f"apt pins checked: {len(pinned)} pinned, {len(report)} drifted (report only)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

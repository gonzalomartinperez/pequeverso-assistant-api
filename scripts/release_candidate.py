"""Record a release-candidate image (PVA-M6.6, MV-R, DR-13): digest from an OCI archive, never pushed.

Reads the OCI layout tarball written by `docker buildx build --output type=oci`, checks that the
top-level descriptor in `index.json` matches the sha256 of its blob and that every manifest it
references is present with the recorded size and digest, then writes `release-candidate.json`.
Standard library only; makes no network call and publishes nothing.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
import tarfile
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

FROM_DIGEST = re.compile(r"^FROM\s+(?:--\S+\s+)*(\S+@sha256:[0-9a-f]{64})", re.MULTILINE)


def _blob(layout: tarfile.TarFile, name: str) -> bytes:
    try:
        member = layout.extractfile(name)
    except KeyError:
        member = None
    if member is None:
        raise ValueError(f"missing {name} in the OCI archive")
    return member.read()


def _checked_blob(layout: tarfile.TarFile, descriptor: dict[str, Any]) -> bytes:
    digest = str(descriptor["digest"])
    algorithm, _, value = digest.partition(":")
    if algorithm != "sha256":
        raise ValueError(f"unsupported digest {digest}")
    data = _blob(layout, f"blobs/sha256/{value}")
    if hashlib.sha256(data).hexdigest() != value or len(data) != descriptor["size"]:
        raise ValueError(f"blob does not match its descriptor {digest}")
    return data


def archive_digest(archive: Path) -> str:
    """Digest of the single top-level descriptor, after verifying it and its manifests."""
    with tarfile.open(archive) as layout:
        manifests = json.loads(_blob(layout, "index.json"))["manifests"]
        if len(manifests) != 1:
            raise ValueError(f"expected one top-level descriptor, found {len(manifests)}")
        top = manifests[0]
        body = json.loads(_checked_blob(layout, top))
        for child in body.get("manifests", []):
            child_body = json.loads(_checked_blob(layout, child))
            if (
                child.get("annotations", {}).get("vnd.docker.reference.type")
                == "attestation-manifest"
            ):
                continue
            for blob in [child_body.get("config"), *child_body.get("layers", [])]:
                if blob:
                    _checked_blob(layout, blob)
        return str(top["digest"])


def base_images(dockerfile: Path) -> list[str]:
    """Digest-pinned `FROM` references (stage aliases like `FROM build` have none)."""
    return sorted(set(FROM_DIGEST.findall(dockerfile.read_text(encoding="utf-8"))))


def record(args: argparse.Namespace) -> dict[str, Any]:
    return {
        "name": args.name,
        "git_sha": args.git_sha,
        "digest": archive_digest(args.archive),
        "base_images": base_images(args.dockerfile),
        "sbom": args.sbom.name,
        "oci_archive": args.archive.name,
        "builder": args.builder,
        "created_at": datetime.now(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "pushed": False,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--name", required=True)
    parser.add_argument("--git-sha", required=True, type=str)
    parser.add_argument("--archive", required=True, type=Path)
    parser.add_argument("--dockerfile", required=True, type=Path)
    parser.add_argument("--sbom", required=True, type=Path)
    parser.add_argument("--builder", required=True)
    parser.add_argument("--out", required=True, type=Path)
    args = parser.parse_args(argv)
    if not re.fullmatch(r"[0-9a-f]{40}", args.git_sha):
        parser.error("--git-sha must be a full lowercase commit SHA")
    if not args.sbom.is_file():
        parser.error("--sbom file does not exist")
    args.out.write_text(json.dumps(record(args), indent=2) + "\n", encoding="utf-8")
    print(f"{args.name} {json.loads(args.out.read_text())['digest']} (not pushed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

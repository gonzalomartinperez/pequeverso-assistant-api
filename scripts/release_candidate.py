"""Record a release-candidate image (PVA-M6.6, MV-R, DR-13): digest from an OCI archive, never pushed.

Reads the OCI layout tarball written by `docker buildx build --output type=oci`, checks that the
top-level descriptor in `index.json` matches the sha256 of its blob and that every manifest it
references is present with the recorded size and digest, then writes `release-candidate.json`.
It also verifies, before recording anything (all failures raise, so the workflow step fails):

- the BuildKit attestation manifests: every image manifest has one, carrying an SPDX SBOM statement
  with packages and a SLSA provenance statement whose `SERVICE_REVISION` build argument equals
  `--git-sha`;
- the sidecar CycloneDX SBOM: valid format, components present, and bound to this archive (its
  `metadata.component.version` is an image manifest digest of the archive, and every layer it names
  is one of that image's layers);

and records the SHA-256 of the sidecar SBOM and of the archive. Standard library only; makes no
network call and publishes nothing.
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


ATTESTATION = "attestation-manifest"
SPDX = "https://spdx.dev/Document"
PROVENANCE = "https://slsa.dev/provenance/v1"


def _children(layout: tarfile.TarFile) -> list[dict[str, Any]]:
    manifests = json.loads(_blob(layout, "index.json"))["manifests"]
    if len(manifests) != 1:
        raise ValueError(f"expected one top-level descriptor, found {len(manifests)}")
    body = json.loads(_checked_blob(layout, manifests[0]))
    return list(body.get("manifests", []))


def _is_attestation(child: dict[str, Any]) -> bool:
    return bool(child.get("annotations", {}).get("vnd.docker.reference.type") == ATTESTATION)


def _attestation_statements(
    layout: tarfile.TarFile, child: dict[str, Any], target: str
) -> tuple[dict[str, Any], list[Any]]:
    """Read the in-toto statements of one attestation manifest: predicates and their subjects."""
    statements: dict[str, Any] = {}
    subjects: list[Any] = []
    for layer in json.loads(_checked_blob(layout, child)).get("layers", []):
        predicate_type = layer.get("annotations", {}).get("in-toto.io/predicate-type")
        statement = json.loads(_checked_blob(layout, layer))
        if statement.get("predicateType") != predicate_type or "predicate" not in statement:
            raise ValueError(f"malformed in-toto statement for {target}")
        statements[predicate_type] = statement["predicate"]
        subjects.extend(statement.get("subject") or [])
    return statements, subjects


def _check_image_attestations(
    layout: tarfile.TarFile,
    image: dict[str, Any],
    statements: dict[str, Any],
    subjects_of: list[Any],
    git_sha: str,
) -> list[str]:
    """Verify one image's SBOM and provenance; return the layer ids Syft names (diff_ids)."""
    digest = str(image["digest"])
    if not statements.get(SPDX, {}).get("packages"):
        raise ValueError(f"missing or empty SPDX SBOM attestation for {digest}")
    args = (
        statements.get(PROVENANCE, {})
        .get("buildDefinition", {})
        .get("externalParameters", {})
        .get("request", {})
        .get("args", {})
    )
    # BuildKit leaves `subject` empty in OCI archives (the attestation manifest's
    # `vnd.docker.reference.digest` binds it); if a subject is present it must be this image.
    subjects = [item.get("digest", {}).get("sha256") for item in subjects_of]
    if any(f"sha256:{value}" != digest for value in subjects):
        raise ValueError(f"provenance subject for {digest} names another image")
    if args.get("build-arg:SERVICE_REVISION") != git_sha:
        raise ValueError(f"provenance revision for {digest} does not match --git-sha")
    manifest = json.loads(_checked_blob(layout, image))
    config = json.loads(_checked_blob(layout, manifest["config"]))
    # Syft names layers by their uncompressed digest (the config's diff_ids).
    return [str(item) for item in config.get("rootfs", {}).get("diff_ids", [])]


def verify_attestations(archive: Path, git_sha: str) -> dict[str, Any]:
    """Require an SBOM and provenance attestation for every image manifest; return image facts."""
    with tarfile.open(archive) as layout:
        children = _children(layout)
        images = [child for child in children if not _is_attestation(child)]
        if not images:
            raise ValueError("the archive has no image manifest")
        attached: dict[str, tuple[dict[str, Any], list[Any]]] = {}
        for child in children:
            if _is_attestation(child):
                target = child["annotations"].get("vnd.docker.reference.digest", "")
                attached[target] = _attestation_statements(layout, child, target)
        layers: set[str] = set()
        for image in images:
            digest = str(image["digest"])
            if digest not in attached:
                raise ValueError(f"missing attestation for image {digest}")
            statements, subjects = attached[digest]
            layers.update(_check_image_attestations(layout, image, statements, subjects, git_sha))
    return {"images": sorted(str(image["digest"]) for image in images), "layers": layers}


def verify_sidecar_sbom(sbom: Path, images: list[str], layers: set[str]) -> int:
    """Check the CycloneDX sidecar is well formed and describes this archive; return components."""
    try:
        document = json.loads(sbom.read_text(encoding="utf-8"))
    except ValueError as error:
        raise ValueError("the sidecar SBOM is not valid JSON") from error
    if not isinstance(document, dict) or document.get("bomFormat") != "CycloneDX":
        raise ValueError("the sidecar SBOM is not a CycloneDX document")
    components = document.get("components")
    if not isinstance(components, list) or not components:
        raise ValueError("the sidecar SBOM has no components")
    subject = document.get("metadata", {}).get("component", {}).get("version")
    if subject not in images:
        raise ValueError("the sidecar SBOM does not describe an image of this archive")
    named = {
        prop["value"]
        for component in components
        for prop in component.get("properties", [])
        if str(prop.get("name", "")).endswith(":layerID")
    }
    if not named or named - layers:
        raise ValueError("the sidecar SBOM names no layer, or layers that are not in this archive")
    return len(components)


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(1 << 20), b""):
            digest.update(chunk)
    return digest.hexdigest()


def base_images(dockerfile: Path) -> list[str]:
    """Digest-pinned `FROM` references (stage aliases like `FROM build` have none)."""
    return sorted(set(FROM_DIGEST.findall(dockerfile.read_text(encoding="utf-8"))))


def record(args: argparse.Namespace) -> dict[str, Any]:
    facts = verify_attestations(args.archive, args.git_sha)
    components = verify_sidecar_sbom(args.sbom, facts["images"], facts["layers"])
    return {
        "name": args.name,
        "git_sha": args.git_sha,
        "digest": archive_digest(args.archive),
        "base_images": base_images(args.dockerfile),
        "sbom": args.sbom.name,
        "sbom_sha256": sha256_file(args.sbom),
        "sbom_components": components,
        "image_manifests": facts["images"],
        "attestations": ["spdx-sbom", "slsa-provenance-v1"],
        "oci_archive_sha256": sha256_file(args.archive),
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
    try:
        document = record(args)
    except (ValueError, KeyError, TypeError, AttributeError, tarfile.TarError) as error:
        print(f"release candidate verification failed: {error}", file=sys.stderr)
        return 1
    args.out.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")
    print(f"{args.name} {json.loads(args.out.read_text())['digest']} (not pushed)")
    return 0


if __name__ == "__main__":
    sys.exit(main())

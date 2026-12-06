"""MV-R release candidates (PVA-M6.6, DR-13): workflow shape, digest verification, no publication."""

from __future__ import annotations

import hashlib
import io
import json
import re
import tarfile
from pathlib import Path

import pytest
import yaml

from scripts import release_candidate

ROOT = Path(__file__).resolve().parents[1]
WORKFLOW = ROOT / ".github/workflows/release-candidate.yml"
PINNED = re.compile(r"^[\w.-]+/[\w./-]+@[0-9a-f]{40} # v\d+\.\d+\.\d+$")


def _workflow() -> dict:
    data = yaml.safe_load(WORKFLOW.read_text())
    data["on"] = data.pop(True)
    return data


def test_workflow_is_read_only_pinned_and_never_publishes():
    text = WORKFLOW.read_text()
    value = _workflow()
    assert value["permissions"] == {}
    assert {"workflow_dispatch", "schedule", "pull_request"} <= set(value["on"])
    assert "pull_request_target" not in value["on"]
    assert value["on"]["pull_request"]["paths"]
    for job in value["jobs"].values():
        assert job["permissions"] == {"contents": "read"}
        assert "secrets" not in job
    uses = [
        line.split("uses:", 1)[1].strip()
        for line in text.splitlines()
        if line.strip().startswith(("uses:", "- uses:"))
    ]
    assert uses and all(PINNED.match(item) for item in uses)
    assert not re.search(r"--push|push=true|docker (push|login)|registry|ghcr\.io", text)
    assert "type=oci,dest=" in text and "--provenance=mode=max" in text and "--sbom=true" in text
    assert re.search(r"PROMETHEUS_IMAGE: \S+@sha256:[0-9a-f]{64}", text)
    assert {
        i["dockerfile"] for i in value["jobs"]["candidate"]["strategy"]["matrix"]["include"]
    } == {
        "infra/docker/app/Dockerfile",
        "infra/docker/postgres/Dockerfile",
        "infra/docker/neo4j/Dockerfile",
    }


def _layout(path: Path, *, tamper: bool = False) -> str:
    def blob(data: bytes) -> tuple[str, bytes]:
        return hashlib.sha256(data).hexdigest(), data

    child = blob(b'{"layers":[]}')
    index_body = json.dumps(
        {"manifests": [{"digest": f"sha256:{child[0]}", "size": len(child[1])}]}
    ).encode()
    top = blob(index_body)
    index = {"manifests": [{"digest": f"sha256:{top[0]}", "size": len(top[1])}]}
    with tarfile.open(path, "w") as layout:
        for name, data in (
            ("index.json", json.dumps(index).encode()),
            (f"blobs/sha256/{top[0]}", index_body),
            (f"blobs/sha256/{child[0]}", b"tampered" if tamper else child[1]),
        ):
            info = tarfile.TarInfo(name)
            info.size = len(data)
            layout.addfile(info, io.BytesIO(data))
    return f"sha256:{top[0]}"


def test_archive_digest_is_verified_against_blobs(tmp_path: Path):
    good = tmp_path / "good.tar"
    expected = _layout(good)
    assert release_candidate.archive_digest(good) == expected
    bad = tmp_path / "bad.tar"
    _layout(bad, tamper=True)
    with pytest.raises(ValueError, match="does not match"):
        release_candidate.archive_digest(bad)


SHA = "a" * 40
LAYER_ID = "sha256:" + "1" * 64


def _put(entries: dict[str, bytes], data: bytes) -> dict[str, object]:
    digest = hashlib.sha256(data).hexdigest()
    entries[f"blobs/sha256/{digest}"] = data
    return {"digest": f"sha256:{digest}", "size": len(data)}


def _candidate(
    path: Path,
    *,
    attestation: bool = True,
    spdx: bool = True,
    provenance_sha: str = SHA,
    statement_type: str | None = None,
    subject: str | None = None,
) -> tuple[str, str]:
    """A BuildKit-shaped OCI layout: image manifest plus its in-toto attestation manifest."""
    entries: dict[str, bytes] = {}
    config = _put(entries, json.dumps({"rootfs": {"diff_ids": [LAYER_ID]}}).encode())
    layer = _put(entries, b"layer-bytes")
    image = _put(entries, json.dumps({"config": config, "layers": [layer]}).encode())
    children = [{"mediaType": "application/vnd.oci.image.manifest.v1+json", **image}]
    if attestation:
        sbom_type = "https://spdx.dev/Document"
        packages = [{"name": "x"}] if spdx else []
        provenance = {
            "buildDefinition": {
                "externalParameters": {
                    "request": {"args": {"build-arg:SERVICE_REVISION": provenance_sha}}
                }
            }
        }
        layers = []
        for kind, predicate in (
            (sbom_type, {"packages": packages}),
            ("https://slsa.dev/provenance/v1", provenance),
        ):
            statement: dict[str, object] = {
                "predicateType": statement_type or kind,
                "predicate": predicate,
            }
            if subject:
                value = image["digest"].removeprefix("sha256:") if subject == "image" else subject  # type: ignore[union-attr]
                statement["subject"] = [{"digest": {"sha256": value}}]
            blob = _put(entries, json.dumps(statement).encode())
            layers.append({**blob, "annotations": {"in-toto.io/predicate-type": kind}})
        manifest = _put(entries, json.dumps({"layers": layers}).encode())
        children.append(
            {
                **manifest,
                "annotations": {
                    "vnd.docker.reference.type": "attestation-manifest",
                    "vnd.docker.reference.digest": image["digest"],
                },
            }
        )
    top = _put(entries, json.dumps({"manifests": children}).encode())
    entries["index.json"] = json.dumps({"manifests": [top]}).encode()
    with tarfile.open(path, "w") as layout:
        for name, data in entries.items():
            info = tarfile.TarInfo(name)
            info.size = len(data)
            layout.addfile(info, io.BytesIO(data))
    return str(top["digest"]), str(image["digest"])


def _sbom(path: Path, subject: str, **changes: object) -> Path:
    document: dict[str, object] = {
        "bomFormat": "CycloneDX",
        "metadata": {"component": {"version": subject}},
        "components": [
            {"name": "libc", "properties": [{"name": "syft:location:0:layerID", "value": LAYER_ID}]}
        ],
    }
    path.write_text(json.dumps(document | changes))
    return path


def _args(tmp_path: Path, archive: Path, sbom: Path, sha: str = SHA) -> list[str]:
    return [
        "--name=pequeverso-assistant-api",
        f"--git-sha={sha}",
        f"--archive={archive}",
        f"--dockerfile={ROOT / 'infra/docker/app/Dockerfile'}",
        f"--sbom={sbom}",
        "--builder=test",
        f"--out={tmp_path / 'release-candidate.json'}",
    ]


def test_record_is_not_pushed_checksummed_and_lists_base_digests(tmp_path: Path):
    archive = tmp_path / "x.oci.tar"
    digest, image = _candidate(archive)
    sbom = _sbom(tmp_path / "x.sbom.cdx.json", image)
    assert release_candidate.main(_args(tmp_path, archive, sbom)) == 0
    data = json.loads((tmp_path / "release-candidate.json").read_text())
    assert data["pushed"] is False and data["digest"] == digest
    assert data["sbom"] == "x.sbom.cdx.json" and data["git_sha"] == SHA
    assert data["sbom_sha256"] == hashlib.sha256(sbom.read_bytes()).hexdigest()
    assert data["oci_archive_sha256"] == hashlib.sha256(archive.read_bytes()).hexdigest()
    assert data["image_manifests"] == [image] and data["sbom_components"] == 1
    assert data["attestations"] == ["spdx-sbom", "slsa-provenance-v1"]
    assert data["base_images"] and all("@sha256:" in item for item in data["base_images"])


@pytest.mark.parametrize(
    ("candidate", "match"),
    [
        ({"attestation": False}, "missing attestation"),
        ({"spdx": False}, "SPDX SBOM"),
        ({"provenance_sha": "b" * 40}, "does not match --git-sha"),
        ({"statement_type": "https://example.com/other"}, "malformed in-toto"),
        ({"subject": "9" * 64}, "names another image"),
    ],
)
def test_missing_or_wrong_attestation_fails(tmp_path: Path, candidate: dict, match: str):
    archive = tmp_path / "x.oci.tar"
    _, image = _candidate(archive, **candidate)
    sbom = _sbom(tmp_path / "s.json", image)
    with pytest.raises(ValueError, match=match):
        release_candidate.record(release_candidate_args(tmp_path, archive, sbom))


def release_candidate_args(tmp_path: Path, archive: Path, sbom: Path):
    import argparse

    return argparse.Namespace(
        name="n",
        git_sha=SHA,
        archive=archive,
        dockerfile=ROOT / "infra/docker/app/Dockerfile",
        sbom=sbom,
        builder="b",
    )


@pytest.mark.parametrize(
    "change",
    [
        {"subject": "sha256:" + "9" * 64},
        {"bomFormat": "SPDX"},
        {"components": []},
        {"components": [{"name": "no-layer-info"}]},
        {
            "components": [
                {"properties": [{"name": "syft:location:0:layerID", "value": "sha256:" + "7" * 64}]}
            ]
        },
    ],
)
def test_mismatched_or_malformed_sidecar_sbom_fails(tmp_path: Path, change: dict):
    archive = tmp_path / "x.oci.tar"
    _, image = _candidate(archive)
    changes = dict(change)
    subject = changes.pop("subject", image)
    sbom = _sbom(tmp_path / "s.json", subject, **changes)
    assert release_candidate.main(_args(tmp_path, archive, sbom)) == 1
    assert not (tmp_path / "release-candidate.json").exists()


def test_a_sidecar_that_is_not_json_fails(tmp_path: Path):
    archive = tmp_path / "x.oci.tar"
    _candidate(archive)
    sbom = tmp_path / "s.json"
    sbom.write_text("not json")
    assert release_candidate.main(_args(tmp_path, archive, sbom)) == 1


def test_record_rejects_a_short_revision(tmp_path: Path):
    with pytest.raises(SystemExit):
        release_candidate.main(
            [
                "--name=n",
                "--git-sha=abc",
                "--archive=a",
                "--dockerfile=d",
                "--sbom=s",
                "--builder=b",
                f"--out={tmp_path / 'o'}",
            ]
        )


def _layout_with_layer(path: Path, *, drop: str = "", tamper_layer: bool = False) -> None:
    def blob(data: bytes) -> tuple[str, bytes]:
        return hashlib.sha256(data).hexdigest(), data

    layer = blob(b"layer-bytes")
    child = blob(json.dumps({"layers": [{"digest": f"sha256:{layer[0]}", "size": 11}]}).encode())
    top_body = json.dumps(
        {"manifests": [{"digest": f"sha256:{child[0]}", "size": len(child[1])}]}
    ).encode()
    top = blob(top_body)
    index = {"manifests": [{"digest": f"sha256:{top[0]}", "size": len(top[1])}]}
    entries = {
        "index.json": json.dumps(index).encode(),
        f"blobs/sha256/{top[0]}": top_body,
        f"blobs/sha256/{child[0]}": child[1],
        f"blobs/sha256/{layer[0]}": b"layer-BYTES" if tamper_layer else layer[1],
    }
    with tarfile.open(path, "w") as layout:
        for name, data in entries.items():
            if name == drop:
                continue
            info = tarfile.TarInfo(name)
            info.size = len(data)
            layout.addfile(info, io.BytesIO(data))


def test_layer_tampering_is_detected(tmp_path: Path):
    bad = tmp_path / "layer.tar"
    _layout_with_layer(bad, tamper_layer=True)
    with pytest.raises(ValueError, match="does not match"):
        release_candidate.archive_digest(bad)


def test_missing_blob_is_a_value_error(tmp_path: Path):
    missing = tmp_path / "missing.tar"
    _layout_with_layer(missing, drop="index.json")
    with pytest.raises(ValueError, match="missing"):
        release_candidate.archive_digest(missing)


def test_workflow_scans_and_smokes_the_archived_candidate():
    text = WORKFLOW.read_text()
    steps = [step["name"] for step in _workflow()["jobs"]["candidate"]["steps"]]
    assert any("Vulnerability scan of the archived candidate" in name for name in steps)
    assert any("Smoke the archived API candidate" in name for name in steps)
    assert "image: oci-archive:${{ runner.temp }}/out/${{ matrix.name }}.oci.tar" in text
    assert "fail-build: ${{ matrix.name == 'pequeverso-assistant-api' }}" in text
    # verification runs before the scan, the smoke and the upload
    assert steps.index("Record the verified digest (release-candidate.json)") < steps.index(
        "Upload the candidate (CI artifact only)"
    )


def test_malformed_json_shapes_exit_cleanly(tmp_path: Path):
    archive = tmp_path / "x.oci.tar"
    _, image = _candidate(archive)
    sbom = _sbom(tmp_path / "s.json", image, components=["not-a-dict"])
    assert release_candidate.main(_args(tmp_path, archive, sbom)) == 1


def test_a_matching_provenance_subject_is_accepted(tmp_path: Path):
    archive = tmp_path / "x.oci.tar"
    _, image = _candidate(archive, subject="image")
    sbom = _sbom(tmp_path / "s.json", image)
    assert release_candidate.main(_args(tmp_path, archive, sbom)) == 0


def test_smoke_runs_after_the_scan_on_the_containerd_store():
    steps = {step["name"]: step for step in _workflow()["jobs"]["candidate"]["steps"]}
    names = list(steps)
    scan = next(n for n in names if n.startswith("Vulnerability scan of the archived"))
    smoke = next(n for n in names if n.startswith("Smoke the archived"))
    assert names.index(smoke) > names.index(scan)
    assert "containerd-snapshotter" in steps[smoke]["run"]
    assert names.index(smoke) < names.index("Upload the candidate (CI artifact only)")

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


def test_record_is_not_pushed_and_lists_base_digests(tmp_path: Path):
    archive = tmp_path / "x.oci.tar"
    digest = _layout(archive)
    sbom = tmp_path / "x.sbom.cdx.json"
    sbom.write_text("{}")
    out = tmp_path / "release-candidate.json"
    args = [
        "--name=pequeverso-assistant-api",
        f"--git-sha={'a' * 40}",
        f"--archive={archive}",
        f"--dockerfile={ROOT / 'infra/docker/app/Dockerfile'}",
        f"--sbom={sbom}",
        "--builder=test",
        f"--out={out}",
    ]
    assert release_candidate.main(args) == 0
    data = json.loads(out.read_text())
    assert data["pushed"] is False and data["digest"] == digest
    assert data["sbom"] == "x.sbom.cdx.json" and data["git_sha"] == "a" * 40
    assert data["base_images"] and all("@sha256:" in item for item in data["base_images"])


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

"""Secrets inventory (PVA-M6.6, MV-R): every setting is named, secrets are classified, no values."""

from __future__ import annotations

import re
from pathlib import Path

import yaml
from pydantic import SecretStr

from app.bootstrap.config import Settings
from app.bootstrap.env_schema import JOB_VARIABLES, env_schema

ROOT = Path(__file__).resolve().parents[1]
INVENTORY = (ROOT / "docs/reference/secrets-inventory.md").read_text(encoding="utf-8")
SECRETS_SECTION = INVENTORY.split("## Secrets", 1)[1].split("## Plain configuration", 1)[0]
LISTED = set(re.findall(r"`([A-Z][A-Z0-9_]+)`", INVENTORY))


def test_every_setting_and_job_variable_is_named():
    expected = {name.upper() for name in Settings.model_fields}
    expected |= {name for name, _ in JOB_VARIABLES}
    assert expected <= LISTED, sorted(expected - LISTED)


def test_every_secret_setting_is_in_the_secrets_table():
    secrets = {v["name"] for v in env_schema()["variables"] if v["secret"]}
    secrets |= {name for name, _ in JOB_VARIABLES}
    assert secrets and all(f"| `{name}` |" in SECRETS_SECTION for name in secrets)
    secret_fields = {n.upper() for n, f in Settings.model_fields.items() if SecretStr in _args(f)}
    assert secret_fields <= secrets


def _args(field: object) -> tuple[object, ...]:
    annotation = field.annotation  # type: ignore[attr-defined]
    return (annotation, *getattr(annotation, "__args__", ()))


def test_sops_template_has_only_placeholders_for_the_inventory_names():
    text = (ROOT / "deploy/secrets.sops.example.yaml").read_text(encoding="utf-8")
    assert text.startswith("# TEMPLATE ONLY")
    data = yaml.safe_load(text)["pequeverso-assistant-api"]
    values = {**data["runtime"], **data["jobs"]}
    assert set(values.values()) == {"ENC-PLACEHOLDER"}
    assert set(values) <= LISTED


def test_coolify_template_is_disabled_digest_pinned_and_names_only():
    text = (ROOT / "deploy/coolify/pequeverso-assistant-api.example.yaml").read_text()
    data = yaml.safe_load(text)
    assert data["apply_enabled"] is False
    assert "@sha256:PLACEHOLDER" in data["resource"]["image"]
    assert data["healthcheck"]["liveness"]["path"] == "/healthz"
    assert data["healthcheck"]["readiness"]["path"] == "/readyz"
    assert data["resources"]["memory"] == "256m" and data["resources"]["cpus"] == 0.5
    names = set(data["environment"]["plain"]) | set(data["environment"]["secret_refs"])
    assert names <= {n.upper() for n in Settings.model_fields}

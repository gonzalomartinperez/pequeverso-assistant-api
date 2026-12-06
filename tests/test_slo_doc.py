"""Every alert that names an SLO must name one defined in docs/reference/slo.md."""

from __future__ import annotations

import re
from pathlib import Path

import yaml

ROOT = Path(__file__).resolve().parents[1]
SLO_DOC = (ROOT / "docs/reference/slo.md").read_text(encoding="utf-8")
ALERTS = yaml.safe_load((ROOT / "deploy/monitoring/alerts.yml").read_text(encoding="utf-8"))


def alert_rules() -> list[dict[str, object]]:
    return [rule for group in ALERTS["groups"] for rule in group["rules"] if "alert" in rule]


def defined_slos() -> set[str]:
    return set(re.findall(r"^\| `(SLO-[A-Z]+)` \|", SLO_DOC, re.MULTILINE))


def test_alerts_reference_defined_slos_and_are_documented() -> None:
    slos = defined_slos()
    assert slos, "slo.md must define SLO ids in its objectives table"
    referencing = [rule for rule in alert_rules() if "slo" in rule["labels"]]  # type: ignore[operator]
    assert referencing, "burn-rate alerts must carry an slo label"
    for rule in referencing:
        assert rule["labels"]["slo"] in slos, rule["alert"]  # type: ignore[index]
        assert f"`{rule['alert']}`" in SLO_DOC, rule["alert"]


def test_burn_rate_alerts_use_standard_multi_window_thresholds() -> None:
    exprs = {
        rule["alert"]: str(rule["expr"])
        for rule in alert_rules()
        if "slo" in rule["labels"] and "Burn" in str(rule["alert"])  # type: ignore[operator]
    }
    assert exprs
    for name, expr in exprs.items():
        fast = name.endswith("Fast")
        assert ("14.4" in expr) == fast and ("6 *" in expr) == (not fast), name


def test_streaming_alerts_use_exported_metric_names() -> None:
    telemetry = (ROOT / "app/adapters/observability/telemetry.py").read_text(encoding="utf-8")
    alerts = (ROOT / "deploy/monitoring/alerts.yml").read_text(encoding="utf-8")
    used = set(re.findall(r"pequeverso_sse_\w+?(?=_bucket|_count|\W)", alerts))
    assert used == {
        "pequeverso_sse_first_event_seconds",
        "pequeverso_sse_first_delta_seconds",
        "pequeverso_sse_event_gap_seconds",
    }
    for name in used:
        assert f'"{name}"' in telemetry, name
    assert "Not exported" not in SLO_DOC

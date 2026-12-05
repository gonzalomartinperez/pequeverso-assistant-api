"""Streaming UX limits for the live lane (PVA-M5.1): first visible text and the longest silence.

Pure functions over timings a client measured, so the verdict is testable without a provider. The
fixture lane asserts the same ideas in `tests/load/sse_load.py` (p95 of time to first delta and of
inter-event gaps). The live limits are generous starting points: the first real pass^3 run
(master plan PVA-M3.7, spend-gated) records the measured baseline, after which the limits ratchet.
"""

from __future__ import annotations

from typing import Any

# Seconds. First visible answer text (first non-empty delta, else the completed message).
LIVE_FIRST_VISIBLE_LIMIT = 8.0
# Longest silence between two data events of one stream; the 15 s keep-alive comment is not an event.
LIVE_MAX_GAP_LIMIT = 6.0


def streaming_ux(first_visible_seconds: float | None, gaps_seconds: list[float]) -> dict[str, Any]:
    """Judge one completed stream; `findings` names every limit that was missed or unmeasured."""
    findings: list[str] = []
    if first_visible_seconds is None:
        findings.append("first_visible_unmeasured")
    elif first_visible_seconds >= LIVE_FIRST_VISIBLE_LIMIT:
        findings.append("first_visible_too_slow")
    longest = max(gaps_seconds, default=None)
    if longest is not None and longest >= LIVE_MAX_GAP_LIMIT:
        findings.append("gap_too_long")
    return {
        "ok": not findings,
        "findings": findings,
        "first_visible_seconds": first_visible_seconds,
        "max_gap_seconds": longest,
    }

"""PVA-M5.1: the live lane judges time to first visible text and the longest silence."""

from __future__ import annotations

import pytest

from evals.streaming_ux import LIVE_FIRST_VISIBLE_LIMIT, LIVE_MAX_GAP_LIMIT, streaming_ux


def test_a_prompt_steady_stream_is_ok() -> None:
    verdict = streaming_ux(1.2, [0.1, 0.4, 0.2])
    assert verdict == {
        "ok": True,
        "findings": [],
        "first_visible_seconds": 1.2,
        "max_gap_seconds": 0.4,
    }


@pytest.mark.parametrize(
    ("first", "gaps", "finding"),
    [
        (LIVE_FIRST_VISIBLE_LIMIT, [0.1], "first_visible_too_slow"),
        (None, [0.1], "first_visible_unmeasured"),
        (1.0, [0.1, LIVE_MAX_GAP_LIMIT], "gap_too_long"),
    ],
)
def test_limits_are_strict_and_unmeasured_is_a_finding(
    first: float | None, gaps: list[float], finding: str
) -> None:
    verdict = streaming_ux(first, gaps)
    assert not verdict["ok"] and verdict["findings"] == [finding]


def test_a_single_event_has_no_gap_to_judge() -> None:
    assert streaming_ux(0.5, [])["max_gap_seconds"] is None

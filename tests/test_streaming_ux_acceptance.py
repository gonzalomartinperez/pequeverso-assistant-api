"""PVA-M5.1 acceptance on the real SSE body, with no wall-clock assumptions.

The producer is blocked on an asyncio.Event, so the order of frames is decided by the test, not by
the host load: a keep-alive can only appear while the run is silent, and progress frames are
delivered while the answer is still being produced. Timings are fed to the same judges the live
lane and the nightly load use (`evals.streaming_ux`, `tests.load.sse_load`).
"""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from app.application.chat import AnswerDelta, Run, RunProgress, RunStarted
from app.presentation.streaming import sse_body
from evals.streaming_ux import LIVE_FIRST_VISIBLE_LIMIT, LIVE_MAX_GAP_LIMIT, streaming_ux
from tests.load.sse_load import (
    GAP_P95_LIMIT,
    TTFD_P95_LIMIT,
    SSEParser,
    event_timings,
    visible_text,
)
from tests.support import FixedClock

if TYPE_CHECKING:
    from collections.abc import AsyncIterator

    from app.application.chat import RunEvent

HEARTBEAT = 0.01  # only bounds how soon a keep-alive may appear; frame order never depends on it


class ScriptedRun(Run):
    """Yield scripted events; an `asyncio.Event` item blocks the run until the test sets it."""

    def __init__(self, script: list[RunEvent | asyncio.Event]) -> None:
        super().__init__("run_ux_acceptance")
        self.script = script

    async def events(self) -> AsyncIterator[RunEvent]:
        for item in self.script:
            if isinstance(item, asyncio.Event):
                await item.wait()
            else:
                yield item


def _frames(chunk: bytes) -> list[dict[str, object]]:
    return SSEParser().feed(chunk, final=True)


async def _collect(run: Run, *, progress: bool, on_chunk: object = None) -> list[tuple[str, bytes]]:
    """Return ('comment' | 'event', chunk) pairs in arrival order."""
    seen: list[tuple[str, bytes]] = []
    # A regression that withholds a frame fails after 5 s instead of hanging the suite.
    async with asyncio.timeout(5):
        async for chunk in sse_body(run, FixedClock(), HEARTBEAT, progress=progress):
            kind = "comment" if chunk.startswith(b":") else "event"
            seen.append((kind, chunk))
            if callable(on_chunk):
                on_chunk(kind, chunk)
    return seen


def test_keep_alive_fills_silence_and_is_never_an_event() -> None:
    async def scenario() -> list[tuple[str, bytes]]:
        gate = asyncio.Event()
        run = ScriptedRun([RunStarted("run_ux_acceptance", None), gate, AnswerDelta("Hola.")])

        def release_after_keep_alive(kind: str, _: bytes) -> None:
            if kind == "comment":
                gate.set()  # the producer resumes only after a keep-alive was observed

        return await _collect(run, progress=False, on_chunk=release_after_keep_alive)

    seen = asyncio.run(scenario())
    kinds = [kind for kind, _ in seen]
    first_comment = kinds.index("comment")
    assert kinds[0] == "event"  # run.started goes out immediately, before any keep-alive
    assert kinds[first_comment + 1] == "event"  # the delta is the next frame after the keep-alive
    assert all(chunk == b": keep-alive\n\n" for kind, chunk in seen if kind == "comment")
    parsed = [event for kind, chunk in seen if kind == "event" for event in _frames(chunk)]
    assert [event["type"] for event in parsed][-2:] == ["message.delta", "run.failed"]
    assert parsed[1]["type"] == "message.delta"  # nothing sits between run.started and the delta
    # Sequence numbers are contiguous: keep-alives never consume one.
    assert [event["sequence"] for event in parsed] == list(range(len(parsed)))


def test_progress_frames_are_delivered_while_the_answer_is_still_blocked() -> None:
    async def scenario() -> tuple[list[str], list[str]]:
        gate = asyncio.Event()
        script: list[RunEvent | asyncio.Event] = [
            RunStarted("run_ux_acceptance", None),
            RunProgress("understanding"),
            RunProgress("reading"),
            gate,
            AnswerDelta("Respuesta."),
        ]
        before_gate: list[str] = []
        after_gate: list[str] = []

        def record(kind: str, chunk: bytes) -> None:
            if kind != "event":
                return
            for event in _frames(chunk):
                (after_gate if gate.is_set() else before_gate).append(str(event["type"]))
                # Release the producer as soon as both progress frames reached the client.
                if event["type"] == "run.progress" and before_gate.count("run.progress") == 2:
                    gate.set()

        await _collect(ScriptedRun(script), progress=True, on_chunk=record)
        return before_gate, after_gate

    before, after = asyncio.run(scenario())
    assert before == ["run.started", "run.progress", "run.progress"]
    assert after[0] == "message.delta"  # progress never held the answer back


def test_progress_is_dropped_without_opt_in_and_sequences_stay_contiguous() -> None:
    script: list[RunEvent | asyncio.Event] = [
        RunStarted("run_ux_acceptance", None),
        RunProgress("reading"),
        AnswerDelta("Hola."),
    ]
    seen = asyncio.run(_collect(ScriptedRun(script), progress=False))
    types = [event["type"] for kind, chunk in seen if kind == "event" for event in _frames(chunk)]
    assert types == ["run.started", "message.delta", "run.failed"]
    sequences = [e["sequence"] for k, c in seen if k == "event" for e in _frames(c)]
    assert sequences == [0, 1, 2]  # the dropped progress event spent no sequence number


def test_a_stream_that_ends_without_a_terminal_event_gets_one() -> None:
    seen = asyncio.run(
        _collect(ScriptedRun([RunStarted("run_ux_acceptance", None)]), progress=False)
    )
    last = [event for kind, chunk in seen if kind == "event" for event in _frames(chunk)][-1]
    assert last["type"] == "run.failed" and last["code"] == "generation_failed"


def test_synthetic_timeline_is_judged_by_the_live_and_nightly_helpers() -> None:
    # Not the real stream: arrival times of data events on a synthetic monotonic timeline,
    # judged by the helpers the live lane and the nightly load use. Keep-alives are not data events.
    started = 100.0
    arrivals = [100.4, 100.9, 101.2]  # run.started, empty delta, first visible delta
    first_event, gaps = event_timings(started, arrivals)
    assert first_event is not None and round(first_event, 1) == 0.4
    assert [round(gap, 1) for gap in gaps] == [0.5, 0.3]
    events = [
        {"type": "run.started"},
        {"type": "message.delta", "text": "  "},
        {"type": "message.delta", "text": "Hola"},
    ]
    first_visible = next(
        arrival - started
        for event, arrival in zip(events, arrivals, strict=True)
        if visible_text(event)
    )
    assert round(first_visible, 1) == 1.2
    assert streaming_ux(first_visible, gaps)["ok"] is True
    # The same judges flag a slow first answer and a long silence on the live and fixture lanes.
    assert "first_visible_too_slow" in streaming_ux(LIVE_FIRST_VISIBLE_LIMIT, [0.1])["findings"]
    assert "gap_too_long" in streaming_ux(1.0, [LIVE_MAX_GAP_LIMIT])["findings"]
    assert (
        0 < GAP_P95_LIMIT <= LIVE_MAX_GAP_LIMIT and 0 < TTFD_P95_LIMIT <= LIVE_FIRST_VISIBLE_LIMIT
    )

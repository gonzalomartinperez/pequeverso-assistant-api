"""SSE encoding, keep-alive comments and guaranteed run cleanup."""

from __future__ import annotations

import asyncio
import logging
from typing import TYPE_CHECKING, Any, TypedDict, Unpack

from starlette.responses import StreamingResponse

from app.application.chat import (
    AnswerCompleted,
    AnswerDelta,
    Run,
    RunCancelled,
    RunEvent,
    RunFailed,
    RunProgress,
    RunStarted,
)
from app.domain.errors import RETRYABLE, FailureCode
from app.presentation.events import (
    WIRE_EVENT_TYPES,
    MessageCompletedEvent,
    MessageDeltaEvent,
    RunCancelledEvent,
    RunCompletedEvent,
    RunFailedEvent,
    RunProgressEvent,
    RunStartedEvent,
)
from app.presentation.schemas import MessageOut

if TYPE_CHECKING:
    from collections.abc import (
        AsyncGenerator,
        AsyncIterator,
        Awaitable,
        Callable,
        Mapping,
        Sequence,
    )

    from starlette.background import BackgroundTask
    from starlette.types import Receive, Scope, Send

    from app.application.ports import Clock
    from app.domain.conversation import Message
    from app.presentation.events import StreamEvent


class _StreamingOptions(TypedDict, total=False):
    status_code: int
    headers: Mapping[str, str] | None
    media_type: str | None
    background: BackgroundTask | None


log = logging.getLogger(__name__)

SSE_HEADERS = {
    "Cache-Control": "no-cache, no-store, no-transform",
    "X-Accel-Buffering": "no",
    "Connection": "keep-alive",
}
STREAM_FAILURES = frozenset(
    {
        "budget_exhausted",
        "provider_unavailable",
        "generation_failed",
        "timeout",
        "catalog_unavailable",
        "busy",
    }
)


def encode(event: StreamEvent) -> bytes:
    """Encode a wire event as an SSE frame with an ID, type, and JSON data."""
    if not isinstance(event, WIRE_EVENT_TYPES):
        raise TypeError(f"not a wire event: {type(event).__name__}")
    # `sources_found` is omitted, not null, when unknown; other events keep their explicit nulls.
    data = event.model_dump_json(exclude_none=event.type == "run.progress")
    return f"id: {event.sequence}\nevent: {event.type}\ndata: {data}\n\n".encode()


type BlocksFor = Callable[[Message], Sequence[dict[str, Any]] | None]


def _safe_blocks(blocks: BlocksFor | None, message: Message) -> Sequence[dict[str, Any]] | None:
    """Blocks are optional extras: a builder failure must never lose the stored answer."""
    if blocks is None:
        return None
    try:
        return blocks(message)
    except Exception:
        log.warning('{"operation":"blocks","outcome":"failed"}')
        return None


def _wire(
    event: RunEvent,
    run_id: str,
    sequence: int,
    clock: Clock,
    blocks: BlocksFor | None = None,
    *,
    progress: bool = False,
) -> list[StreamEvent]:
    base = {"run_id": run_id, "timestamp": clock.now()}
    match event:
        case RunStarted(user_message=message):
            return [
                RunStartedEvent(
                    **base,
                    sequence=sequence,
                    user_message=MessageOut.of(message) if message else None,
                )
            ]
        case RunProgress(phase=phase):
            # Opt-in: without it the event is dropped and no sequence number is spent.
            return [RunProgressEvent(**base, sequence=sequence, phase=phase)] if progress else []
        case AnswerDelta(text=text):
            return [MessageDeltaEvent(**base, sequence=sequence, text=text)]
        case AnswerCompleted(message=message):
            return [
                MessageCompletedEvent(
                    **base,
                    sequence=sequence,
                    message=MessageOut.of(message, _safe_blocks(blocks, message)),
                ),
                RunCompletedEvent(**base, sequence=sequence + 1),
            ]
        case RunFailed(code=code):
            wire_code = (
                code.value if code.value in STREAM_FAILURES else FailureCode.GENERATION_FAILED.value
            )
            return [
                RunFailedEvent(
                    **base, sequence=sequence, code=wire_code, retryable=code in RETRYABLE
                )
            ]
        case RunCancelled():
            return [RunCancelledEvent(**base, sequence=sequence)]
    raise TypeError(type(event).__name__)


async def sse_body(
    run: Run,
    clock: Clock,
    heartbeat_seconds: float,
    *,
    blocks: BlocksFor | None = None,
    progress: bool = False,
) -> AsyncGenerator[bytes]:
    """Stream sequenced run events and emit keep-alive comments while waiting."""
    sequence = 0
    terminal = False
    events = run.events()
    pending: asyncio.Future[RunEvent] | None = None
    try:
        while True:
            if pending is None:
                pending = asyncio.ensure_future(anext(events))
            done, _ = await asyncio.wait({pending}, timeout=heartbeat_seconds)
            if not done:
                yield b": keep-alive\n\n"
                continue
            try:
                event = pending.result()
            except StopAsyncIteration:
                break
            finally:
                pending = None
            for wire in _wire(event, run.id, sequence, clock, blocks, progress=progress):
                sequence += 1
                terminal = terminal or wire.type in ("run.completed", "run.failed", "run.cancelled")
                yield encode(wire)
        if not terminal:
            failed = RunFailedEvent(
                run_id=run.id,
                sequence=sequence,
                timestamp=clock.now(),
                code="generation_failed",
                retryable=True,
            )
            yield encode(failed)
    finally:
        if pending is not None:
            pending.cancel()
            await asyncio.gather(pending, return_exceptions=True)
        await _aclose(events)


async def _aclose(events: AsyncIterator[RunEvent]) -> None:
    close = getattr(events, "aclose", None)
    if close is not None:
        await close()


class ResponseCleanups:
    """Application-owned finalizers: no cross-app or cross-event-loop global state."""

    def __init__(self) -> None:
        """Initialize the set of pending response cleanup tasks."""
        self._tasks: set[asyncio.Future[None]] = set()

    def track(self, task: asyncio.Future[None]) -> None:
        """Retain a cleanup task until it finishes."""
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)

    async def drain(self) -> None:
        # Give cancelled response tasks a turn to register their finally blocks.
        """Wait for tracked response cleanup tasks to finish."""
        await asyncio.sleep(0)
        while self._tasks:
            pending = tuple(self._tasks)
            try:
                await asyncio.gather(*pending)
            finally:
                # A gather of already-finished tasks need not yield. Done callbacks may still
                # be queued, so relying on them alone can spin and starve the shutdown timeout.
                self._tasks.difference_update(task for task in pending if task.done())


class ClosingStreamingResponse(StreamingResponse):
    """Run the stream's close callback even on disconnect or send failure.

    Shield the cleanup task from cancellation and bound the response's wait for it.
    """

    def __init__(
        self,
        content: AsyncGenerator[bytes],
        on_close: Callable[[], Awaitable[None]],
        cleanups: ResponseCleanups,
        **kwargs: Unpack[_StreamingOptions],
    ) -> None:
        """Set up the stream, its close callback, and the application cleanup tracker."""
        super().__init__(content, **kwargs)
        self._generator = content
        self._on_close = on_close
        self._cleanups = cleanups

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        """Send the streaming response and schedule cleanup when it ends."""
        try:
            await super().__call__(scope, receive, send)
        finally:
            # A strong reference keeps the cleanup alive even if this task is cancelled again.
            task = asyncio.ensure_future(self._cleanup())
            self._cleanups.track(task)
            async with asyncio.timeout(10):
                await asyncio.shield(task)

    async def _cleanup(self) -> None:
        try:
            await self._generator.aclose()
        finally:
            await self._on_close()

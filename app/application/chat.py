"""One visitor question → at most one bounded model call → one validated answer.

`ChatService.start` performs every check that can refuse a request (availability, input,
rate limits, idempotency, one active run per session, concurrency, budget) before a stream
opens, so refusals are ordinary HTTP errors. The returned `Run` streams events and must be
closed (`aclose`) by whoever opened it; closing is idempotent and releases every resource.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import logging
import secrets
import time
from abc import ABC, abstractmethod
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

from app.application.answers import (
    UNSUPPORTED_LANGUAGE_ANSWER,
    UNSUPPORTED_LANGUAGE_ANSWER_ES,
    FinalizedAnswer,
    ValidatedStreamPrefix,
    answer_rules,
    finalize,
    payment_refusal_text,
    price_comparison_reply,
    reference_clarification_reply,
    replacement,
)
from app.application.catalog_scope import catalog_scope_reply
from app.application.ports import (
    AnswerComposer,
    CatalogView,
    Clock,
    DeltaEvent,
    DispatchAwarePreparedTurn,
    DraftEvent,
    GenerationError,
    Ledger,
    MessageStore,
    OfficialHelp,
    PreparedTurn,
    RateLimiter,
    RunMetric,
    RunMetrics,
    RunOutcome,
    RunRecord,
    RunState,
    RunStore,
    Turn,
)
from app.application.provenance import provenance_reply
from app.domain.budget import BudgetPolicy, Pricing, Usage, cost_micro, worst_case_micro
from app.domain.conversation import AnswerDetails, Message, Notice, Role, Session
from app.domain.errors import FailureCode, RejectedError
from app.domain.language import Language, reply_language, spanish_native_language
from app.domain.redaction import Redacted, contains_card_number, redact_contact_data
from app.domain.web_evidence import (
    MAX_WEB_EVIDENCE_CHARS,
    WebEvidence,
    evidence_payload,
    topics_for,
)

if TYPE_CHECKING:
    from collections.abc import AsyncGenerator, AsyncIterator, Awaitable, Callable
    from datetime import datetime, timedelta

    from app.application.knowledge_ports import KnowledgeRetrieval
    from app.application.runs import RunRegistry
    from app.domain.catalog import ActiveCatalog
    from app.domain.visitor_context import VisitorContext

log = logging.getLogger(__name__)

PAYMENT_PLACEHOLDER = "[mensaje eliminado: contenía datos de pago]"
PAGES = frozenset({"home", "product", "support"})
LOCALES = frozenset({"es", "en"})


@dataclass(frozen=True, slots=True)
class ChatLimits:
    enabled: bool
    max_message_chars: int
    history_messages: int
    messages_per_session_per_day: int
    messages_per_client_per_hour: int
    max_concurrent_runs: int
    run_timeout: timedelta
    max_input_tokens: int
    max_output_tokens: int
    extra_forbidden_terms: tuple[str, ...] = ()
    protected_grams: frozenset[tuple[str, ...]] = frozenset()


# --- run events (presentation maps them to the SSE contract) ------------------------------------


@dataclass(frozen=True, slots=True)
class RunStarted:
    run_id: str
    user_message: Message | None


@dataclass(frozen=True, slots=True)
class AnswerDelta:
    text: str


@dataclass(frozen=True, slots=True)
class AnswerCompleted:
    message: Message


Phase = Literal["understanding", "reading", "writing", "verifying"]


@dataclass(frozen=True, slots=True)
class RunProgress:
    """A coarse phase of the run; never derived from visitor text (assistant-experience 2.2)."""

    phase: Phase


@dataclass(frozen=True, slots=True)
class RunFailed:
    code: FailureCode


@dataclass(frozen=True, slots=True)
class RunCancelled:
    pass


RunEvent = RunStarted | RunProgress | AnswerDelta | AnswerCompleted | RunFailed | RunCancelled


class Run(ABC):
    """An accepted run. Iterate `events()` once, then always `aclose()`."""

    def __init__(self, run_id: str) -> None:
        self.id = run_id

    @abstractmethod
    def events(self) -> AsyncIterator[RunEvent]: ...

    async def aclose(self) -> None:
        return None


class ReplayedRun(Run):
    """A retried request whose answer already exists (same Idempotency-Key and payload)."""

    def __init__(self, run_id: str, message: Message) -> None:
        super().__init__(run_id)
        self._message = message

    async def events(self) -> AsyncIterator[RunEvent]:
        yield RunStarted(self.id, None)
        yield AnswerCompleted(self._message)


class _ModelRun(Run):
    def __init__(
        self,
        service: ChatService,
        run_id: str,
        session: Session,
        active: ActiveCatalog,
        prepared: PreparedTurn,
        user_message: Message,
        slot: asyncio.Semaphore,
        cancel: asyncio.Event,
        language: Language,
        web_evidence: tuple[WebEvidence, ...] = (),
        accepted_monotonic: float | None = None,
        accepted_at: datetime | None = None,
    ) -> None:
        super().__init__(run_id)
        self._language = language
        self._web_evidence = web_evidence
        self._service = service
        self._session = session
        self._active = active
        self._prepared = prepared
        self._user_message = user_message
        self._slot = slot
        self._cancel = cancel
        self._state: RunState | None = None
        self._finishing: asyncio.Task[None] | None = None
        self._closed = False
        self._started = time.monotonic() if accepted_monotonic is None else accepted_monotonic
        self._started_at = service.clock.now() if accepted_at is None else accepted_at
        self._dispatched = False
        self._first_delta_ms: int | None = None
        self._settled = False
        self._replaced = False
        self._writing = False
        self._prefix = ValidatedStreamPrefix()

    async def events(self) -> AsyncIterator[RunEvent]:
        yield RunStarted(self.id, self._user_message)
        yield RunProgress("understanding")
        # An explicit deadline, checked at every step: each step may resume in a different task,
        # so a task-bound asyncio.timeout() held across yields would never fire.
        deadline = self._started + self._service.limits.run_timeout.total_seconds()
        stream = self._service.composer.compose(self._prepared)
        try:
            yield RunProgress("reading")
            while True:
                event = await self._next_or_cancel(stream, deadline)
                if event is None:
                    break
                # Async retrieval can repack the final evidence before the first model delta.
                self._web_evidence = self._prepared.web_evidence
                if isinstance(event, DeltaEvent):
                    if delta := self._validated_delta(event):
                        if not self._writing:
                            self._writing = True
                            yield RunProgress("writing")
                        yield AnswerDelta(delta)
                    continue
                # Usage is already known: a disconnect at the validated tail must not lose it.
                await self._settle(event.usage)
                # Announce before the check: a cancel that lands while suspended here still wins.
                yield RunProgress("verifying")
                if await self._cancelled_or_late(deadline):
                    yield RunCancelled()
                    return
                final = self._finalize(event)
                if delta := self._tracked(self._prefix.finish(final)):
                    yield AnswerDelta(delta)
                if await self._cancelled_or_late(deadline):
                    yield RunCancelled()
                    return
                yield AnswerCompleted(await self._complete(event, final))
                return
            yield await self._ended_without_draft()
        except Exception as error:
            yield RunFailed(await self._failed(error))
        finally:
            await stream.aclose()

    def _validated_delta(self, event: DeltaEvent) -> str:
        """Feed a model delta through the validated prefix; return what may be shown now."""
        service = self._service
        rules = answer_rules(
            self._active.catalog,
            self._active.price_status(service.clock.now()),
            service.limits.extra_forbidden_terms,
            service.limits.protected_grams,
        )
        return self._tracked(
            self._prefix.feed(event.text, self._active.catalog, rules, self._web_evidence)
        )

    def _tracked(self, delta: str) -> str:
        if delta and self._first_delta_ms is None:
            self._first_delta_ms = self._elapsed_ms()
        return delta

    async def _cancelled_or_late(self, deadline: float) -> bool:
        """Finish as cancelled and return True on cancel; raise TimeoutError past the deadline."""
        if self._cancel.is_set():
            await self._finish(RunState.CANCELLED)
            return True
        if time.monotonic() >= deadline:
            raise TimeoutError
        return False

    async def _ended_without_draft(self) -> RunEvent:
        if self._cancel.is_set():
            await self._finish(RunState.CANCELLED)
            return RunCancelled()
        await self._finish(RunState.FAILED, FailureCode.GENERATION_FAILED)
        return RunFailed(FailureCode.GENERATION_FAILED)

    async def _failed(self, error: Exception) -> FailureCode:
        """Finish a failed run and return its public code; called inside the `except` block."""
        if isinstance(error, GenerationError):
            await self._settle(error.usage)
            code = error.code
        elif isinstance(error, RejectedError):
            code = error.code
        elif isinstance(error, TimeoutError):
            code = FailureCode.TIMEOUT
        else:
            # Called only from the `except` block in `events`, so the exception is active.
            log.exception('{"operation":"run","outcome":"unexpected_error"}')  # noqa: LOG004
            code = FailureCode.GENERATION_FAILED
        await self._finish(RunState.FAILED, code)
        return code

    async def _next_or_cancel(
        self, stream: AsyncGenerator[DeltaEvent | DraftEvent], deadline: float
    ) -> DeltaEvent | DraftEvent | None:
        """Next composer event; None when the stream ended or the run was cancelled."""
        if self._cancel.is_set():
            return None
        remaining = deadline - time.monotonic()
        if remaining <= 0:
            raise TimeoutError
        self._dispatched = (
            True  # scheduling may already dispatch; retain uncertain spend conservatively
        )
        step = asyncio.ensure_future(anext(stream))
        cancelled = asyncio.ensure_future(self._cancel.wait())
        try:
            done, _ = await asyncio.wait(
                {step, cancelled}, timeout=remaining, return_when=asyncio.FIRST_COMPLETED
            )
        finally:
            cancelled.cancel()
            if not step.done():
                step.cancel()
                await asyncio.gather(step, return_exceptions=True)
        if step not in done:
            if cancelled in done:
                return None
            raise TimeoutError
        try:
            return step.result()
        except StopAsyncIteration:
            return None

    def _finalize(self, event: DraftEvent) -> FinalizedAnswer:
        service = self._service
        price_status = self._active.price_status(service.clock.now())
        rules = answer_rules(
            self._active.catalog,
            price_status,
            service.limits.extra_forbidden_terms,
            service.limits.protected_grams,
        )
        return finalize(
            event.draft,
            self._active,
            price_status,
            rules,
            self._prepared_language,
            self._web_evidence,
            self._prepared.catalog_source_ids,
        )

    async def _complete(self, event: DraftEvent, final: FinalizedAnswer) -> Message:
        service = self._service
        now = service.clock.now()
        self._replaced = Notice.ANSWER_REPLACED in final.details.notices
        message = Message(_message_id(), Role.ASSISTANT, final.content, now, final.details)
        await self._settle(event.usage)
        await service.messages.append(self._session.id, message)
        await self._finish(RunState.COMPLETED, assistant_message_id=message.id)
        log.info(
            json.dumps(
                {
                    "operation": "run",
                    "outcome": "completed",
                    "replaced": self._replaced,
                    "violations": [v.value for v in final.violations],
                    "dropped_references": final.dropped_references,
                    "input_tokens": event.usage.input_tokens if event.usage else None,
                    "output_tokens": event.usage.output_tokens if event.usage else None,
                    "reasoning_tokens": event.usage.reasoning_tokens if event.usage else None,
                    "language": self._prepared_language.value,
                    "prompt_version": service.prompt_version,
                    "first_delta_ms": self._first_delta_ms,
                    "latency_ms": self._elapsed_ms(),
                }
            )
        )
        return message

    @property
    def _prepared_language(self) -> Language:
        return self._language

    def _elapsed_ms(self) -> int:
        return round((time.monotonic() - self._started) * 1000)

    async def _settle(self, usage: Usage | None) -> None:
        if usage is None or self._settled:
            return
        service = self._service
        await service.ledger.settle(
            self.id, cost_micro(usage, service.pricing), usage, service.composer.model
        )
        self._settled = True

    async def _finish(
        self,
        state: RunState,
        code: FailureCode | None = None,
        assistant_message_id: str | None = None,
        outcome: RunOutcome | None = None,
    ) -> None:
        if self._state is None:
            self._state = state
            self._finishing = asyncio.create_task(
                self._finish_steps(state, code, assistant_message_id, outcome)
            )
        # Shielded: a disconnect while finishing must not leave the run active, the reservation
        # pending or the metric unrecorded.
        if self._finishing is not None:
            await asyncio.shield(self._finishing)

    async def _finish_steps(
        self,
        state: RunState,
        code: FailureCode | None,
        assistant_message_id: str | None,
        outcome: RunOutcome | None,
    ) -> None:
        service = self._service
        await service.runs.finish(self.id, state, assistant_message_id)
        if (
            not self._settled
            and isinstance(self._prepared, DispatchAwarePreparedTurn)
            and not self._prepared.generation_started
        ):
            # A known local failure/cancellation before dispatch consumed no generation.
            # Embedding operations retain their independent reservation/settlement.
            await self._settle(Usage(0, 0))
        if not self._settled:
            await service.ledger.mark_unreported(self.id)
        if code is not None:
            log.info(
                json.dumps(
                    {
                        "operation": "run",
                        "outcome": state.value,
                        "code": code.value,
                        "prompt_version": service.prompt_version,
                    }
                )
            )
        await service.record_metric(
            RunMetric(
                run_id=self.id,
                started_at=self._started_at,
                ended_at=service.clock.now(),
                outcome=outcome or RunOutcome(state.value),
                code=code,
                model_call=(
                    self._prepared.generation_started
                    if isinstance(self._prepared, DispatchAwarePreparedTurn)
                    else self._dispatched
                ),
                replaced=self._replaced,
                language=self._language,
                first_delta_ms=self._first_delta_ms,
                total_ms=self._elapsed_ms(),
            )
        )

    async def aclose(self) -> None:
        if self._closed:
            return
        self._closed = True
        try:
            if self._state is None:
                # The stream never finished: the client went away or the response was never sent.
                await self._finish(RunState.CANCELLED, outcome=RunOutcome.INTERRUPTED)
            elif self._finishing is not None:
                await asyncio.shield(self._finishing)
        finally:
            self._slot.release()
            self._service.registry.remove(self.id)


class _StaticRun(Run):
    """A run answered without a model call (e.g. payment data refused)."""

    def __init__(self, run_id: str, user_message: Message, message: Message) -> None:
        super().__init__(run_id)
        self._user_message = user_message
        self._message = message

    async def events(self) -> AsyncIterator[RunEvent]:
        yield RunStarted(self.id, self._user_message)
        yield AnswerCompleted(self._message)


def _message_id() -> str:
    return f"msg_{secrets.token_urlsafe(12)}"


def _request_hash(
    content: str,
    page: str | None,
    context: VisitorContext | None = None,
    response_language: str | None = None,
) -> str:
    # Preserve the exact pre-1.3 hash when optional hints are absent or all null.
    payload: list[object] = [content, page]
    if context is not None and not context.empty:
        payload.append(context.payload())
    if response_language is not None:
        payload.append({"response_language": response_language})
    return hashlib.sha256(json.dumps(payload).encode()).hexdigest()


@dataclass(slots=True)
class _Admission:
    """Per-start state the failure handlers need; `language` is known only part way through."""

    run_id: str
    now: datetime
    language: Language | None = None


@dataclass(frozen=True, slots=True)
class _ReadyTurn:
    """A prepared model turn holding a concurrency slot, not yet reserved against the budget."""

    prepared: PreparedTurn
    redacted: Redacted
    web_evidence: tuple[WebEvidence, ...]
    language: Language


def _user_message(redacted: Redacted, now: datetime) -> Message:
    notices = (Notice.CONTACT_DATA_REDACTED,) if redacted.redactions else ()
    return Message(_message_id(), Role.USER, redacted.text, now, AnswerDetails(notices=notices))


class ChatService:
    def __init__(
        self,
        *,
        composer: AnswerComposer,
        catalog: CatalogView,
        messages: MessageStore,
        runs: RunStore,
        ledger: Ledger,
        rate_limiter: RateLimiter,
        registry: RunRegistry,
        clock: Clock,
        pricing: Pricing,
        budget: BudgetPolicy,
        limits: ChatLimits,
        metrics: RunMetrics,
        official_help: OfficialHelp | None = None,
        knowledge: KnowledgeRetrieval | None = None,
        runtime_ownership: Callable[[], Awaitable[bool]] | None = None,
        prompt_version: str | None = None,
    ) -> None:
        self.prompt_version = prompt_version
        self.metrics = metrics
        self.official_help = official_help
        self.knowledge = knowledge
        self.runtime_ownership = runtime_ownership
        self.composer = composer
        self.catalog = catalog
        self.messages = messages
        self.runs = runs
        self.ledger = ledger
        self.rate_limiter = rate_limiter
        self.registry = registry
        self.clock = clock
        self.pricing = pricing
        self.budget = budget
        self.limits = limits
        self._slot = asyncio.Semaphore(limits.max_concurrent_runs)

    async def record_metric(self, metric: RunMetric) -> None:
        """Operations data is best effort: a metrics failure never affects the visitor's answer."""
        try:
            await self.metrics.record(metric)
        except Exception:
            log.warning('{"operation":"run_metric","outcome":"failed"}')

    async def _record_static(
        self,
        run_id: str,
        started_at: datetime,
        outcome: RunOutcome,
        code: FailureCode | None,
        language: Language | None,
    ) -> None:
        await self.record_metric(
            RunMetric(
                run_id=run_id,
                started_at=started_at,
                ended_at=self.clock.now(),
                outcome=outcome,
                code=code,
                model_call=False,
                replaced=False,
                language=language,
                first_delta_ms=None,
                total_ms=0,
            )
        )

    async def availability(self) -> FailureCode | None:
        """Why a new question would be refused right now, or None when the assistant is available."""
        if not self.limits.enabled:
            return FailureCode.ASSISTANT_DISABLED
        if self.catalog.active is None:
            return FailureCode.CATALOG_UNAVAILABLE
        dependency_failure = await self._dependency_failure(self.catalog.active)
        if dependency_failure is not None:
            return dependency_failure
        now = self.clock.now()
        month, day = _periods(now)
        month_spent, day_spent = await self.ledger.spent(month, day)
        if not self.budget.allows(
            month_spent=month_spent, day_spent=day_spent, reservation=self._worst_case()
        ):
            return FailureCode.BUDGET_EXHAUSTED
        return None

    async def _owns_runtime(self) -> bool:
        try:
            return self.runtime_ownership is None or await self.runtime_ownership()
        except Exception:  # broad catch: never expose connection details
            return False

    async def _dependency_failure(self, active: ActiveCatalog) -> FailureCode | None:
        try:
            if not await self._owns_runtime():
                return FailureCode.DEPENDENCY_UNAVAILABLE
            if self.knowledge is not None and (
                not self.catalog.synchronized or not await self.knowledge.ready(active)
            ):
                return FailureCode.DEPENDENCY_UNAVAILABLE
        except Exception:  # broad catch: safe refusal without dependency error details
            return FailureCode.DEPENDENCY_UNAVAILABLE
        return None

    def _worst_case(self) -> int:
        return worst_case_micro(
            self.limits.max_input_tokens, self.limits.max_output_tokens, self.pricing
        )

    async def start(
        self,
        session: Session,
        content: str,
        page: str | None,
        idempotency_key: str,
        client_key: str,
        locale: str | None = None,
        context: VisitorContext | None = None,
        response_language: str | None = None,
    ) -> Run:
        accepted_monotonic = time.monotonic()
        active = self._admit()
        question = self._valid_question(content, page, locale, response_language)
        if not await self._owns_runtime():
            raise RejectedError(FailureCode.DEPENDENCY_UNAVAILABLE)
        now = self.clock.now()
        run_id = f"run_{secrets.token_urlsafe(12)}"
        record = await self.runs.claim(
            run_id,
            session.id,
            idempotency_key,
            _request_hash(question, page, context, response_language),
            now,
        )
        if record.id != run_id:
            return await self._existing(record, session, question, page, context, response_language)
        state = _Admission(run_id, now)
        try:
            turn = await self._turn(
                state,
                session,
                active,
                question,
                page,
                (client_key, locale, context, response_language),
                accepted_monotonic,
            )
        except RejectedError as error:
            await self.runs.finish(run_id, RunState.FAILED, None)
            await self._record_static(run_id, now, RunOutcome.REFUSED, error.code, state.language)
            raise
        except BaseException:
            await self.runs.finish(run_id, RunState.FAILED, None)
            raise
        if isinstance(turn, Run):
            return turn
        return await self._dispatch(state, session, active, turn, accepted_monotonic)

    def _admit(self) -> ActiveCatalog:
        if self.registry.closing:
            raise RejectedError(FailureCode.DEPENDENCY_UNAVAILABLE)
        if not self.limits.enabled:
            raise RejectedError(FailureCode.ASSISTANT_DISABLED)
        active = self.catalog.active
        if active is None:
            raise RejectedError(FailureCode.CATALOG_UNAVAILABLE)
        return active

    def _valid_question(
        self, content: str, page: str | None, locale: str | None, response_language: str | None
    ) -> str:
        question = content.strip()
        if not question or len(question) > self.limits.max_message_chars:
            raise RejectedError(FailureCode.INVALID_REQUEST)
        if page is not None and page not in PAGES:
            raise RejectedError(FailureCode.INVALID_REQUEST)
        if locale is not None and locale not in LOCALES:
            raise RejectedError(FailureCode.INVALID_REQUEST)
        if response_language is not None and response_language != Language.ES.value:
            raise RejectedError(FailureCode.INVALID_REQUEST)
        return question

    async def _turn(
        self,
        state: _Admission,
        session: Session,
        active: ActiveCatalog,
        question: str,
        page: str | None,
        request: tuple[str, str | None, VisitorContext | None, str | None],
        accepted_monotonic: float,
    ) -> Run | _ReadyTurn:
        """Answer locally when policy allows; otherwise prepare the model turn and take a slot."""
        client_key, locale, context, response_language = request
        run_id, now = state.run_id, state.now
        dependency_failure = await self._dependency_failure(active)
        if dependency_failure is not None:
            raise RejectedError(dependency_failure)
        await self._rate_limit(session, client_key, now)
        history = await self.messages.history(session.id, self.limits.history_messages)
        language = self._language(question, history, active, locale, response_language)
        state.language = language
        if contains_card_number(question):
            return await self._refuse_payment_data(
                run_id, session, now, active, language or Language.ES
            )
        if language is None:
            return await self._unsupported_language(
                run_id,
                session,
                now,
                question,
                spanish_native=response_language == Language.ES.value,
            )
        redacted = redact_contact_data(question)
        local = self._local_answer(redacted.text, active, history, language, now)
        if local is not None:
            return await self._static_answer(state, session, redacted, local, language)
        turn = Turn(
            active=active,
            price_status=active.price_status(now),
            history=history,
            question=redacted.text,
            page=page,
            safety_identifier=hashlib.sha256(session.id.encode()).hexdigest()[:32],
            language=language,
            context=context,
            web_evidence=await self._official_evidence(redacted.text, history),
            input_size_limit=self.limits.max_input_tokens,
        )
        prepared = self.composer.prepare(turn)
        ready = _ReadyTurn(prepared, redacted, prepared.web_evidence, language)
        if prepared.input_size_bytes > self.limits.max_input_tokens:
            raise RejectedError(FailureCode.INVALID_REQUEST)
        if time.monotonic() - accepted_monotonic >= self.limits.run_timeout.total_seconds():
            raise RejectedError(FailureCode.TIMEOUT)
        if self._slot.locked():
            raise RejectedError(FailureCode.BUSY)
        await self._slot.acquire()
        return ready

    @staticmethod
    def _language(
        question: str,
        history: list[Message],
        active: ActiveCatalog,
        locale: str | None,
        response_language: str | None,
    ) -> Language | None:
        previous = [
            Language(m.details.language)
            for m in history
            if m.role is Role.ASSISTANT
            and m.details.language in LOCALES
            and Notice.LANGUAGE_UNSUPPORTED not in m.details.notices
        ]
        names = [p.name for p in active.catalog.products]
        if response_language == Language.ES.value:
            return spanish_native_language(question)
        return reply_language(question, previous, Language(locale) if locale else None, names)

    @staticmethod
    def _local_answer(
        text: str,
        active: ActiveCatalog,
        history: list[Message],
        language: Language,
        now: datetime,
    ) -> tuple[str, AnswerDetails] | None:
        """Return a deterministic catalog answer that needs no model call, if one applies."""
        local_answer = catalog_scope_reply(text, active.catalog, history, language)
        if local_answer is None:
            local_answer = provenance_reply(text, active.catalog, history, language)
        if local_answer is not None:
            return local_answer, AnswerDetails(language=language.value)
        reference_answer = reference_clarification_reply(
            text, active, history, language, active.price_status(now)
        )
        if reference_answer is not None:
            return reference_answer.content, reference_answer.details
        comparison = price_comparison_reply(
            text, active, history, language, active.price_status(now)
        )
        if comparison is not None:
            return comparison.content, comparison.details
        return None

    async def _static_answer(
        self,
        state: _Admission,
        session: Session,
        redacted: Redacted,
        local: tuple[str, AnswerDetails],
        language: Language,
    ) -> Run:
        content, details = local
        user_message = _user_message(redacted, state.now)
        await self.messages.append(session.id, user_message)
        answer = Message(_message_id(), Role.ASSISTANT, content, state.now, details)
        await self.messages.append(session.id, answer)
        await self.runs.finish(state.run_id, RunState.COMPLETED, answer.id)
        await self._record_static(state.run_id, state.now, RunOutcome.COMPLETED, None, language)
        return _StaticRun(state.run_id, user_message, answer)

    async def _official_evidence(
        self, text: str, history: list[Message]
    ) -> tuple[WebEvidence, ...]:
        if not self.official_help:
            return ()
        previous_question = next((m.content for m in reversed(history) if m.role is Role.USER), "")
        web_evidence = await self.official_help.read(topics_for(text, previous_question))
        while len(evidence_payload(web_evidence)) > MAX_WEB_EVIDENCE_CHARS:
            web_evidence = web_evidence[:-1]
        return web_evidence

    async def _dispatch(
        self,
        state: _Admission,
        session: Session,
        active: ActiveCatalog,
        turn: _ReadyTurn,
        accepted_monotonic: float,
    ) -> Run:
        """Reserve the worst-case spend, record the visitor message and register the run."""
        run_id, now, language = state.run_id, state.now, turn.language
        try:
            await self._reserve(run_id, turn.prepared)
            user_message = _user_message(turn.redacted, now)
            await self.messages.append(session.id, user_message)
            cancel = self.registry.add(run_id, session.id)
        except RejectedError as error:
            self._slot.release()
            await self.runs.finish(run_id, RunState.FAILED, None)
            await self.ledger.mark_unreported(run_id)
            await self._record_static(run_id, now, RunOutcome.REFUSED, error.code, language)
            raise
        except BaseException:
            self._slot.release()
            await asyncio.shield(self._close_failed_start(run_id))
            raise
        return _ModelRun(
            self,
            run_id,
            session,
            active,
            turn.prepared,
            user_message,
            self._slot,
            cancel,
            language,
            turn.web_evidence,
            accepted_monotonic,
            now,
        )

    async def _reserve(self, run_id: str, prepared: PreparedTurn) -> None:
        reservation = worst_case_micro(
            prepared.input_size_bytes, self.limits.max_output_tokens, self.pricing
        )
        month, day = _periods(self.clock.now())
        if not await self.ledger.reserve(run_id, reservation, month, day, self.budget.allows):
            raise RejectedError(FailureCode.BUDGET_EXHAUSTED)

    async def _close_failed_start(self, run_id: str) -> None:
        await self.runs.finish(run_id, RunState.FAILED, None)
        await self.ledger.mark_unreported(run_id)

    async def _existing(
        self,
        record: RunRecord,
        session: Session,
        question: str,
        page: str | None,
        context: VisitorContext | None = None,
        response_language: str | None = None,
    ) -> Run:
        if record.request_hash != _request_hash(question, page, context, response_language):
            raise RejectedError(FailureCode.IDEMPOTENCY_CONFLICT)
        if record.state is RunState.ACTIVE:
            raise RejectedError(FailureCode.RUN_IN_PROGRESS)
        if record.state is RunState.COMPLETED and record.assistant_message_id:
            message = await self.runs.message(session.id, record.assistant_message_id)
            if message is not None:
                return ReplayedRun(record.id, message)
        raise RejectedError(FailureCode.IDEMPOTENCY_CONFLICT)

    async def _rate_limit(self, session: Session, client_key: str, now: datetime) -> None:
        per_session = await self.rate_limiter.hit(
            f"messages:session:{session.id}", 86400, self.limits.messages_per_session_per_day, now
        )
        per_client = await self.rate_limiter.hit(
            f"messages:client:{client_key}", 3600, self.limits.messages_per_client_per_hour, now
        )
        if not (per_session and per_client):
            raise RejectedError(FailureCode.RATE_LIMITED)

    async def _refuse_payment_data(
        self,
        run_id: str,
        session: Session,
        now: datetime,
        active: ActiveCatalog,
        language: Language,
    ) -> Run:
        user_message = Message(
            _message_id(),
            Role.USER,
            PAYMENT_PLACEHOLDER,
            now,
            AnswerDetails(notices=(Notice.PAYMENT_DATA_REFUSED,)),
        )
        await self.messages.append(session.id, user_message)
        answer = Message(
            _message_id(),
            Role.ASSISTANT,
            payment_refusal_text(language),
            now,
            replacement(active.catalog, Notice.PAYMENT_DATA_REFUSED, language),
        )
        await self.messages.append(session.id, answer)
        await self.runs.finish(run_id, RunState.COMPLETED, answer.id)
        await self._record_static(run_id, now, RunOutcome.COMPLETED, None, language)
        return _StaticRun(run_id, user_message, answer)

    async def _unsupported_language(
        self,
        run_id: str,
        session: Session,
        now: datetime,
        question: str,
        *,
        spanish_native: bool = False,
    ) -> Run:
        """Send a local policy notice without calling the model or using budget."""
        redacted = redact_contact_data(question)
        notices = (Notice.CONTACT_DATA_REDACTED,) if redacted.redactions else ()
        user_message = Message(
            _message_id(), Role.USER, redacted.text, now, AnswerDetails(notices=notices)
        )
        await self.messages.append(session.id, user_message)
        answer = Message(
            _message_id(),
            Role.ASSISTANT,
            UNSUPPORTED_LANGUAGE_ANSWER_ES if spanish_native else UNSUPPORTED_LANGUAGE_ANSWER,
            now,
            AnswerDetails(notices=(Notice.LANGUAGE_UNSUPPORTED,), language=Language.ES.value),
        )
        await self.messages.append(session.id, answer)
        await self.runs.finish(run_id, RunState.COMPLETED, answer.id)
        await self._record_static(
            run_id, now, RunOutcome.COMPLETED, None, Language.ES if spanish_native else None
        )
        return _StaticRun(run_id, user_message, answer)

    def cancel(self, session: Session, run_id: str) -> None:
        if not self.registry.cancel(run_id, session.id):
            raise RejectedError(FailureCode.RUN_NOT_FOUND)


def _periods(now: datetime) -> tuple[str, str]:
    return now.strftime("%Y-%m"), now.strftime("%Y-%m-%d")

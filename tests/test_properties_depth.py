"""D3 depth: answer policy, session secrets, SSE round trip, Accept negotiation, request hash.

Fast and deterministic: the repository profile (`tests/conftest.py`) derandomizes, and each
property caps `max_examples` well under the profile default to keep the file near a second.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from typing import get_args

from hypothesis import example, given, settings
from hypothesis import strategies as st
from pydantic import TypeAdapter

from app.adapters.sqlite.database import Database
from app.adapters.sqlite.ledger import SqliteRateLimiter
from app.adapters.sqlite.stores import SqliteMessageStore, SqliteSessionStore
from app.application.chat import _request_hash
from app.application.sessions import SessionLimits, SessionService, digest
from app.domain.answer_policy import AnswerRules, Violation, check_answer
from app.presentation.events import WIRE_EVENT_TYPES, ProgressPhase, StreamEvent
from app.presentation.middleware import PROBLEM_MEDIA_TYPE, wants_problem
from app.presentation.streaming import encode
from tests.support import FixedClock, parse_sse

FAST = settings(max_examples=40)
RULES = AnswerRules(
    allowed_hosts=frozenset({"pequeverso.com"}),
    allowed_emails=frozenset({"ayuda@pequeverso.com"}),
    known_prices=frozenset({Decimal("10.00")}),
    prices_verified=True,
    forbidden_terms=("curalotodo",),
    known_price_pairs=frozenset({(Decimal("10.00"), "USD")}),
)

# (a) answer policy ---------------------------------------------------------------------------


@FAST
@given(text=st.text(max_size=300))
@example(
    text="\x00\ud7ff\U0010ffff \u0130 \u01c5 \u00df \ufb03 \u2081 \U0001d7d8 \u202e USD 10,00 ,,, ..."
)
def test_check_answer_never_raises_on_arbitrary_unicode(text: str) -> None:
    assert isinstance(check_answer(text, RULES), list)


@FAST
@given(
    cents=st.integers(1, 99_999_999).filter(lambda value: value != 1000),
    currency=st.sampled_from(["USD", "EUR", "BRL"]),
    prefix=st.text(alphabet="abc áñ", max_size=20),
)
def test_a_price_missing_from_the_evidence_is_always_a_violation(
    cents: int, currency: str, prefix: str
) -> None:
    amount = Decimal(cents) / 100
    assert Violation.UNKNOWN_PRICE in check_answer(f"{prefix} {amount:.2f} {currency}.", RULES)
    unverified = AnswerRules(frozenset(), frozenset(), frozenset(), False, ())
    assert Violation.UNVERIFIED_PRICE in check_answer(
        f"{prefix} {amount:.2f} {currency}.", unverified
    )


@FAST
@given(words=st.lists(st.sampled_from(["hola", "kit", "libro"]), max_size=4))
@example(words=[])
def test_the_known_price_pair_is_not_a_violation(words: list[str]) -> None:
    # Whole words only: a stray "brl" before the amount would read as a conflicting currency.
    violations = check_answer(f"{' '.join(words)} 10.00 USD.", RULES)
    assert Violation.UNKNOWN_PRICE not in violations
    assert Violation.UNVERIFIED_PRICE not in violations


CLAIMS = (
    "he procesado un reembolso",
    "ya procese tu pedido",
    "i have processed a refund",
    "we refunded the payment",
)
NEGATORS = ("no", "nunca", "not", "never", "cannot", "si", "if", "cuando", "when")


@FAST
@given(
    claim=st.sampled_from(CLAIMS),
    negator=st.sampled_from(NEGATORS),
    filler=st.lists(st.sampled_from(["hola", "kit", "libro"]), max_size=3),
)
def test_refusals_and_conditionals_are_not_action_claims_but_the_bare_claim_is(
    claim: str, negator: str, filler: list[str]
) -> None:
    hedged = " ".join([negator, *filler, claim]) + "."
    assert Violation.UNAUTHORIZED_ACTION_CLAIM not in check_answer(hedged, RULES)
    assert Violation.UNAUTHORIZED_ACTION_CLAIM in check_answer(f"{claim}.", RULES)


# (b) session secrets -------------------------------------------------------------------------


def _service() -> tuple[asyncio.Runner, SessionService, Database]:
    runner = asyncio.Runner()
    database = Database(":memory:")
    runner.run(database.open())
    service = SessionService(
        SqliteSessionStore(database),
        SqliteMessageStore(database),
        SqliteRateLimiter(database),
        FixedClock(),
        SessionLimits(timedelta(hours=1), 1000, 1000),
    )
    return runner, service, database


@settings(max_examples=15)
@given(
    cut=st.integers(1, 63),
    extra=st.text(alphabet="abcXYZ09-_", min_size=1, max_size=8),
    position=st.integers(0, 63),
)
def test_only_the_exact_secret_resolves(cut: int, extra: str, position: int) -> None:
    runner, service, database = _service()
    with runner:
        try:
            _exercise_secret(runner, service, cut, extra, position)
        finally:
            runner.run(database.close())


def _exercise_secret(
    runner: asyncio.Runner, service: SessionService, cut: int, extra: str, position: int
) -> None:
    opened = runner.run(service.open(None, "client-key"))
    secret = opened.secret
    assert secret is not None and len(secret) == 64
    mutated = {
        "truncated": secret[:-cut],
        "extended": secret + extra,
        "prefixed": extra + secret,
        "swapped": secret[:position]
        + ("A" if secret[position] != "A" else "B")
        + secret[position + 1 :],
    }
    if secret.swapcase() != secret:
        mutated["case_changed"] = secret.swapcase()
    assert runner.run(service.resolve(secret)) is not None
    for name, candidate in mutated.items():
        assert runner.run(service.resolve(candidate)) is None, name


@FAST
@given(secrets_=st.lists(st.text(min_size=1, max_size=130), min_size=2, max_size=20, unique=True))
def test_digest_is_deterministic_and_collision_free(secrets_: list[str]) -> None:
    digests = [digest(secret) for secret in secrets_]
    assert digests == [digest(secret) for secret in secrets_]
    assert len(set(digests)) == len(secrets_)
    assert all(len(value) == 32 for value in digests)


# (c) SSE round trip for every wire event type ------------------------------------------------

NOW = datetime(2026, 9, 28, tzinfo=UTC)
ADAPTER = TypeAdapter(StreamEvent)
WIRE_TYPES = {member.model_fields["type"].default for member in WIRE_EVENT_TYPES}


def _wire_payload(kind: str, text: str, sequence: int, phase: str) -> dict[str, object]:
    data: dict[str, object] = {
        "type": kind,
        "run_id": "run_property",
        "sequence": sequence,
        "timestamp": NOW,
    }
    message = {"id": "msg_property", "role": "assistant", "content": text, "created_at": NOW}
    if kind == "run.started":
        data["user_message"] = None
    elif kind == "run.progress":
        data["phase"] = phase
    elif kind == "message.delta":
        data["text"] = text
    elif kind == "message.completed":
        data["message"] = message
    elif kind == "run.failed":
        data.update(code="timeout", retryable=True)
    return data


@settings(max_examples=25)
@given(
    kind=st.sampled_from(sorted(WIRE_TYPES)),
    text=st.text(max_size=80),
    sequence=st.integers(0, 10_000),
    phase=st.sampled_from(get_args(ProgressPhase)),
)
@example(
    kind="message.delta", text="a\n\nevent: run.failed\r\nid: 9\n", sequence=1, phase="reading"
)
def test_every_wire_event_type_round_trips(kind: str, text: str, sequence: int, phase: str) -> None:
    event = ADAPTER.validate_python(_wire_payload(kind, text, sequence, phase))
    rendered = encode(event).decode()
    assert rendered.endswith("\n\n") and rendered.count("\n\n") == 1
    assert parse_sse(rendered) == [
        event.model_dump(mode="json", exclude_none=kind == "run.progress")
    ]
    assert ADAPTER.validate_python(parse_sse(rendered)[0]) == event


def test_the_round_trip_strategy_covers_every_wire_event_type() -> None:
    assert len(WIRE_TYPES) == len(WIRE_EVENT_TYPES) == 7
    for kind in WIRE_TYPES:
        ADAPTER.validate_python(_wire_payload(kind, "x", 0, "reading"))


# (d) Accept negotiation ----------------------------------------------------------------------

QVALUES = ["0", "0.1", "0.5", "0.999", "1", "1.0", "1.000", "0.000"]
OTHER_TYPES = ["text/html", "*/*", "application/*", "application/xml", "image/png"]


def _scope(*values: bytes) -> dict[str, object]:
    return {"headers": [(b"accept", value) for value in values], "state": {}}


@FAST
@given(header=st.text(max_size=200))
@example(header=";;;,,,q=;=,;q=;")
@example(header="application/problem+json;q=" + "9" * 5000)
def test_arbitrary_accept_never_raises_and_never_opts_in_without_the_media_type(
    header: str,
) -> None:
    opted = wants_problem(_scope(header.encode("latin-1", "replace")))  # type: ignore[arg-type]
    assert isinstance(opted, bool)
    if opted:
        assert PROBLEM_MEDIA_TYPE in header.lower()


@FAST
@given(
    entries=st.lists(
        st.tuples(
            st.sampled_from([PROBLEM_MEDIA_TYPE, "application/json", *OTHER_TYPES]),
            st.one_of(st.none(), st.sampled_from(QVALUES)),
            st.booleans(),
        ),
        max_size=6,
    ),
    split=st.booleans(),
)
def test_opt_in_iff_problem_weight_is_strictly_above_json(
    entries: list[tuple[str, str | None, bool]], split: bool
) -> None:
    parts = []
    best = {PROBLEM_MEDIA_TYPE: 0.0, "application/json": 0.0}
    for media, q, upper in entries:
        shown = media.upper() if upper else media
        parts.append(shown if q is None else f"{shown};q={q}")
        if media in best:
            best[media] = max(best[media], 1.0 if q is None else float(q))
    values = [part.encode() for part in parts] if split else [", ".join(parts).encode()]
    assert wants_problem(_scope(*values)) is (  # type: ignore[arg-type]
        best[PROBLEM_MEDIA_TYPE] > best["application/json"]
    )


# (e) request fingerprint stability -----------------------------------------------------------


@FAST
@given(content=st.text(max_size=120), page=st.one_of(st.none(), st.sampled_from(["/", "/soporte"])))
def test_request_hash_without_hints_is_the_legacy_digest(content: str, page: str | None) -> None:
    legacy = hashlib.sha256(json.dumps([content, page]).encode()).hexdigest()
    assert _request_hash(content, page) == legacy
    assert _request_hash(content, page, None, None) == legacy


def test_request_hash_golden_values_never_drift() -> None:
    # A change here silently invalidates every stored idempotency fingerprint.
    assert _request_hash("Hola", None) == (
        "c4e5446e874bde7020bb0ca7b6afb2f7854bd16543506bddc73ac91ca14b7a2a"
    )
    assert _request_hash("¿Precio?", "/soporte") == (
        "69cc55f8c9dd83d8ef693539f79393376e90200f2b084e80bff01be02ab1bc89"
    )

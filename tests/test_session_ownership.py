"""Ownership guarantees of anonymous sessions: restore, bootstrap limit, resolve, csrf, isolation."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

import pytest

from app.application.sessions import OpenedSession, SessionLimits, SessionService, digest
from app.domain.errors import FailureCode, RejectedError

if TYPE_CHECKING:
    from app.domain.conversation import Session

NOW = datetime(2026, 12, 5, 10, 0, tzinfo=UTC)
LIMITS = SessionLimits(retention=timedelta(days=7), bootstraps_per_hour=3, history_restore=20)


class Clock:
    def __init__(self) -> None:
        self.value = NOW

    def now(self) -> datetime:
        return self.value


class Store:
    """In-memory sessions keyed by secret digest, with ownership by digest only."""

    def __init__(self) -> None:
        self.by_digest: dict[bytes, Session] = {}
        self.touches: list[tuple[str, datetime, datetime]] = []
        self.deleted: list[str] = []

    async def create(self, session: Session, secret_digest: bytes) -> None:
        self.by_digest[secret_digest] = session

    async def find(self, secret_digest: bytes, now: datetime) -> Session | None:
        session = self.by_digest.get(secret_digest)
        return session if session is not None and session.expires_at > now else None

    async def touch(self, session_id: str, now: datetime, expires_at: datetime) -> None:
        self.touches.append((session_id, now, expires_at))

    async def delete(self, session_id: str) -> None:
        self.deleted.append(session_id)


class Messages:
    def __init__(self) -> None:
        self.requested: list[tuple[str, int]] = []

    async def history(self, session_id: str, limit: int) -> list[Any]:
        self.requested.append((session_id, limit))
        return [f"history of {session_id}"]


class Rate:
    def __init__(self, allow: bool = True) -> None:
        self.allow = allow
        self.hits: list[tuple[str, int, int, datetime]] = []

    async def hit(self, key: str, window: int, limit: int, now: datetime) -> bool:
        self.hits.append((key, window, limit, now))
        return self.allow


def _service(allow: bool = True) -> tuple[SessionService, Store, Messages, Rate, Clock]:
    store, messages, rate, clock = Store(), Messages(), Rate(allow), Clock()
    service = SessionService(store, messages, rate, clock, LIMITS)  # type: ignore[arg-type]
    return service, store, messages, rate, clock


def _run(coro: Any) -> Any:
    return asyncio.run(coro)


def test_a_new_session_has_long_unguessable_tokens_and_the_configured_retention() -> None:
    service, store, _, rate, _ = _service()
    opened: OpenedSession = _run(service.open(None, "client-1"))
    session = opened.session
    assert opened.secret is not None and len(opened.secret) == 64  # 48 random bytes
    assert len(session.id) == 22 and len(session.csrf_token) == 43  # 16 and 32 random bytes
    assert session.created_at == session.last_active_at == NOW
    assert session.expires_at == NOW + timedelta(days=7)
    assert opened.history == []
    assert store.by_digest[digest(opened.secret)] == session
    # The bootstrap budget is one hour for this client and the configured limit.
    assert rate.hits == [("bootstrap:client-1", 3600, 3, NOW)]


def test_two_new_sessions_never_share_secrets_or_ids() -> None:
    service = _service()[0]
    first, second = _run(service.open(None, "a")), _run(service.open(None, "a"))
    assert first.secret != second.secret
    assert first.session.id != second.session.id
    assert first.session.csrf_token != second.session.csrf_token


def test_an_exhausted_bootstrap_budget_refuses_and_stores_nothing() -> None:
    service, store, _, _, _ = _service(allow=False)
    with pytest.raises(RejectedError) as raised:
        _run(service.open(None, "client-1"))
    assert raised.value.code is FailureCode.RATE_LIMITED
    assert store.by_digest == {}


def test_a_live_session_is_restored_without_a_bootstrap_hit_and_slides_its_expiry() -> None:
    service, store, messages, rate, clock = _service()
    first: OpenedSession = _run(service.open(None, "client-1"))
    clock.value = NOW + timedelta(days=3)
    restored: OpenedSession = _run(service.open(first.secret, "client-1"))
    session = restored.session
    assert session.id == first.session.id and session.csrf_token == first.session.csrf_token
    assert session.created_at == NOW  # creation time never moves
    assert session.last_active_at == clock.value
    assert session.expires_at == clock.value + timedelta(days=7)
    assert restored.secret == first.secret  # the cookie is reissued with the same secret
    assert restored.history == [f"history of {session.id}"]
    assert messages.requested == [(session.id, 20)]
    assert store.touches == [(session.id, clock.value, session.expires_at)]
    assert len(rate.hits) == 1  # only the creation consumed the bootstrap budget


def test_an_expired_session_is_replaced_by_a_new_one() -> None:
    service, _, _, rate, clock = _service()
    first: OpenedSession = _run(service.open(None, "client-1"))
    clock.value = NOW + timedelta(days=7)  # expires_at == now: no longer live
    second: OpenedSession = _run(service.open(first.secret, "client-1"))
    assert second.session.id != first.session.id
    assert second.secret != first.secret
    assert len(rate.hits) == 2


@pytest.mark.parametrize(
    ("secret", "lookup"),
    [(None, False), ("", False), ("x" * 127, True), ("x" * 128, True), ("x" * 129, False)],
)
def test_resolve_only_looks_up_plausible_secrets(secret: str | None, lookup: bool) -> None:
    service, store, _, _, _ = _service()
    calls: list[bytes] = []
    original = store.find

    async def spy(secret_digest: bytes, now: datetime) -> Session | None:
        calls.append(secret_digest)
        return await original(secret_digest, now)

    store.find = spy  # type: ignore[method-assign]
    assert _run(service.resolve(secret)) is None
    assert bool(calls) is lookup


def test_a_session_cannot_be_resolved_or_touched_through_another_sessions_secret() -> None:
    service, store, _, _, _ = _service()
    alice: OpenedSession = _run(service.open(None, "alice"))
    bob: OpenedSession = _run(service.open(None, "bob"))
    assert _run(service.resolve(alice.secret)) == alice.session
    assert _run(service.resolve(bob.secret)) == bob.session
    assert _run(service.resolve("not-a-real-secret")) is None
    _run(service.touch(bob.session))
    assert [t[0] for t in store.touches] == [bob.session.id]  # alice's session is untouched


def test_require_distinguishes_missing_session_from_bad_csrf() -> None:
    service = _service()[0]
    opened: OpenedSession = _run(service.open(None, "client"))
    assert _run(service.require(opened.secret, opened.session.csrf_token)) == opened.session
    with pytest.raises(RejectedError) as no_session:
        _run(service.require("nope", opened.session.csrf_token))
    assert no_session.value.code is FailureCode.SESSION_EXPIRED
    for token in (None, "", "wrong", opened.session.csrf_token + "x"):
        with pytest.raises(RejectedError) as bad:
            _run(service.require(opened.secret, token))
        assert bad.value.code is FailureCode.CSRF_FAILED


def test_one_sessions_csrf_token_does_not_authorize_another_session() -> None:
    service = _service()[0]
    alice: OpenedSession = _run(service.open(None, "alice"))
    bob: OpenedSession = _run(service.open(None, "bob"))
    with pytest.raises(RejectedError) as raised:
        _run(service.require(alice.secret, bob.session.csrf_token))
    assert raised.value.code is FailureCode.CSRF_FAILED


def test_touch_extends_expiry_by_the_retention_and_delete_removes_only_that_session() -> None:
    service, store, _, _, clock = _service()
    opened: OpenedSession = _run(service.open(None, "client"))
    clock.value = NOW + timedelta(hours=5)
    _run(service.touch(opened.session))
    assert store.touches == [(opened.session.id, clock.value, clock.value + timedelta(days=7))]
    _run(service.delete(opened.session))
    assert store.deleted == [opened.session.id]

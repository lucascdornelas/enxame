"""Tests for the public webhook ingress, against a session double.

This is the only endpoint reachable without a user session, so most of what is asserted here
is a refusal: that an unknown token and a disabled trigger are indistinguishable, that an
oversized body never reaches memory, and that the token does not survive into a log record.

Celery is never imported. The route reaches its queue through ``hooks.publish``, which is one
module-level function so a test can replace it — and replacing it is not a convenience:
importing the task binds it to the Celery application, which resolves ``Settings``.
"""

from __future__ import annotations

import hashlib
import json
import logging
import uuid
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select, Update

from enxame.api import main
from enxame.api.deps import get_session
from enxame.api.main import RedactHookTokens
from enxame.api.routes import hooks as routes
from enxame.config import get_settings
from enxame.db.models import AgentRow, RunRow, TriggerRow

AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
TRIGGER_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c1")
RUN_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000d1")
TOKEN = "3Yb7Qk9Wl2Zx8Nn4Rr6Tt1Vv5Ss0Uu3Ww7Yy9Aa2Bb"


def make_agent_row(status: str = "active") -> AgentRow:
    row = AgentRow(
        id=AGENT_ID,
        name="support",
        objective="Answer questions about orders.",
        guidance=None,
        provider="google",
        model="gemini-3.5-flash",
        provider_params={},
        max_iterations=15,
        status=status,
        paused_reason=None,
        tools=[],
    )
    row.created_at = datetime(2026, 8, 13, tzinfo=UTC)
    return row


def make_trigger_row(**overrides: Any) -> TriggerRow:
    fields: dict[str, Any] = {
        "id": TRIGGER_ID,
        "name": "order created",
        "type": "webhook",
        "agent_id": AGENT_ID,
        "input_template": "New order {{ payload.id }}",
        "webhook_token": TOKEN,
        "enabled": True,
    }
    return TriggerRow(**(fields | overrides))


class FakeResult:
    def __init__(self, rows: list[Any] | None = None, rowcount: int = 0) -> None:
        self._rows = rows or []
        self.rowcount = rowcount

    def scalars(self) -> FakeResult:
        return self

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        return self._rows[0]


class FakeSession:
    def __init__(
        self,
        *,
        trigger: TriggerRow | None = None,
        agent: AgentRow | None = None,
        existing: RunRow | None = None,
        flush_raises: Exception | None = None,
    ) -> None:
        self._trigger = trigger
        self._agent = agent or make_agent_row()
        self._existing = existing
        self._flush_raises = flush_raises
        self.added: list[Any] = []
        self.calls: list[str] = []

    async def execute(self, statement: Any) -> FakeResult:
        if isinstance(statement, Update):
            self.calls.append("abandon")
            return FakeResult(rowcount=1)
        assert isinstance(statement, Select)
        entity = statement.column_descriptions[0]["entity"]
        if entity is TriggerRow:
            # Told apart by what is being read: the token lookup, or the idempotency read
            # after a conflict. Both select ``TriggerRow`` and ``RunRow`` respectively.
            self.calls.append("select_trigger")
            return FakeResult([self._trigger] if self._trigger else [])
        self.calls.append("select_existing")
        return FakeResult([self._existing] if self._existing else [])

    async def scalars(self, statement: Any) -> FakeResult:
        self.calls.append("add_step")
        return FakeResult([statement.compile().params])

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any:
        return self._agent

    def add(self, row: Any) -> None:
        row.id = RUN_ID
        self.added.append(row)

    async def flush(self) -> None:
        self.calls.append("flush")
        if self._flush_raises is not None:
            raise self._flush_raises

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    monkeypatch.delenv("WEBHOOK_MAX_BODY_BYTES", raising=False)
    get_settings.cache_clear()
    return main


def client(api: ModuleType, session: FakeSession, published: list[str]) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session

    async def publish(run_id: str) -> None:
        published.append(run_id)

    app.state.published = published
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture(autouse=True)
def no_broker(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the one seam that would import Celery, and record what was published."""
    published: list[str] = []

    async def publish(run_id: str) -> None:
        published.append(run_id)

    monkeypatch.setattr(routes, "publish", publish)
    return published


async def test_a_valid_token_starts_a_run(api: ModuleType, no_broker: list[str]) -> None:
    session = FakeSession(trigger=make_trigger_row())

    async with client(api, session, no_broker) as http:
        response = await http.post(f"/hooks/{TOKEN}", json={"id": "A-1"})

    assert response.status_code == 202
    assert response.json() == {"run_id": str(RUN_ID), "status": "pending"}
    assert no_broker == [str(RUN_ID)]
    (run,) = session.added
    assert run.input == "New order A-1"


async def test_an_unknown_token_is_refused(api: ModuleType, no_broker: list[str]) -> None:
    session = FakeSession(trigger=None)

    async with client(api, session, no_broker) as http:
        response = await http.post(f"/hooks/{TOKEN}", json={})

    assert response.status_code == 404
    assert session.added == []


async def test_a_disabled_trigger_is_refused_in_exactly_the_same_words(
    api: ModuleType, no_broker: list[str]
) -> None:
    """Otherwise the endpoint is an oracle: a caller with a list of guesses learns which
    ones name a real trigger, which is most of the work of using one."""
    unknown = FakeSession(trigger=None)
    disabled = FakeSession(trigger=make_trigger_row(enabled=False))

    async with client(api, unknown, no_broker) as http:
        first = await http.post(f"/hooks/{TOKEN}", json={})
    async with client(api, disabled, no_broker) as http:
        second = await http.post(f"/hooks/{TOKEN}", json={})

    assert first.status_code == second.status_code == 404
    assert first.json() == second.json()


async def test_a_trigger_of_another_type_is_not_reachable_here(
    api: ModuleType, no_broker: list[str]
) -> None:
    # ``webhook_token`` is nullable and unique, so nothing at the database level stops a cron
    # trigger from carrying one. The type check is what keeps this endpoint to its own kind.
    session = FakeSession(trigger=make_trigger_row(type="cron"))

    async with client(api, session, no_broker) as http:
        response = await http.post(f"/hooks/{TOKEN}", json={})

    assert response.status_code == 404


async def test_a_resend_answers_with_the_run_that_already_exists(
    api: ModuleType, no_broker: list[str]
) -> None:
    from sqlalchemy.exc import IntegrityError

    existing = RunRow(id=RUN_ID, agent_id=AGENT_ID, input="New order A-1", status="running")
    session = FakeSession(
        trigger=make_trigger_row(),
        flush_raises=IntegrityError("INSERT INTO runs", {}, Exception("duplicate key")),
        existing=existing,
    )

    async with client(api, session, no_broker) as http:
        response = await http.post(f"/hooks/{TOKEN}", json={"id": "A-1"})

    # 200 and not 202: nothing was accepted this time, and the sender's retry needs to be
    # able to tell those apart.
    assert response.status_code == 200
    assert response.json()["run_id"] == str(RUN_ID)
    assert no_broker == []


async def test_a_paused_agent_is_refused_the_way_the_manual_route_refuses(
    api: ModuleType, no_broker: list[str]
) -> None:
    session = FakeSession(trigger=make_trigger_row(), agent=make_agent_row(status="paused"))

    async with client(api, session, no_broker) as http:
        response = await http.post(f"/hooks/{TOKEN}", json={})

    assert response.status_code == 409
    assert response.json()["detail"] == "agent_paused"
    assert response.json()["code"] == "agent_not_active"


async def test_a_body_over_the_ceiling_is_refused(
    api: ModuleType, no_broker: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("WEBHOOK_MAX_BODY_BYTES", "64")
    get_settings.cache_clear()
    session = FakeSession(trigger=make_trigger_row())

    async with client(api, session, no_broker) as http:
        response = await http.post(f"/hooks/{TOKEN}", json={"id": "A" * 200})

    assert response.status_code == 413
    # Refused before the trigger was even looked up: whatever arrives here is paid for by the
    # token once it reaches a model, so the ceiling is the first thing applied.
    assert "select_trigger" not in session.calls


async def test_a_body_that_is_not_json_is_refused(api: ModuleType, no_broker: list[str]) -> None:
    session = FakeSession(trigger=make_trigger_row())

    async with client(api, session, no_broker) as http:
        response = await http.post(
            f"/hooks/{TOKEN}", content=b"id=A-1", headers={"content-type": "application/json"}
        )

    assert response.status_code == 400


async def test_an_empty_body_is_an_empty_payload_rather_than_an_error(
    api: ModuleType, no_broker: list[str]
) -> None:
    # Plenty of senders announce an event with no fields; refusing those would rule out the
    # plainest use of a webhook trigger, which is "something happened, go and look".
    session = FakeSession(trigger=make_trigger_row(input_template="Something happened."))

    async with client(api, session, no_broker) as http:
        response = await http.post(f"/hooks/{TOKEN}", content=b"")

    assert response.status_code == 202
    (run,) = session.added
    assert run.input == "Something happened."


def test_the_idempotency_key_prefers_the_header_the_sender_sent() -> None:
    assert routes.idempotency_key("order-42", b'{"id": "A-1"}') == "order-42"


def test_the_idempotency_key_falls_back_to_the_digest_of_the_body() -> None:
    body = b'{"id": "A-1"}'
    assert routes.idempotency_key(None, body) == hashlib.sha256(body).hexdigest()
    # And an empty header is not a key: a sender that emits ``Idempotency-Key:`` with nothing
    # after it would otherwise deduplicate every one of its deliveries onto one run.
    assert routes.idempotency_key("", body) == hashlib.sha256(body).hexdigest()


def test_two_different_bodies_are_two_deliveries() -> None:
    assert routes.idempotency_key(None, json.dumps({"id": 1}).encode()) != routes.idempotency_key(
        None, json.dumps({"id": 2}).encode()
    )


def test_the_token_does_not_survive_into_a_log_record() -> None:
    """uvicorn writes the full path of every request, and the path holds the credential."""
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg='%s - "%s %s HTTP/%s" %d',
        args=("127.0.0.1:1", "POST", f"/hooks/{TOKEN}", "1.1", 202),
        exc_info=None,
    )

    assert RedactHookTokens().filter(record) is True
    assert TOKEN not in record.getMessage()
    assert "/hooks/{token}" in record.getMessage()


def test_redaction_leaves_everything_else_alone() -> None:
    record = logging.LogRecord(
        name="uvicorn.access",
        level=logging.INFO,
        pathname=__file__,
        lineno=1,
        msg="%s",
        args=("/api/v1/runs/0192f0c0-0000-7000-8000-0000000000d1",),
        exc_info=None,
    )

    RedactHookTokens().filter(record)
    assert record.getMessage() == "/api/v1/runs/0192f0c0-0000-7000-8000-0000000000d1"


def test_redaction_reaches_a_token_in_the_message_itself() -> None:
    # Not every log line puts the path in ``args``: an exception message carrying the URL,
    # or a middleware that formats its own string, would otherwise leak it.
    record = logging.LogRecord(
        name="somewhere.else",
        level=logging.WARNING,
        pathname=__file__,
        lineno=1,
        msg=f"upstream refused https://enxame.example/hooks/{TOKEN}?retry=1",
        args=None,
        exc_info=None,
    )

    RedactHookTokens().filter(record)
    assert TOKEN not in record.getMessage()
    assert "?retry=1" in record.getMessage()

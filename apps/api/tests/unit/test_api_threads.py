"""Unit tests for Thread routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import ThreadMessageRow, ThreadRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 15, 12, 0, 0, tzinfo=UTC)


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def __iter__(self) -> Any:
        return iter(self._rows)


class FakeThreadSession:
    def __init__(self) -> None:
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {
            DEFAULT_WORKSPACE_ID: WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
        }
        self.threads: dict[uuid.UUID, ThreadRow] = {}
        self.messages: dict[uuid.UUID, ThreadMessageRow] = {}

    async def execute(self, stmt: Any) -> Any:
        raw = str(stmt)
        if "FROM thread_messages" in raw:
            return FakeResult(list(self.messages.values()))
        return FakeResult(list(self.threads.values()))

    async def get(self, entity: Any, ident: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is ThreadRow:
            return self.threads.get(ident)
        if entity is ThreadMessageRow:
            return self.messages.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, ThreadRow):
            self.threads[instance.id] = instance
        elif isinstance(instance, ThreadMessageRow):
            self.messages[instance.id] = instance

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass


@pytest.fixture
def fake_session() -> FakeThreadSession:
    return FakeThreadSession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeThreadSession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_session
    return app


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_list_threads_empty(http: AsyncClient) -> None:
    resp = await http.get("/api/v1/threads")
    assert resp.status_code == 200
    assert resp.json() == {"items": []}


@pytest.mark.asyncio
async def test_list_threads_and_messages(http: AsyncClient, fake_session: FakeThreadSession) -> None:
    thread_id = uuid.uuid4()
    channel_id = uuid.uuid4()
    thread = ThreadRow(
        id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        external_contact_id="+5511999999999",
        contact_metadata={"name": "Cliente VIP"},
        status="open",
        last_message_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    fake_session.threads[thread_id] = thread

    msg_id = uuid.uuid4()
    msg = ThreadMessageRow(
        id=msg_id,
        thread_id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        direction="inbound",
        external_message_id="wamid-123",
        role="user",
        content="Olá, preciso de ajuda com minha fatura",
        media_urls=[],
        run_id=None,
        created_at=NOW,
    )
    fake_session.messages[msg_id] = msg

    resp = await http.get("/api/v1/threads")
    assert resp.status_code == 200
    data = resp.json()
    assert len(data["items"]) == 1
    assert data["items"][0]["external_contact_id"] == "+5511999999999"

    resp_msgs = await http.get(f"/api/v1/threads/{thread_id}/messages")
    assert resp_msgs.status_code == 200
    msgs_data = resp_msgs.json()
    assert len(msgs_data["items"]) == 1
    assert msgs_data["items"][0]["content"] == "Olá, preciso de ajuda com minha fatura"

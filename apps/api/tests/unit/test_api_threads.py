"""Unit tests for Thread routes."""

from __future__ import annotations

import asyncio
import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_bus, get_session
from enxame.db.models import ChannelRow, ThreadMessageRow, ThreadRow, WorkspaceRow
from enxame.domain.events import ThreadEvent, ThreadEventType
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 15, 12, 0, 0, tzinfo=UTC)


class FakeThreadStream:
    def __init__(self, events: list[ThreadEvent | None]) -> None:
        self._events = list(events)

    async def next_event(self, timeout: float | None = None) -> ThreadEvent | None:
        if self._events:
            return self._events.pop(0)
        return None


class FakeThreadBus:
    def __init__(self, events: list[ThreadEvent | None] | None = None) -> None:
        self.subscribed_workspaces: list[str] = []
        self.published: list[tuple[str, Any]] = []
        self.stream = FakeThreadStream(events or [])

    @asynccontextmanager
    async def thread_subscription(self, workspace_id: Any) -> AsyncIterator[FakeThreadStream]:
        self.subscribed_workspaces.append(str(workspace_id))
        yield self.stream

    async def publish_thread_event(self, workspace_id: Any, event: Any) -> None:
        self.published.append((str(workspace_id), event))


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
        self.channels: dict[uuid.UUID, ChannelRow] = {}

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
        if entity is ChannelRow:
            return self.channels.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if getattr(instance, "id", None) is None:
            instance.id = uuid.uuid4()
        if getattr(instance, "created_at", None) is None:
            instance.created_at = NOW
        if isinstance(instance, ThreadRow):
            if instance.updated_at is None:
                instance.updated_at = NOW
            if instance.last_message_at is None:
                instance.last_message_at = NOW
            if getattr(instance, "assigned_to", None) is None:
                instance.assigned_to = "agent"
            self.threads[instance.id] = instance
        elif isinstance(instance, ThreadMessageRow):
            self.messages[instance.id] = instance
        elif isinstance(instance, ChannelRow):
            self.channels[instance.id] = instance

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        yield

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
def fake_bus() -> FakeThreadBus:
    return FakeThreadBus()


@pytest.fixture
def app(
    monkeypatch: pytest.MonkeyPatch, fake_session: FakeThreadSession, fake_bus: FakeThreadBus
) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_session
    app.dependency_overrides[get_bus] = lambda: fake_bus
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
async def test_list_threads_and_messages(
    http: AsyncClient, fake_session: FakeThreadSession
) -> None:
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


@pytest.mark.asyncio
async def test_update_thread_status_publishes_event(
    http: AsyncClient, fake_session: FakeThreadSession, fake_bus: FakeThreadBus
) -> None:
    thread_id = uuid.uuid4()
    thread = ThreadRow(
        id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=uuid.uuid4(),
        external_contact_id="+5511999999999",
        contact_metadata={},
        status="open",
        last_message_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    fake_session.threads[thread_id] = thread

    resp = await http.patch(
        f"/api/v1/threads/{thread_id}/status",
        json={"status": "closed"},
    )
    assert resp.status_code == 200
    assert resp.json()["status"] == "closed"
    assert len(fake_bus.published) == 1
    ws_id, event = fake_bus.published[0]
    assert ws_id == str(DEFAULT_WORKSPACE_ID)
    assert event.type == ThreadEventType.THREAD_UPDATED
    assert event.status == "closed"
    assert event.thread_id == str(thread_id)


@pytest.mark.asyncio
async def test_threads_stream_returns_event_stream(app: Any, fake_bus: FakeThreadBus) -> None:
    event = ThreadEvent(
        type=ThreadEventType.MESSAGE_CREATED,
        workspace_id=str(DEFAULT_WORKSPACE_ID),
        thread_id=str(uuid.uuid4()),
        content_snippet="Hello SSE",
    )
    fake_bus.stream._events = [event]

    sent: list[dict[str, Any]] = []
    hung_up = asyncio.Event()

    async def receive() -> dict[str, Any]:
        if not sent:
            return {"type": "http.request"}
        await hung_up.wait()
        return {"type": "http.disconnect"}

    async def send(message: dict[str, Any]) -> None:
        sent.append(message)
        if len(sent) >= 2:
            hung_up.set()

    scope = {
        "type": "http",
        "asgi": {"version": "3.0", "spec_version": "2.3"},
        "http_version": "1.1",
        "method": "GET",
        "scheme": "http",
        "path": "/api/v1/threads/stream",
        "raw_path": b"/api/v1/threads/stream",
        "query_string": b"",
        "root_path": "",
        "headers": [(b"host", b"test"), (b"x-workspace-id", str(DEFAULT_WORKSPACE_ID).encode())],
        "client": ("127.0.0.1", 1234),
        "server": ("test", 80),
    }

    try:
        await asyncio.wait_for(app(scope, receive, send), timeout=3.0)
    except (TimeoutError, asyncio.CancelledError):
        pass

    start_msg = next((m for m in sent if m["type"] == "http.response.start"), None)
    assert start_msg is not None
    assert start_msg["status"] == 200
    headers = dict(start_msg["headers"])
    assert b"text/event-stream" in headers.get(b"content-type", b"")
    assert str(DEFAULT_WORKSPACE_ID) in fake_bus.subscribed_workspaces


@pytest.mark.asyncio
async def test_threads_event_stream_generator() -> None:
    from enxame.api.routes.threads import threads_event_stream

    thread_id = str(uuid.uuid4())
    event = ThreadEvent(
        type=ThreadEventType.THREAD_UPDATED,
        workspace_id=str(DEFAULT_WORKSPACE_ID),
        thread_id=thread_id,
        status="closed",
    )
    bus = FakeThreadBus([event])

    class FakeReq:
        def __init__(self) -> None:
            self._checks = 0

        async def is_disconnected(self) -> bool:
            self._checks += 1
            return self._checks > 2

    frames = []
    async for frame in threads_event_stream(DEFAULT_WORKSPACE_ID, bus, FakeReq()):  # type: ignore[arg-type]
        frames.append(frame)
        if len(frames) >= 2:
            break

    assert len(frames) >= 2
    assert frames[0]["event"] == "ping"
    assert frames[1]["event"] == "thread_updated"
    assert thread_id in frames[1]["data"]


@pytest.mark.asyncio
async def test_assign_thread_to_human_and_back_to_agent(
    http: AsyncClient, fake_session: FakeThreadSession, fake_bus: FakeThreadBus
) -> None:
    thread_id = uuid.uuid4()
    channel_id = uuid.uuid4()
    thread = ThreadRow(
        id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        external_contact_id="+5511999999999",
        contact_metadata={"name": "Cliente VIP"},
        status="open",
        assigned_to="agent",
        last_message_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    fake_session.threads[thread_id] = thread

    # 1. Assign to human operator
    resp = await http.post(
        f"/api/v1/threads/{thread_id}/assign",
        json={"assigned_to": "human"},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["assigned_to"] == "human"
    assert thread.assigned_to == "human"

    # Verify system message marker was stored
    assert len(fake_session.messages) == 1
    sys_msg = next(iter(fake_session.messages.values()))
    assert sys_msg.role == "system"
    assert sys_msg.direction == "outbound"
    assert "assigned to human operator" in sys_msg.content

    # Verify SSE events were published
    assert len(fake_bus.published) == 2
    _, event_updated = fake_bus.published[0]
    assert event_updated.type == ThreadEventType.THREAD_UPDATED
    assert event_updated.assigned_to == "human"

    _, event_created = fake_bus.published[1]
    assert event_created.type == ThreadEventType.MESSAGE_CREATED
    assert event_created.role == "system"

    # 2. Return to AI agent
    fake_bus.published.clear()
    resp2 = await http.post(
        f"/api/v1/threads/{thread_id}/assign",
        json={"assigned_to": "agent"},
    )
    assert resp2.status_code == 200
    data2 = resp2.json()
    assert data2["assigned_to"] == "agent"
    assert thread.assigned_to == "agent"

    assert len(fake_session.messages) == 2
    assert len(fake_bus.published) == 2
    _, event_updated2 = fake_bus.published[0]
    assert event_updated2.type == ThreadEventType.THREAD_UPDATED
    assert event_updated2.assigned_to == "agent"


@pytest.mark.asyncio
async def test_assign_thread_not_found(http: AsyncClient) -> None:
    non_existent = uuid.uuid4()
    resp = await http.post(
        f"/api/v1/threads/{non_existent}/assign",
        json={"assigned_to": "human"},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "thread_not_found"


@pytest.mark.asyncio
async def test_assign_thread_invalid_body(http: AsyncClient) -> None:
    thread_id = uuid.uuid4()
    resp = await http.post(
        f"/api/v1/threads/{thread_id}/assign",
        json={"assigned_to": "invalid_value"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_reply_thread_records_operator_message_and_egress(
    http: AsyncClient, fake_session: FakeThreadSession, fake_bus: FakeThreadBus
) -> None:
    thread_id = uuid.uuid4()
    channel_id = uuid.uuid4()

    channel = ChannelRow(
        id=channel_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        name="Suporte WhatsApp Sandbox",
        type="whatsapp",
        mode="auto",
        status="active",
        is_sandbox=True,
        credentials={"phone_number_id": "123", "access_token": "token"},
        created_at=NOW,
        updated_at=NOW,
    )
    fake_session.channels[channel_id] = channel

    thread = ThreadRow(
        id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        external_contact_id="+5511999999999",
        contact_metadata={"name": "Cliente VIP"},
        status="open",
        assigned_to="human",
        last_message_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    fake_session.threads[thread_id] = thread

    resp = await http.post(
        f"/api/v1/threads/{thread_id}/reply",
        json={
            "content": "Olá, sou o operador humano! Como posso te ajudar?",
            "media_urls": ["https://example.com/arquivo.pdf"],
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["role"] == "operator"
    assert data["direction"] == "outbound"
    assert data["content"] == "Olá, sou o operador humano! Como posso te ajudar?"
    assert data["media_urls"] == ["https://example.com/arquivo.pdf"]

    # Verify message was stored in DB session
    assert len(fake_session.messages) == 1
    stored_msg = next(iter(fake_session.messages.values()))
    assert stored_msg.role == "operator"
    assert stored_msg.direction == "outbound"

    # Verify event published via bus
    assert len(fake_bus.published) == 1
    _, event = fake_bus.published[0]
    assert event.type == ThreadEventType.MESSAGE_CREATED
    assert event.role == "operator"
    assert event.direction == "outbound"
    assert event.assigned_to == "human"


@pytest.mark.asyncio
async def test_reply_thread_not_found(http: AsyncClient) -> None:
    non_existent = uuid.uuid4()
    resp = await http.post(
        f"/api/v1/threads/{non_existent}/reply",
        json={"content": "Mensagem para lugar nenhum"},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "thread_not_found"


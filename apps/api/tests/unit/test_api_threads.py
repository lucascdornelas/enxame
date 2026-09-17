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
from enxame.db.models import ThreadMessageRow, ThreadRow, WorkspaceRow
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

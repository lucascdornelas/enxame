"""End-to-end multi-turn conversational pipeline tests for channels.

Simulates the lifecycle:
1. Inbound webhook turn arrives and is recorded in the Thread.
2. Celery task ``process_channel_message`` runs.
3. The conversation history of previous turns is passed as context to the agent.
4. Agent executes, generates response, and records outbound turn with ``run_id``.
5. Outbound message is dispatched to the channel provider's API (WhatsApp / Telegram).
6. Next turn receives the previous turn's context in the prompt.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import respx
from langchain_core.messages import AIMessage

from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.db.models import (
    AgentRow,
    ChannelRow,
    RunRow,
    ThreadMessageRow,
    ThreadRow,
    WorkspaceRow,
)
from enxame.domain.events import AgentEvent
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    ChannelMode,
    ChannelType,
)
from enxame.tasks.channels import _process_channel_message
from tests.fakes import FakeChatModel
from tests.unit.test_graph_builder import StubDispatcher

NOW = datetime.now(UTC)
PHONE_ID = "106540352242922"
META_TOKEN = "test-meta-token"
BOT_TOKEN = "123456:TELEGRAM-TOKEN"


class FakePipelineSession:
    """In-memory session holding channels, agents, threads, messages, and runs."""

    def __init__(self) -> None:
        self.clock = NOW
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
        self.channels: dict[uuid.UUID, ChannelRow] = {}
        self.agents: dict[uuid.UUID, AgentRow] = {}
        self.threads: dict[uuid.UUID, ThreadRow] = {}
        self.messages: dict[uuid.UUID, ThreadMessageRow] = {}
        self.runs: dict[uuid.UUID, RunRow] = {}
        self.commits = 0

    async def execute(self, statement: Any, params: Any = None) -> Any:
        sql = str(statement.compile())
        bound = statement.compile().params

        if "FROM threads" in sql:
            rows = [
                t
                for t in self.threads.values()
                if all(
                    getattr(t, field) == value
                    for field, value in (
                        ("channel_id", bound.get("channel_id_1")),
                        ("external_contact_id", bound.get("external_contact_id_1")),
                    )
                    if value is not None
                )
            ]
            return FakeResult(rows)

        if "FROM thread_messages" in sql:
            rows = [
                m
                for m in self.messages.values()
                if all(
                    getattr(m, field) == value
                    for field, value in (
                        ("id", bound.get("id_1")),
                        ("channel_id", bound.get("channel_id_1")),
                        ("external_message_id", bound.get("external_message_id_1")),
                        ("thread_id", bound.get("thread_id_1")),
                    )
                    if value is not None
                )
            ]
            # Handle ORDER BY created_at DESC / ASC and LIMIT
            if "ORDER BY thread_messages.created_at DESC" in sql:
                rows = sorted(rows, key=lambda r: r.created_at, reverse=True)
            elif "ORDER BY thread_messages.created_at ASC" in sql:
                rows = sorted(rows, key=lambda r: r.created_at)
            limit = bound.get("param_1")
            if isinstance(limit, int):
                rows = rows[:limit]
            return FakeResult(rows)

        if "FROM agents" in sql:
            agent_id = bound.get("id_1") or bound.get("param_1")
            rows = [self.agents[agent_id]] if agent_id in self.agents else []
            return FakeResult(rows)

        if "FROM runs" in sql:
            run_id = bound.get("id_1") or bound.get("param_1")
            rows = [self.runs[run_id]] if run_id in self.runs else []
            return FakeResult(rows)

        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is ChannelRow:
            return self.channels.get(uuid.UUID(str(ident)))
        if entity is AgentRow:
            return self.agents.get(uuid.UUID(str(ident)))
        if entity is ThreadRow:
            return self.threads.get(uuid.UUID(str(ident)))
        if entity is ThreadMessageRow:
            return self.messages.get(uuid.UUID(str(ident)))
        if entity is RunRow:
            return self.runs.get(uuid.UUID(str(ident)))
        return None

    def add(self, instance: Any) -> None:
        if instance.id is None:
            instance.id = uuid.uuid4()
        if getattr(instance, "created_at", None) is None:
            self.clock += timedelta(seconds=1)
            instance.created_at = self.clock
        if isinstance(instance, ThreadRow):
            if instance.updated_at is None:
                instance.updated_at = self.clock
            if instance.last_message_at is None:
                instance.last_message_at = self.clock
            self.threads[instance.id] = instance
        elif isinstance(instance, ThreadMessageRow):
            self.messages[instance.id] = instance
        elif isinstance(instance, RunRow):
            self.runs[instance.id] = instance
        elif isinstance(instance, AgentRow):
            self.agents[instance.id] = instance
        elif isinstance(instance, ChannelRow):
            self.channels[instance.id] = instance

    async def scalars(self, statement: Any, params: Any = None) -> FakeResult:
        return FakeResult([(1, uuid.uuid4())])

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        self.commits += 1

    async def rollback(self) -> None:
        pass

    async def delete(self, instance: Any) -> None:
        pass

    @asynccontextmanager
    async def begin_nested(self) -> AsyncIterator[None]:
        yield


class FakePipelineBus:
    def __init__(self) -> None:
        self.published: list[tuple[str, AgentEvent]] = []
        self.thread_events: list[tuple[str, dict[str, Any]]] = []

    async def publish(self, run_id: str, event: AgentEvent) -> None:
        self.published.append((run_id, event))

    async def publish_thread_event(
        self, workspace_id: uuid.UUID | str, event: dict[str, Any]
    ) -> None:
        self.thread_events.append((str(workspace_id), event))

    async def close(self) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any] | None = None, rowcount: int = 1) -> None:
        self._rows = rows or []
        self.rowcount = rowcount

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        return self._rows[0] if self._rows else (1, uuid.uuid4())

    def __iter__(self) -> Any:
        return iter(self._rows)


def make_setup(
    session: FakePipelineSession,
    channel_type: ChannelType,
    mode: ChannelMode = ChannelMode.AUTONOMOUS,
) -> tuple[ChannelRow, AgentRow, ThreadRow]:
    agent_id = uuid.uuid4()
    agent_row = AgentRow(
        id=agent_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        name="SupportBot",
        objective="Assist customers with orders",
        guidance="Be helpful and concise",
        provider="anthropic",
        model="claude-3-5-sonnet",
        max_iterations=5,
        status="active",
        created_at=NOW,
        updated_at=NOW,
    )
    session.agents[agent_id] = agent_row

    creds: dict[str, Any]
    contact_id: str
    if channel_type == ChannelType.WHATSAPP:
        creds = {
            "phone_number_id": PHONE_ID,
            "access_token": META_TOKEN,
            "verify_token": "ver",
        }
        contact_id = "5511999998888"
    elif channel_type == ChannelType.TELEGRAM:
        creds = {"bot_token": BOT_TOKEN}
        contact_id = "55511122"
    elif channel_type == ChannelType.ZENDESK:
        creds = {"subdomain": "acme", "email": "ops@acme.com", "api_token": "zen-token"}
        contact_id = "35436"
    else:  # INTERCOM
        creds = {"access_token": "intercom-token"}
        contact_id = "conv_123"

    channel_id = uuid.uuid4()
    channel_row = ChannelRow(
        id=channel_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        name="Customer Channel",
        type=str(channel_type),
        mode=str(mode),
        credentials=creds,
        agent_id=agent_id,
        status="active",
        created_at=NOW,
        updated_at=NOW,
    )
    session.channels[channel_id] = channel_row

    thread_id = uuid.uuid4()
    thread_row = ThreadRow(
        id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        external_contact_id=contact_id,
        contact_metadata={"name": "Lucas"},
        status="open",
        last_message_at=NOW,
        created_at=NOW,
        updated_at=NOW,
    )
    session.threads[thread_id] = thread_row

    return channel_row, agent_row, thread_row


@pytest.mark.asyncio
@respx.mock
async def test_whatsapp_multi_turn_dialogue() -> None:
    """Multi-turn test: Turn 1 (name introduction), then Turn 2 confirming the agent remembers the name."""
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.WHATSAPP)

    # WhatsApp API mock route
    wa_route = respx.post(f"https://graph.facebook.com/v20.0/{PHONE_ID}/messages").respond(
        status_code=200,
        json={"messaging_product": "whatsapp", "messages": [{"id": "wamid.OUT1"}]},
    )

    # --- Turn 1 ---
    # User sends: "Meu nome é Lucas"
    inbound_1 = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="wamid.IN1",
        role="user",
        content="Meu nome é Lucas",
        created_at=NOW,
    )
    session.messages[inbound_1.id] = inbound_1

    # Scripted LLM reply for Turn 1
    model_turn_1 = FakeChatModel(
        responses=[AIMessage(content="Olá Lucas, como posso te ajudar hoje?")]
    )
    runtime_turn_1 = LangGraphRuntime(chat_model=model_turn_1, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound_1.id),
        session_factory=factory,
        runtime=runtime_turn_1,
        bus=FakePipelineBus(),
    )

    # Verification of Turn 1
    assert wa_route.call_count == 1
    req1 = wa_route.calls[0].request
    assert "Olá Lucas, como posso te ajudar hoje?" in req1.read().decode()
    assert inbound_1.run_id is not None

    # Check that outbound message was recorded in thread
    outbound_messages = [m for m in session.messages.values() if m.direction == "outbound"]
    assert len(outbound_messages) == 1
    assert outbound_messages[0].content == "Olá Lucas, como posso te ajudar hoje?"
    assert outbound_messages[0].external_message_id == "wamid.OUT1"

    # --- Turn 2 ---
    # User sends: "Qual é o meu nome?"
    wa_route.respond(
        status_code=200,
        json={"messaging_product": "whatsapp", "messages": [{"id": "wamid.OUT2"}]},
    )

    inbound_2 = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="wamid.IN2",
        role="user",
        content="Qual é o meu nome?",
        created_at=NOW + timedelta(minutes=2),
    )
    session.messages[inbound_2.id] = inbound_2

    # Scripted LLM reply for Turn 2
    model_turn_2 = FakeChatModel(responses=[AIMessage(content="Seu nome é Lucas.")])
    runtime_turn_2 = LangGraphRuntime(chat_model=model_turn_2, dispatcher=StubDispatcher())

    await _process_channel_message(
        str(inbound_2.id),
        session_factory=factory,
        runtime=runtime_turn_2,
        bus=FakePipelineBus(),
    )

    # Verification of Turn 2
    assert wa_route.call_count == 2
    req2 = wa_route.calls[1].request
    assert "Seu nome é Lucas." in req2.read().decode()

    # Crucial check: model received the full history of Turn 1 and Turn 2!
    assert len(model_turn_2.calls) == 1
    call_messages = model_turn_2.calls[0]
    # System message, Human 1 ("Meu nome é Lucas"), AI 1 ("Olá Lucas..."), Human 2 ("Qual é o meu nome?")
    assert len(call_messages) == 4
    assert call_messages[1].content == "Meu nome é Lucas"
    assert call_messages[2].content == "Olá Lucas, como posso te ajudar hoje?"
    assert call_messages[3].content == "Qual é o meu nome?"

    outbound_messages = [m for m in session.messages.values() if m.direction == "outbound"]
    assert len(outbound_messages) == 2
    assert outbound_messages[1].content == "Seu nome é Lucas."
    assert outbound_messages[1].external_message_id == "wamid.OUT2"


@pytest.mark.asyncio
@respx.mock
async def test_telegram_multi_turn_dialogue() -> None:
    """Multi-turn test on Telegram channel."""
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.TELEGRAM)

    tg_route = respx.post(f"https://api.telegram.org/bot{BOT_TOKEN}/sendMessage").respond(
        status_code=200,
        json={"ok": True, "result": {"message_id": 101}},
    )

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="123",
        role="user",
        content="Preciso de ajuda com o pedido 555",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Vou verificar o pedido 555 para você.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )

    assert tg_route.called
    req = tg_route.calls.last.request
    assert "Vou verificar o pedido 555 para você." in req.read().decode()
    assert '"chat_id":"55511122"' in req.read().decode()


@pytest.mark.asyncio
async def test_process_channel_message_skips_when_already_processed() -> None:
    """An inbound message that already has a run_id is not processed a second time."""
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.WHATSAPP)

    run_id = uuid.uuid4()
    session.runs[run_id] = RunRow(
        id=run_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        agent_id=channel.agent_id,
        status="succeeded",
        input="Msg",
    )
    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="wamid.DUP",
        role="user",
        content="Msg",
        run_id=run_id,
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound
    outbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="outbound",
        external_message_id="wamid.OUT_DUP",
        role="assistant",
        content="Already answered",
        run_id=run_id,
        created_at=NOW,
    )
    session.messages[outbound.id] = outbound

    model = FakeChatModel(responses=[AIMessage(content="Should not run")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )

    # Model was never invoked
    assert len(model.calls) == 0


@pytest.mark.asyncio
async def test_process_channel_message_skips_when_channel_is_paused() -> None:
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.WHATSAPP)
    channel.status = "paused"

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="wamid.PAUSED",
        role="user",
        content="Msg",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Should not run")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )
    assert len(model.calls) == 0


@pytest.mark.asyncio
async def test_process_channel_message_skips_when_agent_inactive() -> None:
    session = FakePipelineSession()
    channel, agent, thread = make_setup(session, ChannelType.WHATSAPP)
    agent.status = "paused"

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="wamid.AGENT_PAUSED",
        role="user",
        content="Hello",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Should not run")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )
    assert len(model.calls) == 0


@pytest.mark.asyncio
@respx.mock
async def test_whatsapp_refuses_when_24h_window_expired_in_pipeline() -> None:
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.WHATSAPP)

    wa_route = respx.post(f"https://graph.facebook.com/v20.0/{PHONE_ID}/messages")

    # Inbound arrived 25 hours ago
    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="wamid.EXPIRED",
        role="user",
        content="Msg",
        created_at=NOW - timedelta(hours=25),
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Resposta tardia.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )

    # Agent ran and recorded outbound message in thread
    outbound = [m for m in session.messages.values() if m.direction == "outbound"]
    assert len(outbound) == 1
    assert outbound[0].content == "Resposta tardia."
    # But network delivery to WhatsApp was blocked due to 24h window
    assert not wa_route.called


@pytest.mark.asyncio
@respx.mock
async def test_zendesk_pipeline_pilot_mode_creates_internal_note() -> None:
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(
        session, ChannelType.ZENDESK, mode=ChannelMode.DRAFT_INTERNAL_NOTE
    )

    zen_route = respx.post("https://acme.zendesk.com/api/v2/tickets/35436/comments.json").respond(
        status_code=200,
        json={"comment": {"id": 9901}},
    )

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="35436:1",
        role="user",
        content="Preciso de ajuda com reembolso",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Rascunho: sugerir reembolso de 50%.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )

    assert zen_route.called
    req = zen_route.calls.last.request
    body = req.read().decode()
    # In pilot mode (draft_internal_note), public must be false
    assert '"public":false' in body
    assert '"tags":["enxame_agent"]' in body
    assert "Rascunho: sugerir reembolso de 50%." in body

    outbound = [m for m in session.messages.values() if m.direction == "outbound"]
    assert len(outbound) == 1
    assert outbound[0].content == "Rascunho: sugerir reembolso de 50%."
    assert outbound[0].external_message_id == "9901"


@pytest.mark.asyncio
@respx.mock
async def test_zendesk_pipeline_autonomous_mode_creates_public_comment() -> None:
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.ZENDESK, mode=ChannelMode.AUTONOMOUS)

    zen_route = respx.post("https://acme.zendesk.com/api/v2/tickets/35436/comments.json").respond(
        status_code=200,
        json={"comment": {"id": 9902}},
    )

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="35436:2",
        role="user",
        content="Olá",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Olá, como posso ajudar?")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )

    assert zen_route.called
    req = zen_route.calls.last.request
    body = req.read().decode()
    assert '"public":true' in body


@pytest.mark.asyncio
@respx.mock
async def test_intercom_pipeline_pilot_mode_creates_note() -> None:
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(
        session, ChannelType.INTERCOM, mode=ChannelMode.DRAFT_INTERNAL_NOTE
    )

    intercom_route = respx.post("https://api.intercom.io/conversations/conv_123/reply").respond(
        status_code=200,
        json={"id": "note_444"},
    )

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="notif_1",
        role="user",
        content="Dúvida técnica",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Nota: verificar logs do cliente.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )

    assert intercom_route.called
    req = intercom_route.calls.last.request
    body = req.read().decode()
    assert '"message_type":"note"' in body
    assert "Nota: verificar logs do cliente." in body

    outbound = [m for m in session.messages.values() if m.direction == "outbound"]
    assert len(outbound) == 1
    assert outbound[0].content == "Nota: verificar logs do cliente."
    assert outbound[0].external_message_id == "note_444"


@pytest.mark.asyncio
@respx.mock
async def test_intercom_pipeline_autonomous_mode_creates_comment() -> None:
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.INTERCOM, mode=ChannelMode.AUTONOMOUS)

    intercom_route = respx.post("https://api.intercom.io/conversations/conv_123/reply").respond(
        status_code=200,
        json={"id": "comment_445"},
    )

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="notif_2",
        role="user",
        content="Bom dia",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Bom dia! Tudo bem?")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=FakePipelineBus(),
    )

    assert intercom_route.called
    req = intercom_route.calls.last.request
    body = req.read().decode()
    assert '"message_type":"comment"' in body


@pytest.mark.asyncio
async def test_sandbox_channel_pipeline_bypasses_http_and_delivers_turn() -> None:
    """When channel is in sandbox mode, pipeline completes without HTTP calls and emits thread event."""
    session = FakePipelineSession()
    channel, _agent, thread = make_setup(session, ChannelType.WHATSAPP)
    channel.is_sandbox = True
    channel.credentials = {}

    inbound = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=thread.id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel.id,
        direction="inbound",
        external_message_id="sandbox_in_1",
        role="user",
        content="Olá do ambiente de teste",
        created_at=NOW,
    )
    session.messages[inbound.id] = inbound

    model = FakeChatModel(responses=[AIMessage(content="Olá! Resposta no sandbox.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())

    @asynccontextmanager
    async def factory() -> AsyncIterator[FakePipelineSession]:
        yield session

    bus = FakePipelineBus()
    await _process_channel_message(
        str(inbound.id),
        session_factory=factory,
        runtime=runtime,
        bus=bus,
    )

    # Find outbound turn in messages
    outbounds = [
        m
        for m in session.messages.values()
        if m.thread_id == thread.id and m.direction == "outbound"
    ]
    assert len(outbounds) == 1
    outbound = outbounds[0]
    assert outbound.role == "assistant"
    assert outbound.content == "Olá! Resposta no sandbox."
    assert outbound.external_message_id.startswith("sandbox_")

    # Verify Redis thread event was emitted
    assert len(bus.thread_events) == 1
    ws_id, event = bus.thread_events[0]
    assert ws_id == str(DEFAULT_WORKSPACE_ID)
    if isinstance(event, dict):
        assert event["type"] == "message_created"
        assert event["channel_id"] == str(channel.id)
        assert event["thread_id"] == str(thread.id)
        assert event["message_id"] == str(outbound.id)
        assert event["metadata"]["is_sandbox"] is True
        assert event["direction"] == "outbound"
    else:
        assert event.type == "message_created"
        assert event.channel_id == str(channel.id)
        assert event.thread_id == str(thread.id)
        assert event.message_id == str(outbound.id)
        assert event.metadata["is_sandbox"] is True
        assert event.direction == "outbound"

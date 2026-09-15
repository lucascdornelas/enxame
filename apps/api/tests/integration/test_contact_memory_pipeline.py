"""Multi-turn integration test for contact memory recording and dynamic injection.

Spec requirement:
- Turn 1: Agent receives a message from contact and invokes `record_contact_memory(fact=..., category=...)`.
  The memory is persisted to `contact_memories`.
- Turn 2: Agent receives another message from the same contact.
  The runtime loads active contact memories and injects `[Known Contact: <id> | Relevant Facts: ...]`
  into the system prompt before calling the model.
"""

from __future__ import annotations

import uuid
from contextlib import asynccontextmanager
from datetime import UTC, datetime
from typing import Any

import pytest
from langchain_core.messages import AIMessage, SystemMessage

from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.db.models import (
    AgentRow,
    ChannelRow,
    ContactMemoryRow,
    RunRow,
    ThreadMessageRow,
    ThreadRow,
    WorkspaceRow,
)
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    ChannelMode,
    ChannelType,
)
from enxame.tasks.channels import _process_channel_message
from tests.fakes import FakeChatModel
from tests.unit.test_graph_builder import StubDispatcher

NOW = datetime(2026, 9, 13, 14, 0, 0, tzinfo=UTC)


class FakeMultiTurnSession:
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
        self.channels: dict[uuid.UUID, ChannelRow] = {}
        self.agents: dict[uuid.UUID, AgentRow] = {}
        self.threads: dict[uuid.UUID, ThreadRow] = {}
        self.messages: dict[uuid.UUID, ThreadMessageRow] = {}
        self.runs: dict[uuid.UUID, RunRow] = {}
        self.memories: dict[uuid.UUID, ContactMemoryRow] = {}

    async def scalars(self, statement: Any, params: Any = None) -> Any:
        from enxame.db.models import RunStepRow

        # Handle add_step RETURNING statement
        step = RunStepRow(
            id=uuid.uuid4(),
            run_id=uuid.uuid4(),
            ordinal=1,
            iteration=1,
            type="text",
            payload={},
            created_at=NOW,
        )
        return FakeResult([step])

    async def execute(self, statement: Any, params: Any = None) -> Any:
        sql = str(statement.compile())
        bound = statement.compile().params

        if "FROM threads" in sql:
            rows = list(self.threads.values())
            target_chan = None
            target_contact = None
            for v in bound.values():
                if isinstance(v, uuid.UUID) and v in self.channels:
                    target_chan = v
                elif isinstance(v, str):
                    target_contact = v
            if target_chan:
                rows = [t for t in rows if t.channel_id == target_chan]
            if target_contact:
                rows = [t for t in rows if t.external_contact_id == target_contact]
            return FakeResult(rows)

        if "FROM thread_messages" in sql:
            rows = list(self.messages.values())
            for v in bound.values():
                if isinstance(v, uuid.UUID):
                    if v in self.messages:
                        rows = [self.messages[v]]
                    elif v in self.threads:
                        rows = [m for m in rows if m.thread_id == v]
                    elif v in self.runs:
                        rows = [m for m in rows if m.run_id == v]
            rows.sort(key=lambda r: r.created_at)
            return FakeResult(rows)

        if "FROM contact_memories" in sql:
            rows = list(self.memories.values())
            target_contact = None
            for v in bound.values():
                if isinstance(v, str) and not any(w.slug == v for w in self.workspaces.values()):
                    target_contact = v
            if target_contact:
                rows = [m for m in rows if m.external_contact_id == target_contact]
            rows.sort(key=lambda r: (r.created_at, r.id), reverse=True)
            return FakeResult(rows)

        if "UPDATE runs" in sql:
            return FakeResult([], rowcount=1)

        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is ChannelRow:
            return self.channels.get(ident)
        if entity is AgentRow:
            return self.agents.get(ident)
        if entity is ThreadRow:
            return self.threads.get(ident)
        if entity is ThreadMessageRow:
            return self.messages.get(ident)
        if entity is RunRow:
            return self.runs.get(ident)
        if entity is ContactMemoryRow:
            return self.memories.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, RunRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            instance.input_tokens = 0
            instance.output_tokens = 0
            instance.cache_read_tokens = 0
            instance.cost_cents = 0
            instance.iterations = 0
            self.runs[instance.id] = instance
        elif isinstance(instance, ThreadMessageRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            self.messages[instance.id] = instance
        elif isinstance(instance, ThreadRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            self.threads[instance.id] = instance
        elif isinstance(instance, ContactMemoryRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            if instance.updated_at is None:
                instance.updated_at = NOW
            self.memories[instance.id] = instance

    @asynccontextmanager
    async def begin_nested(self):
        yield self

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any], rowcount: int = 0) -> None:
        self._rows = rows
        self.rowcount = rowcount

    def scalars(self) -> FakeResult:
        return self

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        return self._rows[0]

    def all(self) -> list[Any]:
        return list(self._rows)

    def __iter__(self) -> Any:
        return iter(self._rows)


class FakeMemoryStore:
    def __init__(self, session: FakeMultiTurnSession) -> None:
        self.session = session

    async def list_active_memories(
        self, workspace_id: uuid.UUID, external_contact_id: str, limit: int = 50
    ) -> list[Any]:
        from enxame.db.repositories import to_contact_memory

        mems = [
            to_contact_memory(m)
            for m in self.session.memories.values()
            if m.workspace_id == workspace_id and m.external_contact_id == external_contact_id
        ]
        mems.sort(key=lambda m: (m.created_at, m.id), reverse=True)
        return mems[:limit]

    async def record_contact_memory(
        self,
        *,
        workspace_id: uuid.UUID,
        external_contact_id: str,
        fact: str,
        category: str,
        source_run_id: uuid.UUID | None = None,
        channel_id: uuid.UUID | None = None,
    ) -> Any:
        from enxame.db.repositories import to_contact_memory

        row = ContactMemoryRow(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            external_contact_id=external_contact_id,
            fact=fact,
            category=category,
            source_run_id=source_run_id,
            channel_id=channel_id,
            created_at=NOW,
            updated_at=NOW,
        )
        self.session.memories[row.id] = row
        return to_contact_memory(row)


class FakeBus:
    def __init__(self) -> None:
        self.published: list[tuple[str, Any]] = []

    async def publish(self, channel: str, event: Any) -> None:
        self.published.append((channel, event))

    async def close(self) -> None:
        pass


@pytest.mark.asyncio
async def test_contact_memory_multi_turn_recording_and_injection() -> None:
    session = FakeMultiTurnSession()
    memory_store = FakeMemoryStore(session)
    bus = FakeBus()

    # 1. Setup Agent and Channel
    agent_id = uuid.uuid4()
    session.agents[agent_id] = AgentRow(
        id=agent_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        name="Support Agent",
        objective="You help customers professionally.",
        provider="google",
        model="gemini-3.5-flash",
        status="active",
        max_iterations=10,
        tools=[],
        knowledge_bases=[],
        subagents=[],
    )

    channel_id = uuid.uuid4()
    session.channels[channel_id] = ChannelRow(
        id=channel_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        name="WhatsApp Support",
        type=ChannelType.WHATSAPP.value,
        mode=ChannelMode.AUTONOMOUS.value,
        agent_id=agent_id,
        credentials={"phone_number_id": "123", "access_token": "token"},
        status="active",
    )

    contact_id = "+5511988887777"
    thread_id = uuid.uuid4()
    session.threads[thread_id] = ThreadRow(
        id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        external_contact_id=contact_id,
        status="open",
        created_at=NOW,
        updated_at=NOW,
    )

    # --- TURN 1: Customer reveals a preference ---
    msg1_id = uuid.uuid4()
    session.messages[msg1_id] = ThreadMessageRow(
        id=msg1_id,
        thread_id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        direction="inbound",
        external_message_id="wamid-turn-1",
        role="user",
        content="Hello, please always send my reports on Mondays.",
        created_at=NOW,
    )

    # Model on turn 1: calls record_contact_memory, then confirms
    call_mem_tool = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "record_contact_memory",
                "args": {
                    "fact": "Customer wants all reports delivered on Mondays",
                    "category": "preference",
                },
                "id": "call-rec-1",
                "type": "tool_call",
            }
        ],
    )
    reply_turn1 = AIMessage(content="Understood! I noted that you want reports on Mondays.")

    chat_model_turn1 = FakeChatModel(responses=[call_mem_tool, reply_turn1])
    runtime_turn1 = LangGraphRuntime(
        dispatcher=StubDispatcher(),
        chat_model=chat_model_turn1,
        contact_memory_writer=memory_store,
        contact_memory_store=memory_store,
    )

    @asynccontextmanager
    async def factory():
        yield session

    import httpx
    import respx

    with respx.mock:
        respx.post("https://graph.facebook.com/v20.0/123/messages").mock(
            return_value=httpx.Response(200, json={"messages": [{"id": "wamid.out-1"}]})
        )

        await _process_channel_message(
            str(msg1_id),
            session_factory=factory,
            runtime=runtime_turn1,
            bus=bus,
        )

    # Verify Turn 1 recorded memory in session
    assert len(session.memories) == 1
    stored_mem = next(iter(session.memories.values()))
    assert stored_mem.external_contact_id == contact_id
    assert stored_mem.fact == "Customer wants all reports delivered on Mondays"
    assert stored_mem.category == "preference"

    # --- TURN 2: Customer returns with a new question ---
    msg2_id = uuid.uuid4()
    session.messages[msg2_id] = ThreadMessageRow(
        id=msg2_id,
        thread_id=thread_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        channel_id=channel_id,
        direction="inbound",
        external_message_id="wamid-turn-2",
        role="user",
        content="When should I expect my upcoming report?",
        created_at=NOW,
    )

    reply_turn2 = AIMessage(content="As you requested, your report will be sent on Monday!")
    chat_model_turn2 = FakeChatModel(responses=[reply_turn2])
    runtime_turn2 = LangGraphRuntime(
        dispatcher=StubDispatcher(),
        chat_model=chat_model_turn2,
        contact_memory_writer=memory_store,
        contact_memory_store=memory_store,
    )

    with respx.mock:
        respx.post("https://graph.facebook.com/v20.0/123/messages").mock(
            return_value=httpx.Response(200, json={"messages": [{"id": "wamid.out-2"}]})
        )

        await _process_channel_message(
            str(msg2_id),
            session_factory=factory,
            runtime=runtime_turn2,
            bus=bus,
        )

    # Verify Turn 2 model received the system message containing the injected memory!
    assert len(chat_model_turn2.calls) > 0
    turn2_messages = chat_model_turn2.calls[0]
    assert isinstance(turn2_messages[0], SystemMessage)
    system_prompt = turn2_messages[0].content

    assert f"[Known Contact: {contact_id}" in system_prompt
    assert "- [preference] Customer wants all reports delivered on Mondays" in system_prompt

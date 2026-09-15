"""Unit tests for Contact Memory prompt injection and record_contact_memory binding in graph builder."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

from enxame.domain.models import (
    ContactMemory,
    ContactMemoryCategory,
)
from enxame.domain.protocols import ToolContext
from enxame.graph.builder import build_graph
from tests.fakes import FakeChatModel
from tests.unit.test_graph_builder import StubDispatcher, make_agent

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)


class FakeMemoryWriter:
    def __init__(self) -> None:
        self.saved: list[dict] = []

    async def record_contact_memory(
        self,
        *,
        workspace_id: uuid.UUID,
        external_contact_id: str,
        fact: str,
        category: str,
        source_run_id: uuid.UUID | None = None,
        channel_id: uuid.UUID | None = None,
    ) -> ContactMemory:
        record = {
            "workspace_id": workspace_id,
            "external_contact_id": external_contact_id,
            "fact": fact,
            "category": category,
            "source_run_id": source_run_id,
            "channel_id": channel_id,
        }
        self.saved.append(record)
        return ContactMemory(
            id=uuid.uuid4(),
            workspace_id=workspace_id,
            external_contact_id=external_contact_id,
            fact=fact,
            category=ContactMemoryCategory(category),
            source_run_id=source_run_id,
            channel_id=channel_id,
            created_at=NOW,
            updated_at=NOW,
        )


@pytest.mark.asyncio
async def test_contact_memories_injected_into_system_prompt() -> None:
    agent = make_agent(with_tool=False)
    contact_id = "user_vip_99"
    memories = [
        ContactMemory(
            id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            external_contact_id=contact_id,
            fact="Prefers dark roast coffee only",
            category=ContactMemoryCategory.PREFERENCE,
            created_at=NOW,
            updated_at=NOW,
        )
    ]

    model = FakeChatModel(responses=[AIMessage(content="Hello! I know you prefer dark roast.")])
    context = ToolContext(
        run_id=str(uuid.uuid4()),
        workspace_id=str(uuid.uuid4()),
    )

    graph = build_graph(
        agent,
        model,
        StubDispatcher(),
        context,
        external_contact_id=contact_id,
        contact_memories=memories,
    )

    state = await graph.ainvoke({"messages": [HumanMessage(content="Hi")], "iteration": 0})
    assert state["messages"][-1].content == "Hello! I know you prefer dark roast."

    # Check that model received the system message containing the contact memory
    first_call_msgs = model.calls[0]
    assert isinstance(first_call_msgs[0], SystemMessage)
    sys_content = first_call_msgs[0].content
    assert f"[Known Contact: {contact_id}" in sys_content
    assert "- [preference] Prefers dark roast coffee only" in sys_content


@pytest.mark.asyncio
async def test_record_contact_memory_tool_bound_and_invoked() -> None:
    agent = make_agent(with_tool=False)
    contact_id = "user_vip_99"
    writer = FakeMemoryWriter()
    run_id = uuid.uuid4()
    ws_id = uuid.uuid4()

    # Step 1: Model calls record_contact_memory tool
    call_msg = AIMessage(
        content="",
        tool_calls=[
            {
                "name": "record_contact_memory",
                "args": {"fact": "Customer moved to London", "category": "context"},
                "id": "call-rec-1",
                "type": "tool_call",
            }
        ],
    )
    # Step 2: Model concludes after tool result
    final_msg = AIMessage(content="Noted, I updated your contact context.")

    model = FakeChatModel(responses=[call_msg, final_msg])
    context = ToolContext(run_id=str(run_id), workspace_id=str(ws_id))

    graph = build_graph(
        agent,
        model,
        StubDispatcher(),
        context,
        external_contact_id=contact_id,
        contact_memory_writer=writer,
    )

    state = await graph.ainvoke(
        {"messages": [HumanMessage(content="I moved to London")], "iteration": 0}
    )
    assert state["messages"][-1].content == "Noted, I updated your contact context."

    assert len(writer.saved) == 1
    assert writer.saved[0]["external_contact_id"] == contact_id
    assert writer.saved[0]["fact"] == "Customer moved to London"
    assert writer.saved[0]["category"] == "context"
    assert writer.saved[0]["source_run_id"] == run_id
    assert writer.saved[0]["workspace_id"] == ws_id

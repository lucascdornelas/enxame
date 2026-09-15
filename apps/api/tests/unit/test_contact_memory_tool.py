"""Unit tests for contact memories injection into system prompt and record_contact_memory synthetic tool."""

from __future__ import annotations

import json
import uuid
from datetime import UTC, datetime

import pytest

from enxame.domain.models import (
    RESERVED_TOOL_NAMES,
    ContactMemory,
    ContactMemoryCategory,
)
from enxame.graph.contact_memory_tool import (
    RECORD_CONTACT_MEMORY_TOOL_NAME,
    build_record_contact_memory_tool,
    format_contact_memory_prompt_block,
)

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)


def test_reserved_tool_names_includes_record_contact_memory() -> None:
    assert RECORD_CONTACT_MEMORY_TOOL_NAME in RESERVED_TOOL_NAMES
    assert RECORD_CONTACT_MEMORY_TOOL_NAME == "record_contact_memory"


def test_format_contact_memory_prompt_block_empty() -> None:
    assert format_contact_memory_prompt_block("user_123", []) == ""


def test_format_contact_memory_prompt_block_with_facts() -> None:
    memories = [
        ContactMemory(
            id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            external_contact_id="user_123",
            fact="Prefers invoice delivery on 10th of each month",
            category=ContactMemoryCategory.PREFERENCE,
            created_at=NOW,
            updated_at=NOW,
        ),
        ContactMemory(
            id=uuid.uuid4(),
            workspace_id=uuid.uuid4(),
            external_contact_id="user_123",
            fact="Contract allows max 5 admin seats",
            category=ContactMemoryCategory.CONSTRAINT,
            created_at=NOW,
            updated_at=NOW,
        ),
    ]

    block = format_contact_memory_prompt_block("user_123", memories)
    assert "[Known Contact: user_123" in block
    assert "- [preference] Prefers invoice delivery on 10th of each month" in block
    assert "- [constraint] Contract allows max 5 admin seats" in block


class FakeContactMemoryWriter:
    def __init__(self) -> None:
        self.recorded: list[dict] = []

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
        self.recorded.append(record)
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
async def test_build_record_contact_memory_tool_execution() -> None:
    writer = FakeContactMemoryWriter()
    ws_id = uuid.uuid4()
    run_id = uuid.uuid4()
    channel_id = uuid.uuid4()
    contact_id = "+5511999999999"

    tool = build_record_contact_memory_tool(
        writer=writer,
        workspace_id=ws_id,
        external_contact_id=contact_id,
        source_run_id=run_id,
        channel_id=channel_id,
    )

    assert tool.name == "record_contact_memory"
    res = await tool.ainvoke(
        {
            "fact": "Customer operates in logistics industry",
            "category": "context",
        }
    )

    data = json.loads(res)
    assert data["status"] == "recorded"
    assert data["fact"] == "Customer operates in logistics industry"
    assert data["category"] == "context"
    assert len(writer.recorded) == 1
    assert writer.recorded[0]["external_contact_id"] == contact_id
    assert writer.recorded[0]["workspace_id"] == ws_id
    assert writer.recorded[0]["source_run_id"] == run_id


@pytest.mark.asyncio
async def test_build_record_contact_memory_tool_invalid_category() -> None:
    writer = FakeContactMemoryWriter()
    tool = build_record_contact_memory_tool(
        writer=writer,
        workspace_id=uuid.uuid4(),
        external_contact_id="user_1",
    )

    res = await tool.ainvoke(
        {
            "fact": "Something",
            "category": "unsupported_cat",
        }
    )

    assert "error" in res.lower() or "invalid category" in res.lower()
    assert len(writer.recorded) == 0

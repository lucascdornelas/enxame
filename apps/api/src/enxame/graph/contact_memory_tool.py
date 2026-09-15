"""The synthetic tool that lets agents record contact-level memories, and the prompt block formatter."""

from __future__ import annotations

import json
import uuid
from typing import Protocol, runtime_checkable

import structlog
from langchain_core.tools import StructuredTool
from pydantic import BaseModel, Field

from enxame.domain.models import ContactMemory, ContactMemoryCategory

logger = structlog.get_logger(__name__)

RECORD_CONTACT_MEMORY_TOOL_NAME = "record_contact_memory"


class RecordContactMemoryArgs(BaseModel):
    fact: str = Field(
        description="The relevant fact, preference, or constraint learned about the customer/contact."
    )
    category: str = Field(
        description="Category of the memory: 'preference', 'context', or 'constraint'."
    )


@runtime_checkable
class ContactMemoryWriter(Protocol):
    async def record_contact_memory(
        self,
        *,
        workspace_id: uuid.UUID,
        external_contact_id: str,
        fact: str,
        category: str,
        source_run_id: uuid.UUID | None = None,
        channel_id: uuid.UUID | None = None,
    ) -> ContactMemory: ...


def format_contact_memory_prompt_block(
    external_contact_id: str, memories: list[ContactMemory]
) -> str:
    """Format stored contact memories into a structured block for the system prompt."""
    if not memories:
        return ""

    facts_lines = [
        f"- [{mem.category.value if hasattr(mem.category, 'value') else mem.category}] {mem.fact}"
        for mem in memories
    ]
    facts_str = "\n".join(facts_lines)
    return f"[Known Contact: {external_contact_id} | Relevant Facts:\n{facts_str}]"


def describe_record_tool(external_contact_id: str) -> str:
    return (
        f"Records a new long-term fact, preference, or constraint about the current contact ({external_contact_id}). "
        "Use this tool whenever the contact reveals a persistent preference (e.g. communication channel, preferred dates), "
        "relevant context (e.g. company size, plan tier), or constraints (e.g. compliance limits)."
    )


def build_record_contact_memory_tool(
    writer: ContactMemoryWriter,
    workspace_id: uuid.UUID,
    external_contact_id: str,
    source_run_id: uuid.UUID | None = None,
    channel_id: uuid.UUID | None = None,
) -> StructuredTool:
    """Build the synthetic `record_contact_memory` tool bound to the contact context."""

    async def run(fact: str, category: str) -> str:
        cat_lower = category.strip().lower()
        valid_cats = {c.value for c in ContactMemoryCategory}
        if cat_lower not in valid_cats:
            return f"error: invalid category '{category}'. Must be one of: {', '.join(sorted(valid_cats))}"

        fact_clean = fact.strip()
        if not fact_clean:
            return "error: fact cannot be blank"

        try:
            mem = await writer.record_contact_memory(
                workspace_id=workspace_id,
                external_contact_id=external_contact_id,
                fact=fact_clean,
                category=cat_lower,
                source_run_id=source_run_id,
                channel_id=channel_id,
            )
            return json.dumps(
                {
                    "status": "recorded",
                    "id": str(mem.id),
                    "external_contact_id": external_contact_id,
                    "fact": mem.fact,
                    "category": str(mem.category),
                }
            )
        except Exception as exc:  # noqa: BLE001
            logger.warning("contact_memory.record_failed", error=str(exc))
            return f"error: failed to record contact memory: {exc}"

    return StructuredTool.from_function(
        coroutine=run,
        name=RECORD_CONTACT_MEMORY_TOOL_NAME,
        description=describe_record_tool(external_contact_id),
        args_schema=RecordContactMemoryArgs,
    )

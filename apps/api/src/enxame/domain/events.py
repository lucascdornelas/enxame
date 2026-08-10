from __future__ import annotations

from enum import StrEnum
from typing import Any

from pydantic import BaseModel, Field


class StepType(StrEnum):
    THINKING = "thinking"
    TEXT = "text"
    TOOL_CALL = "tool_call"
    TOOL_RESULT = "tool_result"
    RETRIEVAL = "retrieval"
    DELEGATION = "delegation"
    DELEGATION_RESULT = "delegation_result"
    ERROR = "error"


class Usage(BaseModel):
    input_tokens: int = 0
    output_tokens: int = 0
    cache_read_tokens: int = 0


class AgentEvent(BaseModel):
    """Domain event emitted by the runtime.

    No LangGraph type crosses this boundary (spec invariant I2).
    """

    type: StepType
    iteration: int
    payload: dict[str, Any] = Field(default_factory=dict)
    usage: Usage = Field(default_factory=Usage)
    duration_ms: int | None = None

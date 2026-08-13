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
    # The only member the agent runtime never emits: it is written *about* a run rather than
    # by it. A trigger records the payload it fired with and any placeholder that resolved to
    # nothing, so the timeline can answer "why did the agent talk about an empty order?" —
    # and chaining records why a link was not followed. Deliberately not ``ERROR``: none of
    # these failed, and a run whose timeline opens with an error badge reads as broken.
    NOTE = "note"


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
    # Where this step sits in the run's history. ``None`` as the runtime emits it, because
    # nothing has stored it yet and a number the runtime invented would be a second,
    # disagreeing answer to the same question: the real one is computed inside the INSERT
    # that appends the step. The executor stamps it on before publishing, so it is the one
    # key a reader merging the stored history with the live bus can deduplicate on — see
    # ``adapters.redis_bus``, whose subscribe-first ordering is what makes duplicates
    # possible in the first place.
    ordinal: int | None = None

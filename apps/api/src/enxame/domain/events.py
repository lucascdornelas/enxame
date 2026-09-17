from __future__ import annotations

import uuid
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
    # The stored step's own key, stamped by the executor beside ``ordinal`` and ``None`` until
    # then, for the same reason. The ordinal orders and deduplicates; this identifies, and a
    # child step needs an identity to point at — ``run_steps.parent_step_id`` is a foreign key
    # to this column, not to a position in a list.
    id: uuid.UUID | None = None
    # Which delegation produced this step: the ``tool_use_id`` of the call the coordinator
    # made, or ``None`` for a step of the run's own agent.
    #
    # A correlator rather than the parent's id, because the runtime does not have ids — the
    # ordinal is computed inside the INSERT that appends the step, and nothing above the
    # database knows the key of a row until it has been written. What the runtime does have is
    # the id the model's tool call carried, which the executor already holds a map of; it
    # translates this into ``parent_step_id`` on the way to the table. It also survives a
    # coordinator delegating twice in one reply, which a "the last delegation" rule would not.
    parent_ref: str | None = None
    # The same relationship as ``parent_ref``, resolved: the key of the stored step this one
    # hangs from. Stamped by the executor beside ``id`` and ``ordinal``, from the map only it
    # holds, and ``None`` everywhere else.
    #
    # Both fields exist because they are answers to the same question from two vantage points,
    # and the published frame has to carry the one a *client* can use. A browser merging the
    # live stream into the stored history has ``parent_step_id`` on everything the API returned
    # and would otherwise need a second, different rule for the frames that arrived live —
    # which is the kind of duplication that ends with the two disagreeing about one step.
    parent_step_id: uuid.UUID | None = None
    # Which model produced this step's tokens, when it is not the run's own agent's (§5.2, D9).
    #
    # The cost of a delegation is added to the coordinator's run, and a subagent may run on a
    # different model: pricing a Haiku's tokens at a Sonnet's rate is an invented invoice, in
    # the direction that makes a monthly ceiling not hold. ``None`` means "the run's agent",
    # which is every step a coordinator takes itself.
    model: str | None = None


class ThreadEventType(StrEnum):
    THREAD_UPDATED = "thread_updated"
    MESSAGE_CREATED = "message_created"


class ThreadEvent(BaseModel):
    """Event emitted when a conversation thread or message is created or updated."""

    type: ThreadEventType | str
    workspace_id: str
    thread_id: str
    channel_id: str | None = None
    message_id: str | None = None
    direction: str | None = None
    role: str | None = None
    content: str | None = None
    content_snippet: str | None = None
    media_urls: list[str] = Field(default_factory=list)
    status: str | None = None
    assigned_to: str | None = None
    external_contact_id: str | None = None
    created_at: str | None = None
    metadata: dict[str, Any] = Field(default_factory=dict)

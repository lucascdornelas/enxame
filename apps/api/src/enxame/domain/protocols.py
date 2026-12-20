from __future__ import annotations

from collections.abc import AsyncIterator
from contextlib import AbstractAsyncContextManager
from dataclasses import dataclass
from typing import Any, Protocol, runtime_checkable

from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, Tool


class ExecutedTool(Protocol):
    content: str
    is_error: bool
    status_code: int | None


@dataclass(frozen=True, slots=True)
class ToolContext:
    """Which run a tool call belongs to.

    The one non-Protocol in this module, and it is here because it is the type of a
    parameter the protocol below declares — a signature and the types in it are read
    together or not at all.

    Every executor receives it, including the HTTP one that never reads it. The dispatcher
    calls every kind through a single signature, so the parameter belongs to the contract
    rather than to the executors that happen to need it. What needs it is ``transform``,
    which resolves ``source_step`` against *this* run and refuses every other one (spec
    §4.2.3): the field is a boundary of isolation, not a convenience.

    ``run_id`` is ``None`` in exactly one situation — ``POST /tools/{id}/test`` runs a tool
    with no run around it — and the parameter carrying this is deliberately **not**
    defaulted at the call sites. A default would let a caller inside a run forget to say so
    and get the no-run behaviour, and this repository runs no static type checker that
    would notice. Requiring the argument makes each caller state which of the two
    situations it is in.
    """

    run_id: str | None = None
    workspace_id: str | None = None


@runtime_checkable
class ToolExecutor(Protocol):
    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutedTool: ...


@runtime_checkable
class AgentRuntime(Protocol):
    def stream(
        self,
        agent: Agent,
        user_input: str,
        run_id: str,
        *,
        messages: list[Any] | None = None,
        external_contact_id: str | None = None,
        channel_id: Any | None = None,
    ) -> AsyncIterator[AgentEvent]: ...

    @property
    def final_output(self) -> str: ...


@runtime_checkable
class Embedder(Protocol):
    """Turns text into vectors, for one embedding model.

    **Two methods and not one, which is the whole design.** Some models are trained to be
    told which side of a search they are looking at — the E5 family wants ``query: `` on the
    question and ``passage: `` on the text being searched — and getting it wrong raises
    nothing: it returns *worse matches*, visible only as a search that quietly underperforms.
    Whether a model wants that, and what to prepend, is a property of the model, so the
    embedder is the only thing that can know it.

    Collapsed into a single ``embed``, the convention becomes the caller's job — and the
    callers are the ingestion pipeline on one side and the search tool on the other, which is
    precisely how one of the two comes to forget.

    ``dimensions`` is the width this model produces, and it decides which ``chunks_<dim>``
    table the vectors are stored in (§4.5).
    """

    dimensions: int

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        """Embed text being stored, in order — one vector per input, aligned by position."""
        ...

    async def embed_query(self, text: str) -> list[float]:
        """Embed a search, as one vector rather than a list of one."""
        ...


@runtime_checkable
class EventStream(Protocol):
    async def next_event(self, timeout: float | None = None) -> AgentEvent | None: ...

    def __aiter__(self) -> AsyncIterator[AgentEvent]: ...


@runtime_checkable
class EventBus(Protocol):
    async def publish(self, run_id: str, event: AgentEvent) -> None: ...

    # A context manager, not a ``subscribe`` returning an iterator: pub/sub does not
    # replay, so a reader that also reads the run's stored history has to have its
    # subscription live *before* that read, and only an explicit block can express it.
    def subscription(self, run_id: str) -> AbstractAsyncContextManager[EventStream]: ...

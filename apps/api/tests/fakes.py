"""Test doubles shared across test modules.

``FakeChatModel`` is written by hand rather than imported from ``langchain_core``'s own
test utilities so that the contract these tests lean on is stated here in full: one
scripted reply per invocation, tools recorded on bind, nothing else. A double owned by
the library moves with the library's internals, and the graph tests would then be
asserting against a fixture whose behaviour nobody in this repository chose.

The runtime doubles stand in for ``domain.protocols.AgentRuntime`` and are consumed by
the run executor and API tests rather than by the graph tests.
"""

from __future__ import annotations

from collections.abc import AsyncIterator, Sequence
from typing import Any

from langchain_core.callbacks import AsyncCallbackManagerForLLMRun, CallbackManagerForLLMRun
from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage
from langchain_core.outputs import ChatGeneration, ChatResult
from pydantic import ConfigDict, Field

from enxame.domain.events import AgentEvent


class FakeChatModel(BaseChatModel):
    """A chat model with scripted replies.

    Returns one ``AIMessage`` per invocation, in the order given; once the script runs
    out the last reply repeats, which is what lets a test drive an agent that never
    stops asking for tools.

    ``bind_tools`` records the tools and returns the model itself, so the graph under
    test is the real one rather than one built around a second, unrelated object.
    """

    responses: list[AIMessage]
    # A factory rather than a `[]` literal. Pydantic does copy a literal default for
    # every instance, so both forms are in fact per-instance here — but only the factory
    # says so without the reader having to know that, and a shared list would make a
    # test asserting on `calls` read another test's calls and pass for the wrong reason.
    calls: list[list[BaseMessage]] = Field(default_factory=list)
    bound_tools: list[Any] = Field(default_factory=list)

    model_config = ConfigDict(arbitrary_types_allowed=True)

    @property
    def _llm_type(self) -> str:
        return "fake"

    def bind_tools(self, tools: Sequence[Any], **kwargs: Any) -> FakeChatModel:
        self.bound_tools = list(tools)
        return self

    def _generate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: CallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        return self._scripted_reply(messages)

    async def _agenerate(
        self,
        messages: list[BaseMessage],
        stop: list[str] | None = None,
        run_manager: AsyncCallbackManagerForLLMRun | None = None,
        **kwargs: Any,
    ) -> ChatResult:
        # Both entry points share one implementation instead of the async one delegating
        # to the sync one, which would have to invent a run manager of the wrong type.
        # Neither emits callbacks: this double has no token stream to report, and the
        # graph does not read them.
        return self._scripted_reply(messages)

    def _scripted_reply(self, messages: list[BaseMessage]) -> ChatResult:
        self.calls.append(list(messages))
        index = min(len(self.calls) - 1, len(self.responses) - 1)
        # A fresh copy, with the id cleared. ``add_messages`` stamps an id onto whatever
        # object it is handed and then treats an id it has already seen as a
        # *replacement*: handing back the scripted message itself would make a repeated
        # reply overwrite the earlier one instead of extending the history, and the
        # router would then decide on a stale last message.
        reply = self.responses[index].model_copy(deep=True, update={"id": None})
        return ChatResult(generations=[ChatGeneration(message=reply)])


class FakeAgentRuntime:
    """A runtime that emits a fixed sequence of ``AgentEvent``, building no graph."""

    def __init__(self, events: list[AgentEvent], final_output: str = "done") -> None:
        self._events = events
        self._final_output = final_output
        self.cancelled = False
        # Recorded rather than ignored: the executor is the only thing that knows which run
        # it is executing, so "it passed the right id on" is a fact only a double can
        # witness. Without it the threading is untested at the one seam that matters.
        self.streamed: list[tuple[str, str]] = []

    async def stream(
        self, agent: Any, user_input: str, run_id: str, *, messages: list[Any] | None = None
    ) -> AsyncIterator[AgentEvent]:
        self.streamed.append((user_input, run_id))
        self.last_messages = messages
        for event in self._events:
            yield event

    async def cancel(self) -> None:
        self.cancelled = True

    @property
    def final_output(self) -> str:
        return self._final_output


class RaisingAgentRuntime:
    """A runtime that raises a given exception, for exercising failure paths.

    ``BaseException`` rather than ``Exception``: the executor's default terminal state is
    only observable through something no ``except Exception`` catches.
    """

    def __init__(self, error: BaseException) -> None:
        self._error = error
        self.final_output = ""

    async def stream(
        self, agent: Any, user_input: str, run_id: str, *, messages: list[Any] | None = None
    ) -> AsyncIterator[AgentEvent]:
        raise self._error
        yield  # pragma: no cover  makes this an async generator function

    async def cancel(self) -> None:
        return None

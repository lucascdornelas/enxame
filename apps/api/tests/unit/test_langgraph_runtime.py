"""Tests for the adapter that turns a graph run into domain events.

Every test here drives the real compiled graph over a scripted chat model instead of
handing messages to the translator directly. What this adapter has to read is built by
LangGraph — the ``status`` a ``ToolMessage`` carries, the shape of an update chunk, which
node reports the iteration — so a test that hand-rolled those messages would be pinning
our guess about the library rather than the library.

The assertions on ``is_error`` are the point of the error tests: an event that says a
failed call succeeded is still a well-formed event, and everything downstream — the run's
step history, the timeline an operator reads — repeats it.
"""

from __future__ import annotations

import json
import warnings
from typing import Any

from langchain_core.messages import AIMessage

from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.domain.events import AgentEvent, StepType
from enxame.domain.models import Agent, KnowledgeBaseRef
from enxame.graph.knowledge_tool import SEARCH_TOOL_NAME
from enxame.graph.tools import ERROR_PREFIX
from tests.fakes import FakeChatModel
from tests.unit.test_graph_builder import StubDispatcher, make_agent

RUN_ID = "0192f0c0-0000-7000-8000-0000000000fb"

USAGE: dict[str, Any] = {
    "input_tokens": 100,
    "output_tokens": 20,
    "total_tokens": 120,
    "input_token_details": {"cache_read": 30},
}


def calls_tool(text: str = "Let me look that up.", name: str = "get_order") -> AIMessage:
    return AIMessage(
        content=text,
        tool_calls=[{"name": name, "args": {"id": "42"}, "id": "call-1", "type": "tool_call"}],
        usage_metadata=USAGE,
    )


def calls_two_tools(text: str = "") -> AIMessage:
    return AIMessage(
        content=text,
        tool_calls=[
            {"name": "get_order", "args": {"id": "1"}, "id": "call-1", "type": "tool_call"},
            {"name": "get_order", "args": {"id": "2"}, "id": "call-2", "type": "tool_call"},
        ],
        usage_metadata=USAGE,
    )


def runtime_for(
    *responses: AIMessage, dispatcher: StubDispatcher | None = None
) -> LangGraphRuntime:
    model = FakeChatModel(responses=list(responses))
    return LangGraphRuntime(chat_model=model, dispatcher=dispatcher or StubDispatcher())


async def collect(
    runtime: LangGraphRuntime, agent: Agent | None = None, run_id: str = RUN_ID
) -> list[AgentEvent]:
    return [
        event async for event in runtime.stream(agent or make_agent(), "where is order 42?", run_id)
    ]


async def test_a_reply_becomes_text_then_its_tool_call_then_the_result() -> None:
    """The order is the timeline, and the timeline is read by a person.

    Text a model writes before asking for a tool explains the call it is about to make.
    Emitted after the call — or after the result — the same sentence reads as a comment
    on an answer that had not arrived when it was written.
    """
    runtime = runtime_for(calls_tool(), AIMessage(content="Delivered on the 3rd."))

    events = await collect(runtime)

    assert [event.type for event in events] == [
        StepType.TEXT,
        StepType.TOOL_CALL,
        StepType.TOOL_RESULT,
        StepType.TEXT,
    ]


async def test_a_tool_call_carries_the_name_arguments_and_id() -> None:
    """The id is what pairs a call with its result; without it a parallel turn is a heap."""
    runtime = runtime_for(calls_tool(), AIMessage(content="Delivered."))

    events = await collect(runtime)
    call = next(event for event in events if event.type == StepType.TOOL_CALL)
    result = next(event for event in events if event.type == StepType.TOOL_RESULT)

    assert call.payload["tool_name"] == "get_order"
    assert call.payload["input"] == {"id": "42"}
    assert call.payload["tool_use_id"] == "call-1"
    assert result.payload["tool_use_id"] == call.payload["tool_use_id"]


async def test_usage_is_reported_once_per_model_reply() -> None:
    """A reply is billed once, however many events it turns into.

    Copying the reply's usage onto its text event and both of its calls would report
    three times what the provider charged, and the run's total is what an operator reads
    as cost.
    """
    runtime = runtime_for(
        calls_two_tools(text="Two orders, then."), AIMessage(content="Both fine.")
    )

    events = await collect(runtime)

    assert sum(event.usage.input_tokens for event in events) == 100
    assert sum(event.usage.output_tokens for event in events) == 20
    assert sum(event.usage.cache_read_tokens for event in events) == 30
    assert events[0].type is StepType.TEXT
    assert events[0].usage.input_tokens == 100


async def test_usage_rides_on_the_first_call_when_the_reply_has_no_text() -> None:
    """A model that asks for tools without commenting still spent the tokens."""
    runtime = runtime_for(calls_two_tools(), AIMessage(content="Both fine."))

    events = await collect(runtime)
    calls = [event for event in events if event.type == StepType.TOOL_CALL]

    assert calls[0].usage.input_tokens == 100
    assert calls[1].usage.input_tokens == 0


async def test_events_carry_the_iteration_that_produced_them() -> None:
    """The iteration is what makes a step history legible as a loop.

    A tool result belongs to the iteration whose call asked for it, not to the one that
    reads it: the tools node reports no counter of its own, and defaulting it to the next
    model pass would file every result under the wrong turn.
    """
    runtime = runtime_for(calls_tool(), AIMessage(content="Delivered on the 3rd."))

    events = await collect(runtime)

    assert [event.iteration for event in events] == [1, 1, 1, 2]


async def test_final_output_is_the_last_text_the_model_produced() -> None:
    runtime = runtime_for(AIMessage(content="Your order was delivered."))

    await collect(runtime)

    assert runtime.final_output == "Your order was delivered."


async def test_final_output_does_not_survive_into_the_next_run() -> None:
    """A runtime is reusable, and a stale answer is worse than no answer.

    The second run's model says nothing at all. Reporting the first run's sentence as its
    output would attribute a plausible answer to a run that never produced one.
    """
    runtime = runtime_for(AIMessage(content="Your order was delivered."), AIMessage(content=""))

    await collect(runtime)
    assert runtime.final_output == "Your order was delivered."

    await collect(runtime)
    assert runtime.final_output == ""


async def test_the_run_id_reaches_the_dispatcher_through_the_graph() -> None:
    """The whole point of the threading, asserted where it lands.

    Every seam below this one has its own test, but none of them says the id an executor
    receives is the id the executor's *caller* was given. This is the only place both
    ends are visible at once.
    """
    dispatcher = StubDispatcher()
    runtime = runtime_for(calls_tool(), AIMessage(content="Delivered."), dispatcher=dispatcher)

    await collect(runtime, run_id="run-abc")

    assert [context.run_id for context in dispatcher.contexts] == ["run-abc"]


async def test_a_second_run_does_not_reuse_the_first_run_s_id() -> None:
    """A runtime outlives one run, and the id is per run.

    Held on the instance instead of taken per call, this would be the failure that costs
    the most and shows the least: a ``transform`` in the second run resolving
    ``source_step`` against the first run's steps, returning data that looks entirely
    plausible. The same hazard as the stale ``final_output`` above, one layer deeper.
    """
    dispatcher = StubDispatcher()
    # Four scripted replies, two per run. ``FakeChatModel`` repeats its last reply once the
    # script runs out, so a two-reply script would have the second run answering straight
    # away — and a test that never reaches a tool cannot say which id a tool was given.
    runtime = runtime_for(
        calls_tool(),
        AIMessage(content="Delivered."),
        calls_tool(),
        AIMessage(content="Delivered again."),
        dispatcher=dispatcher,
    )

    await collect(runtime, run_id="run-first")
    await collect(runtime, run_id="run-second")

    assert [context.run_id for context in dispatcher.contexts] == ["run-first", "run-second"]


async def test_a_tool_that_reported_failure_is_recorded_as_an_error() -> None:
    """Failure reaches this adapter as text, never as a status.

    ``graph.tools`` promises the model a readable string instead of an exception, so a
    dispatcher's failure arrives ``ERROR_PREFIX``-tagged on a ``ToolMessage`` whose status
    is ``success``. Trusting the status alone files every failed call in the run's history
    as a call that worked.
    """
    dispatcher = StubDispatcher(content="the order service is unavailable", is_error=True)
    runtime = runtime_for(
        calls_tool(), AIMessage(content="I could not reach it."), dispatcher=dispatcher
    )

    events = await collect(runtime)
    result = next(event for event in events if event.type == StepType.TOOL_RESULT)

    assert result.payload["is_error"] is True
    assert result.payload["content"] == ERROR_PREFIX + "the order service is unavailable"


async def test_a_tool_that_worked_is_not_recorded_as_an_error() -> None:
    """The other half of the same claim: the marker has to distinguish something."""
    runtime = runtime_for(calls_tool(), AIMessage(content="Delivered."))

    events = await collect(runtime)
    result = next(event for event in events if event.type == StepType.TOOL_RESULT)

    assert result.payload["is_error"] is False
    assert result.payload["content"] == "delivered on the 3rd"


async def test_a_call_to_a_tool_that_does_not_exist_is_recorded_as_an_error() -> None:
    """The second way a call fails, and the only one that does carry a status.

    Nothing this repository wrote runs here: the model named a tool the graph never
    registered, so ``ToolNode`` refuses the call itself and stamps the refusal
    ``status="error"``. The text carries no prefix, which is why reading the prefix alone
    is not enough either.
    """
    runtime = runtime_for(calls_tool(name="no_such_tool"), AIMessage(content="Never mind."))

    events = await collect(runtime)
    result = next(event for event in events if event.type == StepType.TOOL_RESULT)

    assert result.payload["is_error"] is True
    assert not result.payload["content"].startswith(ERROR_PREFIX)
    assert "no_such_tool" in result.payload["content"]


# --- The retrieval step ------------------------------------------------------------


class StubSearcher:
    def __init__(self, hits: list[dict[str, Any]] | None = None) -> None:
        self._hits = (
            hits
            if hits is not None
            else [{"document": "runbook.md", "score": 0.81, "excerpt": "Restart the worker."}]
        )

    async def search_as_json(self, bases: list[Any], query: str) -> str:
        return json.dumps({"query": query, "hits": self._hits})


def reading_agent() -> Agent:
    agent = make_agent()
    return agent.model_copy(
        update={
            "knowledge_bases": [
                KnowledgeBaseRef(
                    id="kb-1",
                    name="runbooks",
                    description="Operational runbooks.",
                    embedding_provider="fastembed",
                    embedding_model="a-model",
                    embedding_dim=384,
                )
            ]
        }
    )


def searches(query: str = "restart") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": SEARCH_TOOL_NAME,
                "args": {"query": query},
                "id": "call-1",
                "type": "tool_call",
            }
        ],
        usage_metadata=USAGE,
    )


async def test_a_search_result_becomes_a_retrieval_step_rather_than_a_tool_result() -> None:
    """§4.6 gives retrieval its own step type, and the timeline reads it differently.

    A ``ToolMessage`` carries ``tool_call_id`` and **not** the name of the tool that produced
    it, so recognising one means remembering the id→name pairs from the reply that asked —
    which is why this cannot be decided by looking at the result alone.
    """
    runtime = LangGraphRuntime(
        chat_model=FakeChatModel(responses=[searches(), AIMessage(content="Restart it.")]),
        dispatcher=StubDispatcher(),
        searcher=StubSearcher(),
    )

    events = await collect(runtime, agent=reading_agent())
    types = [event.type for event in events]

    assert StepType.RETRIEVAL in types
    assert StepType.TOOL_RESULT not in types


async def test_the_retrieval_payload_is_the_query_and_its_hits() -> None:
    """Parsed rather than rebuilt: the step an operator reads is the text the model got."""
    runtime = LangGraphRuntime(
        chat_model=FakeChatModel(responses=[searches("how do I restart"), AIMessage(content="ok")]),
        dispatcher=StubDispatcher(),
        searcher=StubSearcher(),
    )

    events = await collect(runtime, agent=reading_agent())
    retrieval = next(event for event in events if event.type == StepType.RETRIEVAL)

    assert retrieval.payload == {
        "query": "how do I restart",
        "hits": [{"document": "runbook.md", "score": 0.81, "excerpt": "Restart the worker."}],
    }


async def test_the_call_that_asked_for_the_search_is_still_recorded() -> None:
    """Deliberate, and it is about the tokens rather than about the timeline.

    Usage rides on the first event a reply produces. A model that searches without writing
    any text produces its ``tool_call`` first — suppressing it to keep the timeline tidy
    would drop that iteration's tokens from the run's total, and nothing would report a
    number that is merely too low.
    """
    runtime = LangGraphRuntime(
        chat_model=FakeChatModel(responses=[searches(), AIMessage(content="ok")]),
        dispatcher=StubDispatcher(),
        searcher=StubSearcher(),
    )

    events = await collect(runtime, agent=reading_agent())
    call = next(event for event in events if event.type == StepType.TOOL_CALL)

    assert call.payload["tool_name"] == SEARCH_TOOL_NAME
    assert call.usage.input_tokens == USAGE["input_tokens"]


async def test_an_ordinary_tool_in_the_same_run_is_still_a_tool_result() -> None:
    """The id→name map has to select, not blanket.

    Both messages come back the same way; only the one whose call named the search tool is a
    retrieval. A translator that keyed off "the last call" would reclassify whichever result
    happened to arrive next.
    """
    runtime = LangGraphRuntime(
        chat_model=FakeChatModel(
            responses=[
                AIMessage(
                    content="",
                    tool_calls=[
                        {
                            "name": SEARCH_TOOL_NAME,
                            "args": {"query": "restart"},
                            "id": "call-1",
                            "type": "tool_call",
                        },
                        {
                            "name": "get_order",
                            "args": {"id": "42"},
                            "id": "call-2",
                            "type": "tool_call",
                        },
                    ],
                    usage_metadata=USAGE,
                ),
                AIMessage(content="ok"),
            ]
        ),
        dispatcher=StubDispatcher(),
        searcher=StubSearcher(),
    )

    events = await collect(runtime, agent=reading_agent())
    types = [event.type for event in events]

    assert types.count(StepType.RETRIEVAL) == 1
    assert types.count(StepType.TOOL_RESULT) == 1


async def test_a_search_that_answered_nothing_is_still_a_retrieval() -> None:
    """An empty result is an answer, and the operator needs to see that the agent looked."""
    runtime = LangGraphRuntime(
        chat_model=FakeChatModel(responses=[searches(), AIMessage(content="I don't know.")]),
        dispatcher=StubDispatcher(),
        searcher=StubSearcher(hits=[]),
    )

    events = await collect(runtime, agent=reading_agent())
    retrieval = next(event for event in events if event.type == StepType.RETRIEVAL)

    assert retrieval.payload["hits"] == []


async def test_a_search_that_failed_is_reported_as_a_tool_result_not_an_empty_retrieval() -> None:
    """A retrieval with no hits says "the base has nothing"; a failure says something else.

    Recording a broken search as an empty retrieval would tell the operator their documents
    do not cover the question, when what happened is that the embedding provider refused.
    """

    class BrokenSearcher:
        async def search_as_json(self, bases: list[Any], query: str) -> str:
            raise RuntimeError("the embedding provider refused the request")

    runtime = LangGraphRuntime(
        chat_model=FakeChatModel(responses=[searches(), AIMessage(content="I could not look.")]),
        dispatcher=StubDispatcher(),
        searcher=BrokenSearcher(),
    )

    events = await collect(runtime, agent=reading_agent())
    result = next(event for event in events if event.type == StepType.TOOL_RESULT)

    assert result.payload["is_error"] is True
    assert not any(event.type == StepType.RETRIEVAL for event in events)


async def test_no_langgraph_type_crosses_the_boundary() -> None:
    """Invariant I2, stated about the payload rather than about the event.

    Checking the event's own class catches nothing that matters: the payload is what gets
    published to Redis, streamed over SSE and written to the run's steps, and a library
    object in there — a ``TextAccessor``, a message, a ``ToolCall`` — fails at whichever
    of those it reaches first. ``json.dumps`` is the property the rest of Phase 1 leans
    on; the type walk is what keeps a ``str`` subclass from passing it.
    """
    dispatcher = StubDispatcher(content="the order service is unavailable", is_error=True)
    runtime = runtime_for(
        calls_two_tools(text="Two, then."),
        AIMessage(content="Both failed."),
        dispatcher=dispatcher,
    )

    events = await collect(runtime)

    assert len(events) > 1
    for event in events:
        assert type(event).__module__.startswith("enxame.domain")
        assert_builtin(event.payload)
        json.dumps(event.payload)


def assert_builtin(value: object) -> None:
    """Every value in a payload, at every depth, is a plain Python object."""
    assert type(value).__module__ == "builtins", f"{type(value)!r} escaped into a payload"
    if isinstance(value, dict):
        for key, item in value.items():
            assert_builtin(key)
            assert_builtin(item)
    elif isinstance(value, list | tuple):
        for item in value:
            assert_builtin(item)


async def test_translating_a_run_raises_no_deprecation_warnings() -> None:
    """Reading a message's text through the shim that answers to a call is deprecated.

    It costs a warning per message and works until the shim goes, which is the sort of
    thing that is only ever noticed once it has stopped working.
    """
    runtime = runtime_for(calls_tool(), AIMessage(content="Delivered."))

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        await collect(runtime)

    assert [str(warning.message) for warning in caught if _deprecation(warning)] == []


def _deprecation(warning: warnings.WarningMessage) -> bool:
    return issubclass(warning.category, DeprecationWarning | PendingDeprecationWarning)

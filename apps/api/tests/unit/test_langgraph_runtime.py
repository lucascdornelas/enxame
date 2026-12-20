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

from langchain_core.messages import AIMessage, HumanMessage

from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import Agent, KnowledgeBaseRef, Subagent
from enxame.graph.delegate_tool import EXHAUSTION_NOTE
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


async def test_retrieval_payload_preserves_promoted_source_run_id() -> None:
    """When a retrieval hit originated from a promoted case, the timeline event keeps source_run_id."""
    promoted_run_id = "0192f0c0-1234-7000-8000-000000000001"
    runtime = LangGraphRuntime(
        chat_model=FakeChatModel(
            responses=[searches("how do I reset config"), AIMessage(content="ok")]
        ),
        dispatcher=StubDispatcher(),
        searcher=StubSearcher(
            hits=[
                {
                    "document": "Case 123.md",
                    "score": 0.93,
                    "excerpt": "Config reset instructions.",
                    "source_run_id": promoted_run_id,
                }
            ]
        ),
    )

    events = await collect(runtime, agent=reading_agent())
    retrieval = next(event for event in events if event.type == StepType.RETRIEVAL)

    assert retrieval.payload == {
        "query": "how do I reset config",
        "hits": [
            {
                "document": "Case 123.md",
                "score": 0.93,
                "excerpt": "Config reset instructions.",
                "source_run_id": promoted_run_id,
            }
        ],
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


# --- Delegation, which is a second traversal of the same runtime ---------------------


def a_subagent(alias: str = "clima", model: str = "claude-haiku-4-5") -> Subagent:
    """A subagent on a model the coordinator does not use.

    Deliberate in every test below, not only in the one about pricing: the two figures are
    only ever seen to differ when the models do, and a fixture that shared one model would let
    ``event.model or agent.model`` be wrong in either direction without a test noticing.
    """
    return Subagent(
        alias=alias,
        task_hint="Questions about the weather.",
        agent=Agent(
            id="0192f0c0-0000-7000-8000-0000000000a1",
            name="meteorologista",
            objective="Answer about the weather.",
            provider="anthropic",
            model=model,
        ),
    )


def coordinator(*subagents: Subagent) -> Agent:
    return make_agent(with_tool=False).model_copy(
        update={"subagents": list(subagents) or [a_subagent()]}
    )


def delegates(alias: str = "clima", task: str = "weather in Belo Horizonte") -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {
                "name": f"delegate_to_{alias}",
                "args": {"task": task},
                "id": f"call-{alias}",
                "type": "tool_call",
            }
        ],
        usage_metadata=USAGE,
    )


def delegating_runtime(*responses: AIMessage) -> LangGraphRuntime:
    """One scripted model for both graphs, which is what the sequence below relies on.

    ``FakeChatModel`` answers in order across every graph it is bound to, so the script reads
    as the run does: what the coordinator says, what the subagent says, what the coordinator
    says next.
    """
    return LangGraphRuntime(
        chat_model=FakeChatModel(responses=list(responses)), dispatcher=StubDispatcher()
    )


def a_delegated_run() -> LangGraphRuntime:
    return delegating_runtime(
        delegates(),
        AIMessage(content="It is 22 degrees and clear.", usage_metadata=USAGE),
        AIMessage(content="Take a light jacket.", usage_metadata=USAGE),
    )


async def test_a_delegation_is_its_own_step_rather_than_a_tool_call() -> None:
    """§4.6 gives delegation two step types, and a timeline reads them differently: a
    ``tool_call`` is something the agent did, a ``delegation`` is work it handed away."""
    events = await collect(a_delegated_run(), agent=coordinator())

    assert [event.type for event in events] == [
        StepType.DELEGATION,
        StepType.TEXT,
        StepType.DELEGATION_RESULT,
        StepType.TEXT,
    ]


async def test_the_delegation_names_the_alias_the_agent_and_the_task() -> None:
    """The task especially: it is the only record of what the subagent was actually asked,
    and the subagent's own steps never repeat it."""
    events = await collect(a_delegated_run(), agent=coordinator())
    delegation = next(event for event in events if event.type == StepType.DELEGATION)

    assert delegation.payload["alias"] == "clima"
    assert delegation.payload["subagent_id"] == "0192f0c0-0000-7000-8000-0000000000a1"
    assert delegation.payload["task"] == "weather in Belo Horizonte"


async def test_the_subagent_s_steps_come_out_between_the_delegation_and_its_result() -> None:
    """Where they happened, and where they will be read: the result is the block's summary,
    so a step arriving after it would be a step outside the block it belongs to."""
    events = await collect(a_delegated_run(), agent=coordinator())
    inner = next(event for event in events if event.type == StepType.TEXT)

    assert inner.payload["text"] == "It is 22 degrees and clear."
    assert events.index(inner) == 1


async def test_the_subagent_s_steps_point_back_at_the_delegation_that_caused_them() -> None:
    """D1's correlator, and the whole basis of the nesting: ``parent_ref`` is the call id the
    coordinator's own delegation step carries, which is what the executor turns into a
    ``parent_step_id`` once the parent row has one."""
    events = await collect(a_delegated_run(), agent=coordinator())
    delegation, inner = events[0], events[1]

    assert inner.parent_ref == delegation.payload["tool_use_id"] == "call-clima"


async def test_the_coordinator_s_own_steps_belong_to_nobody() -> None:
    """The other half: a ``parent_ref`` on every step would nest the run under itself."""
    events = await collect(a_delegated_run(), agent=coordinator())

    assert [event.parent_ref for event in events] == [None, "call-clima", None, None]


async def test_a_subagent_s_tokens_are_priced_at_the_subagent_s_model() -> None:
    """D9, and it is a number nobody would ever check by hand.

    ``model`` on the event is what the executor prices with; without it a subagent on a
    cheaper model has its tokens billed at the coordinator's rate, and the monthly ceiling
    §5.5 defends is fed a figure that was never charged.
    """
    events = await collect(a_delegated_run(), agent=coordinator())

    assert [event.model for event in events] == [None, "claude-haiku-4-5", None, None]


async def test_the_result_carries_the_answer_the_step_count_and_the_cost() -> None:
    """The three things a collapsed block cannot recover from the steps it is hiding."""
    events = await collect(a_delegated_run(), agent=coordinator())
    result = next(event for event in events if event.type == StepType.DELEGATION_RESULT)

    assert result.payload["alias"] == "clima"
    assert result.payload["output"] == "It is 22 degrees and clear."
    assert result.payload["steps"] == 1
    # The call id pairs this with the delegation it answers, which is the only thing that
    # tells two delegations to one alias apart — and it is how the timeline finds the cost to
    # label the collapsed block with.
    assert result.payload["tool_use_id"] == "call-clima"
    # One reply of the subagent's, priced at ``claude-haiku-4-5``: 100 input tokens, 20 output
    # and 30 read from cache. At the coordinator's model the same reply is 0.0335 — which is
    # the error D9 exists to prevent, and the reason the figure is written out rather than
    # recomputed here from the table the code already read.
    assert result.payload["cost_cents"] == 0.0203


async def test_the_delegation_itself_reports_no_tokens_twice() -> None:
    """The usage of the subagent's reply is on the subagent's step. Repeated on the result,
    every delegation would be billed twice — and the total would still look plausible."""
    events = await collect(a_delegated_run(), agent=coordinator())
    result = next(event for event in events if event.type == StepType.DELEGATION_RESULT)

    assert result.usage == Usage()
    assert events[1].usage.input_tokens == USAGE["input_tokens"]


async def test_the_coordinator_s_answer_is_not_the_subagent_s() -> None:
    """The failure ``_Translation`` exists to prevent, and the one that would look right: the
    subagent's sentence is a plausible answer to the run, and it is not the run's."""
    runtime = a_delegated_run()

    await collect(runtime, agent=coordinator())

    assert runtime.final_output == "Take a light jacket."


async def test_two_delegations_in_one_reply_keep_their_steps_apart() -> None:
    """Which is why the correlator is the call id rather than the alias or the last
    delegation: ``ToolNode`` runs both calls at once and the results come back separately."""
    runtime = delegating_runtime(
        AIMessage(
            content="",
            tool_calls=[
                {
                    "name": "delegate_to_clima",
                    "args": {"task": "weather"},
                    "id": "call-clima",
                    "type": "tool_call",
                },
                {
                    "name": "delegate_to_fatura",
                    "args": {"task": "the invoice"},
                    "id": "call-fatura",
                    "type": "tool_call",
                },
            ],
            usage_metadata=USAGE,
        ),
        AIMessage(content="First subagent.", usage_metadata=USAGE),
        AIMessage(content="Second subagent.", usage_metadata=USAGE),
        AIMessage(content="Both done.", usage_metadata=USAGE),
    )

    events = await collect(runtime, agent=coordinator(a_subagent(), a_subagent(alias="fatura")))
    nested = [event for event in events if event.parent_ref is not None]

    assert sorted(event.parent_ref or "" for event in nested) == ["call-clima", "call-fatura"]
    results = [event for event in events if event.type == StepType.DELEGATION_RESULT]
    assert [result.payload["steps"] for result in results] == [1, 1]


async def test_a_subagent_that_ran_out_of_iterations_does_not_end_the_run() -> None:
    """D8. The ceiling belongs to the subagent, and the coordinator is entitled to carry on
    with what came back — ``IterationLimitExceeded`` let out of the tool would end the
    coordinator's run as ``exhausted`` over somebody else's limit."""
    runtime = delegating_runtime(
        delegates(),
        # The subagent keeps asking for a tool, so it trips its own ceiling of one.
        AIMessage(
            content="Half of it.",
            tool_calls=[
                {"name": "get_order", "args": {"id": "1"}, "id": "inner", "type": "tool_call"}
            ],
            usage_metadata=USAGE,
        ),
        AIMessage(content="I will work with that.", usage_metadata=USAGE),
    )
    short = a_subagent()
    short.agent = short.agent.model_copy(update={"max_iterations": 1, "tools": make_agent().tools})

    events = await collect(runtime, agent=coordinator(short))
    result = next(event for event in events if event.type == StepType.DELEGATION_RESULT)

    assert result.payload["output"].startswith("Half of it.")
    assert EXHAUSTION_NOTE in result.payload["output"]
    assert runtime.final_output == "I will work with that."


async def test_a_subagent_that_ran_out_still_contributes_the_steps_it_took() -> None:
    """They happened and they were paid for. A run whose cost includes them but whose
    timeline does not is a bill with nothing behind it."""
    runtime = delegating_runtime(
        delegates(),
        AIMessage(
            content="Half of it.",
            tool_calls=[
                {"name": "get_order", "args": {"id": "1"}, "id": "inner", "type": "tool_call"}
            ],
            usage_metadata=USAGE,
        ),
        AIMessage(content="I will work with that.", usage_metadata=USAGE),
    )
    short = a_subagent()
    short.agent = short.agent.model_copy(update={"max_iterations": 1, "tools": make_agent().tools})

    events = await collect(runtime, agent=coordinator(short))
    nested = [event for event in events if event.parent_ref == "call-clima"]

    assert [event.type for event in nested] == [
        StepType.TEXT,
        StepType.TOOL_CALL,
        StepType.TOOL_RESULT,
    ]


async def test_a_delegation_that_failed_outright_is_a_tool_result() -> None:
    """For the reason a failed search is one: a delegation that could not run did not answer,
    and a ``delegation_result`` holding an error message reads as a subagent's opinion."""

    class BrokenRuntime(LangGraphRuntime):
        async def run_subagent(self, subagent: Subagent, task: str, *, tool_call_id: str) -> str:
            raise RuntimeError("the provider refused")

    runtime = BrokenRuntime(
        chat_model=FakeChatModel(responses=[delegates(), AIMessage(content="I will do it.")]),
        dispatcher=StubDispatcher(),
    )

    events = await collect(runtime, agent=coordinator())
    result = next(event for event in events if event.type == StepType.TOOL_RESULT)

    assert result.payload["is_error"] is True
    assert "the provider refused" in result.payload["content"]
    assert not any(event.type == StepType.DELEGATION_RESULT for event in events)


async def test_a_run_does_not_carry_the_previous_run_s_delegations() -> None:
    """The buffer is per run for the reason everything else here is: a map that grew for the
    life of the process is a leak whose only symptom is memory.

    Two runs delegating under the same call id, which is the case that would go wrong: the
    ids a provider hands out are unique per reply, not per process, and a buffer that kept
    the first run's steps would file them under the second run's delegation as well.
    """
    runtime = delegating_runtime(
        delegates(),
        AIMessage(content="First run's subagent.", usage_metadata=USAGE),
        AIMessage(content="First run done.", usage_metadata=USAGE),
        delegates(),
        AIMessage(content="Second run's subagent.", usage_metadata=USAGE),
        AIMessage(content="Second run done.", usage_metadata=USAGE),
    )

    await collect(runtime, agent=coordinator())
    second = await collect(runtime, agent=coordinator())
    result = next(event for event in second if event.type == StepType.DELEGATION_RESULT)

    assert result.payload["steps"] == 1
    assert result.payload["output"] == "Second run's subagent."


async def test_stream_with_initial_conversation_messages_passes_history_to_model() -> None:
    model = FakeChatModel(responses=[AIMessage(content="Your name is Lucas.")])
    runtime = LangGraphRuntime(chat_model=model, dispatcher=StubDispatcher())
    agent = make_agent()

    history = [
        HumanMessage(content="My name is Lucas."),
        AIMessage(content="Hello Lucas, how can I help?"),
        HumanMessage(content="What is my name?"),
    ]

    events: list[AgentEvent] = []
    async for event in runtime.stream(agent, "What is my name?", "run-1", messages=history):
        events.append(event)

    assert runtime.final_output == "Your name is Lucas."
    assert len(model.calls) == 1
    sent_messages = model.calls[0]
    # Leading system message, followed by the 3 history messages
    assert len(sent_messages) == 4
    assert sent_messages[1].content == "My name is Lucas."
    assert sent_messages[2].content == "Hello Lucas, how can I help?"
    assert sent_messages[3].content == "What is my name?"

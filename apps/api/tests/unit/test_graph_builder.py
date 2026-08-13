"""Tests for the compiled agent graph.

Nothing here reaches a provider. The chat model is a scripted double and the dispatcher
is a stub, so what is under test is the topology: whether the router sends a reply with
tool calls to the tools node, whether results come back to the model, and whether the
run stops for the reason the operator configured.

The assertions on the dispatcher's ``calls`` are deliberate. "The graph produced an
answer" is true of almost any wiring; "this tool ran with these arguments" is only true
of the right one.
"""

from __future__ import annotations

from typing import Any

import pytest
from langchain_core.messages import AIMessage, HumanMessage
from langgraph.errors import GraphRecursionError

from enxame.adapters.http_tool import ExecutionResult
from enxame.domain.models import Agent, Tool, ToolKind
from enxame.domain.protocols import ToolContext
from enxame.graph.builder import IterationLimitExceeded, build_graph
from enxame.graph.tools import ERROR_PREFIX
from tests.fakes import FakeChatModel

CONTEXT = ToolContext(run_id="0192f0c0-0000-7000-8000-0000000000fe")

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"id": {"type": "string"}},
    "required": ["id"],
}


class StubDispatcher:
    """A dispatcher that records every call and answers with a fixed result."""

    def __init__(self, content: str = "delivered on the 3rd", is_error: bool = False) -> None:
        self.content = content
        self.is_error = is_error
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.contexts: list[ToolContext] = []

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        self.calls.append((tool.name, payload))
        self.contexts.append(context)
        return ExecutionResult(content=self.content, is_error=self.is_error, status_code=200)


def make_agent(with_tool: bool = True, max_iterations: int = 15) -> Agent:
    tools = []
    if with_tool:
        tools.append(
            Tool(
                id="0192f0c0-0000-7000-8000-000000000040",
                kind=ToolKind.HTTP,
                name="get_order",
                description="Looks up an order.",
                input_schema=SCHEMA,
                config={"method": "GET", "url_template": "https://api.x.com/o/{id}"},
            )
        )
    return Agent(
        id="0192f0c0-0000-7000-8000-000000000041",
        name="support",
        objective="You help customers with their orders.",
        max_iterations=max_iterations,
        tools=tools,
    )


def tool_call_message(call_id: str = "call-1", args: dict[str, Any] | None = None) -> AIMessage:
    return AIMessage(
        content="",
        tool_calls=[
            {"name": "get_order", "args": args or {"id": "42"}, "id": call_id, "type": "tool_call"}
        ],
    )


async def run(graph: Any, text: str = "where is my order 42?") -> dict[str, Any]:
    return await graph.ainvoke({"messages": [HumanMessage(content=text)], "iteration": 0})


async def test_an_agent_without_tools_answers_directly() -> None:
    """One pass through the model and out; there is no tools node to route to."""
    model = FakeChatModel(responses=[AIMessage(content="Your order was delivered.")])
    graph = build_graph(make_agent(with_tool=False), model, StubDispatcher(), CONTEXT)

    state = await run(graph)

    assert state["messages"][-1].content == "Your order was delivered."
    assert state["iteration"] == 1


async def test_a_tool_call_is_executed_and_the_model_answers_from_its_result() -> None:
    """The full loop: model asks, tool runs, result returns, model concludes.

    Two iterations, not one — the count is what the iteration ceiling is measured
    against, so a loop that ran without advancing it would run unbounded.
    """
    model = FakeChatModel(
        responses=[tool_call_message(), AIMessage(content="Delivered on the 3rd.")]
    )
    dispatcher = StubDispatcher()
    graph = build_graph(make_agent(), model, dispatcher, CONTEXT)

    state = await run(graph)

    assert dispatcher.calls == [("get_order", {"id": "42"})]
    assert state["messages"][-1].content == "Delivered on the 3rd."
    assert state["iteration"] == 2


async def test_every_tool_call_in_one_reply_is_executed() -> None:
    """A model may ask for several tools at once, and all of them owe it an answer.

    Running only the first would leave a tool call without its result — a shape most
    providers reject outright on the next request.
    """
    parallel = AIMessage(
        content="",
        tool_calls=[
            {"name": "get_order", "args": {"id": "1"}, "id": "c1", "type": "tool_call"},
            {"name": "get_order", "args": {"id": "2"}, "id": "c2", "type": "tool_call"},
        ],
    )
    model = FakeChatModel(responses=[parallel, AIMessage(content="Both were delivered.")])
    dispatcher = StubDispatcher()
    graph = build_graph(make_agent(), model, dispatcher, CONTEXT)

    await run(graph)

    assert dispatcher.calls == [("get_order", {"id": "1"}), ("get_order", {"id": "2"})]


async def test_a_failed_tool_reaches_the_model_marked_as_a_failure() -> None:
    """A tool that fails is a turn in the conversation, not the end of the run.

    The marker matters as much as the text: it is the only thing separating "the API is
    down" from an answer once the string reaches the model, and without it the model
    would report the failure to the user as a fact about their order.
    """
    model = FakeChatModel(
        responses=[tool_call_message(), AIMessage(content="I could not reach the order system.")]
    )
    dispatcher = StubDispatcher(content="service unavailable", is_error=True)
    graph = build_graph(make_agent(), model, dispatcher, CONTEXT)

    state = await run(graph)

    tool_messages = [message for message in state["messages"] if message.type == "tool"]
    assert tool_messages[0].content.startswith(ERROR_PREFIX)
    assert "service unavailable" in tool_messages[0].content
    assert state["messages"][-1].content == "I could not reach the order system."


async def test_the_system_prompt_leads_every_call_not_only_the_first() -> None:
    """The prompt is the agent's whole definition and it is not carried in the state.

    Sending it once would leave every call after the first — which is every call that
    reads a tool result — driven by an agent with no objective and no guidance.
    """
    model = FakeChatModel(responses=[tool_call_message(), AIMessage(content="Done.")])
    graph = build_graph(make_agent(), model, StubDispatcher(), CONTEXT)

    await run(graph)

    assert len(model.calls) == 2
    for messages in model.calls:
        assert messages[0].type == "system"
        assert "orders" in messages[0].content


async def test_the_tools_are_bound_to_the_model() -> None:
    """An unbound tool is invisible: the model cannot call what it was never offered."""
    model = FakeChatModel(responses=[AIMessage(content="Done.")])
    graph = build_graph(make_agent(), model, StubDispatcher(), CONTEXT)

    await run(graph)

    assert [tool.name for tool in model.bound_tools] == ["get_order"]


async def test_a_model_that_only_asks_for_tools_hits_the_iteration_ceiling() -> None:
    """The ceiling is the only thing standing between a looping model and a bill.

    The scripted reply never stops asking for the tool, so the run ends because the
    agent's ``max_iterations`` says so or it does not end at all. Three model calls and
    not two: the ceiling is how many iterations the agent gets, not the number it stops
    one short of.
    """
    model = FakeChatModel(responses=[tool_call_message()])
    graph = build_graph(make_agent(max_iterations=3), model, StubDispatcher(), CONTEXT)

    with pytest.raises(IterationLimitExceeded):
        await run(graph)

    assert len(model.calls) == 3


async def test_the_ceiling_still_fires_at_the_default_iteration_count() -> None:
    """Ours must be the error that ends a looping run, not the graph engine's.

    One iteration costs two supersteps, so a graph left on a stingy engine default
    stops partway through a default agent's fifteen iterations — and stops with a
    ``GraphRecursionError``, which names nothing anyone configured and which the run
    executor records as ``failed`` rather than ``exhausted``.
    """
    model = FakeChatModel(responses=[tool_call_message()])
    graph = build_graph(make_agent(), model, StubDispatcher(), CONTEXT)

    with pytest.raises(IterationLimitExceeded):
        await run(graph)


async def test_the_graph_stops_itself_when_the_counter_cannot_reach_the_ceiling() -> None:
    """The counter is the brake; the graph's own bound is the backstop behind it.

    Starting the count far below zero stands in for a counter that fails to advance.
    The engine's default bound is five figures, so without one sized from
    ``max_iterations`` such a run would make thousands of model calls — and, in
    production, thousands of paid ones — before anything stopped it.
    """
    model = FakeChatModel(responses=[tool_call_message()])
    graph = build_graph(make_agent(max_iterations=3), model, StubDispatcher(), CONTEXT)

    with pytest.raises(GraphRecursionError):
        await graph.ainvoke({"messages": [HumanMessage(content="hi")], "iteration": -100})

    assert len(model.calls) <= 5

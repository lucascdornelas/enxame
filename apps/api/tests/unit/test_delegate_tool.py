"""Tests for ``delegate_to_<alias>``: the tools a coordinator's subagents become.

Like ``search_knowledge_base``, these are assembled per run and never stored — there is
nothing an operator could configure about one that the link between the two agents does not
already say. What is worth pinning here is the same pair of things the knowledge tool pins:
the description, because it is the entire basis on which a model decides to delegate, and the
error contract, because a subagent that fails must not end the coordinator's run (D8).

The third thing, and the one specific to this tool: the model is never asked for the call id.
It is injected by the tools node, and it is what lets the runtime file a subagent's steps
under the delegation that caused them.
"""

from __future__ import annotations

import pytest
from langchain_core.messages import AIMessage, HumanMessage, ToolMessage

from enxame.domain.models import Agent, KnowledgeBaseRef, Subagent, Tool, ToolKind
from enxame.domain.protocols import ToolContext
from enxame.graph.builder import DelegationTooDeep, build_graph
from enxame.graph.delegate_tool import (
    EXHAUSTION_NOTE,
    build_delegate_tools,
    delegate_tool_name,
    partial_answer,
)
from enxame.graph.tools import ERROR_PREFIX
from tests.fakes import FakeChatModel

CONTEXT = ToolContext(run_id="0192f0c0-0000-7000-8000-0000000000fe")


def a_subagent(**overrides) -> Subagent:
    fields = {
        "alias": "clima",
        "task_hint": "Questions about the weather in a named city.",
        "agent": Agent(
            id="0192f0c0-0000-7000-8000-000000000001",
            name="meteorologista",
            objective="Answer about the weather.",
        ),
    }
    fields.update(overrides)
    return Subagent(**fields)


class StubRunner:
    """Records what it was asked to run; answers a fixed text."""

    def __init__(self, answer: str = "It is 22 degrees.") -> None:
        self.calls: list[tuple[str, str, str]] = []
        self._answer = answer

    async def run_subagent(self, subagent: Subagent, task: str, *, tool_call_id: str) -> str:
        self.calls.append((subagent.alias, task, tool_call_id))
        return self._answer


class BrokenRunner:
    def __init__(self, error: Exception) -> None:
        self._error = error

    async def run_subagent(self, subagent: Subagent, task: str, *, tool_call_id: str) -> str:
        raise self._error


def one_tool(subagent: Subagent, runner) -> object:
    (tool,) = build_delegate_tools([subagent], runner)
    return tool


def test_the_name_is_the_prefix_and_the_alias() -> None:
    """Written as a literal here for the same reason ``search_knowledge_base`` is: this string
    is what the model calls, what the runtime matches a result against to emit a ``delegation``
    step, and what no registered tool may be named."""
    tool = one_tool(a_subagent(), StubRunner())

    assert tool.name == "delegate_to_clima"
    assert delegate_tool_name("clima") == "delegate_to_clima"


def test_the_description_carries_the_hint_and_names_the_agent() -> None:
    """The hint does for a delegation what ``description`` does for a tool (§4.3).

    A hint missing from this text is a subagent the coordinator never hands anything to, and
    nothing about that failure looks like one: the coordinator simply answers by itself.
    """
    tool = one_tool(a_subagent(), StubRunner())

    assert "Questions about the weather in a named city." in tool.description
    assert "meteorologista" in tool.description


def test_the_description_says_the_subagent_sees_nothing_of_this_conversation() -> None:
    """Context isolation is the reason delegation exists (§3.5.4), and it is a rule the model
    has to know to write a usable task: a task that says "and that order" names nothing."""
    tool = one_tool(a_subagent(), StubRunner())

    assert "conversation" in tool.description


def test_the_model_is_asked_for_a_task_and_nothing_else() -> None:
    """The call id is in the schema the tool validates against, but not in the schema the
    provider is shown — it is injected by the tools node. Asking a model to invent it would be
    asking it to guess an identifier that already exists."""
    tool = one_tool(a_subagent(), StubRunner())

    assert set(tool.args_schema.model_fields) == {"task", "tool_call_id"}
    assert set(tool.tool_call_schema.model_fields) == {"task"}


def test_one_tool_per_subagent_and_none_for_an_agent_that_delegates_to_nobody() -> None:
    runner = StubRunner()

    tools = build_delegate_tools(
        [a_subagent(), a_subagent(alias="fatura", task_hint="Invoices.")], runner
    )

    assert [tool.name for tool in tools] == ["delegate_to_clima", "delegate_to_fatura"]
    assert build_delegate_tools([], runner) == []


async def test_calling_it_hands_the_task_to_the_runner() -> None:
    runner = StubRunner()
    tool = one_tool(a_subagent(), runner)

    answer = await tool.coroutine(task="weather in Belo Horizonte", tool_call_id="call-1")

    assert runner.calls == [("clima", "weather in Belo Horizonte", "call-1")]
    assert answer == "It is 22 degrees."


async def test_the_call_id_arrives_without_the_model_supplying_it() -> None:
    """Through the tool's own invocation path rather than the coroutine's, because injection
    is what that path does. This id is the correlator D1 rests on: it is how a subagent's steps
    find the delegation step they belong under, and it stays distinct when a coordinator
    delegates twice in one reply."""
    runner = StubRunner()
    tool = one_tool(a_subagent(), runner)

    message = await tool.ainvoke(
        {"name": tool.name, "args": {"task": "weather"}, "id": "call-7", "type": "tool_call"}
    )

    assert isinstance(message, ToolMessage)
    assert runner.calls == [("clima", "weather", "call-7")]


async def test_a_subagent_that_fails_answers_the_coordinator_instead_of_ending_the_run() -> None:
    """D8, and the promise ``graph.tools`` already makes for every registered tool: a failure
    crosses this boundary as text the model can read. Raised instead, it would take the
    coordinator's whole run down over one delegation it could have worked around."""
    tool = one_tool(a_subagent(), BrokenRunner(RuntimeError("the provider refused")))

    answer = await tool.coroutine(task="weather", tool_call_id="call-1")

    assert answer.startswith(ERROR_PREFIX)
    assert "clima" in answer
    assert "the provider refused" in answer


@pytest.mark.parametrize("text", ["", "   "])
def test_a_subagent_that_ran_out_of_iterations_with_nothing_to_show_says_so(text: str) -> None:
    assert partial_answer(text) == EXHAUSTION_NOTE


def test_a_subagent_that_ran_out_of_iterations_returns_what_it_had() -> None:
    """Not an error, and deliberately not ``ERROR_PREFIX``: the work is partial, not failed,
    and the coordinator is the one that decides what to do about it (§5.6). Marked as an error
    it would read as a call that produced nothing, and the text above the note would be
    discarded by a coordinator that had every reason to use it."""
    answer = partial_answer("I checked two of the three cities.")

    assert answer.startswith("I checked two of the three cities.")
    assert EXHAUSTION_NOTE in answer
    assert not answer.startswith(ERROR_PREFIX)


# --- Exposure, which is the graph's decision ---------------------------------------


def a_coordinator(subagents: list[Subagent], with_tool: bool = False) -> Agent:
    tools = []
    if with_tool:
        tools.append(
            Tool(
                id="0192f0c0-0000-7000-8000-000000000031",
                kind=ToolKind.HTTP,
                name="get_order",
                description="Looks up an order.",
                input_schema={"type": "object", "properties": {"id": {"type": "string"}}},
                config={"method": "GET", "url_template": "https://api.x.com/o/{id}"},
            )
        )
    return Agent(
        id="0192f0c0-0000-7000-8000-000000000099",
        name="coordenador",
        objective="Hand the work out.",
        tools=tools,
        subagents=subagents,
    )


class StubDispatcher:
    async def execute(self, tool, payload, context):  # pragma: no cover - never reached here
        raise AssertionError("no registered tool is called in these tests")


class StubSearcher:
    async def search_as_json(self, bases, query):  # pragma: no cover - never reached here
        raise AssertionError("no search happens in these tests")


def bound_tool_names(model: FakeChatModel) -> list[str]:
    return [tool.name for tool in model.bound_tools]


def test_a_coordinator_is_offered_one_tool_per_subagent() -> None:
    model = FakeChatModel(responses=[AIMessage(content="done")])

    build_graph(
        a_coordinator([a_subagent(), a_subagent(alias="fatura", task_hint="Invoices.")]),
        model,
        StubDispatcher(),
        CONTEXT,
        runner=StubRunner(),
    )

    assert bound_tool_names(model) == ["delegate_to_clima", "delegate_to_fatura"]


def test_an_agent_with_no_subagent_is_offered_no_delegation() -> None:
    model = FakeChatModel(responses=[AIMessage(content="done")])

    build_graph(a_coordinator([]), model, StubDispatcher(), CONTEXT, runner=StubRunner())

    assert bound_tool_names(model) == []


def test_the_delegations_come_after_the_registered_tools_and_the_search() -> None:
    """One order, fixed, for the reason the search's own position is fixed: the list is
    serialised into the prompt, and a set of tools that reshuffles between runs invalidates
    the provider's cache of a prefix that did not actually change."""
    model = FakeChatModel(responses=[AIMessage(content="done")])
    agent = a_coordinator([a_subagent()], with_tool=True)
    agent.knowledge_bases = [
        KnowledgeBaseRef(
            id="kb-1",
            name="runbooks",
            description="How each process is meant to go.",
            embedding_provider="fastembed",
            embedding_model="a-model",
            embedding_dim=384,
        )
    ]

    build_graph(
        agent, model, StubDispatcher(), CONTEXT, searcher=StubSearcher(), runner=StubRunner()
    )

    assert bound_tool_names(model) == ["get_order", "search_knowledge_base", "delegate_to_clima"]


def test_a_subagent_without_a_runner_is_not_offered_a_broken_tool() -> None:
    """The same rule the searcher gets, for the same reason: the runner is built by the
    worker's composition root, so anything else that compiles a graph has none. A bound tool
    that cannot run is a failed call in the middle of a run, over a dependency the model had
    no part in choosing."""
    model = FakeChatModel(responses=[AIMessage(content="done")])

    build_graph(a_coordinator([a_subagent()]), model, StubDispatcher(), CONTEXT)

    assert bound_tool_names(model) == []


def test_a_subagent_that_delegates_further_is_refused_here_too() -> None:
    """D4's second half. Registration refuses this, where an operator can still fix it — but a
    row written before the rule existed, or by hand, would otherwise compile into the
    combinatorial expansion of context and cost that §4.3 forbids (P4)."""
    deep = a_subagent(
        agent=Agent(
            id="0192f0c0-0000-7000-8000-000000000002",
            name="meio",
            objective="Delegate further.",
            subagents=[a_subagent(alias="folha")],
        )
    )
    model = FakeChatModel(responses=[AIMessage(content="done")])

    with pytest.raises(DelegationTooDeep) as raised:
        build_graph(a_coordinator([deep]), model, StubDispatcher(), CONTEXT, runner=StubRunner())

    assert "clima" in str(raised.value)


async def test_delegating_through_the_graph_reaches_the_runner() -> None:
    """End to end through the tools node: the model asks, the runner answers, and the call id
    the model never wrote arrives with it."""
    runner = StubRunner("It is 22 degrees.")
    model = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "delegate_to_clima",
                        "args": {"task": "weather in Belo Horizonte"},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="Take a coat."),
        ]
    )
    graph = build_graph(
        a_coordinator([a_subagent()]), model, StubDispatcher(), CONTEXT, runner=runner
    )

    await graph.ainvoke({"messages": [HumanMessage(content="what should I wear?")], "iteration": 0})

    assert runner.calls == [("clima", "weather in Belo Horizonte", "call-1")]

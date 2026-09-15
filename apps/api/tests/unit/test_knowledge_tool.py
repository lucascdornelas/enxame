"""Tests for ``search_knowledge_base``: the tool the platform builds rather than stores.

It is not a row in ``tools`` (§4.2). It exists for exactly as long as a graph does, is
assembled from the bases the agent holds, and is offered only when it holds one — an agent
with no base handed a search tool can only ever answer "nothing found", which the model reads
as a fact about the world rather than about the deployment.

What is worth pinning here is the description and the shape of the answer. The description is
the text the model reads when deciding whether to search at all, so a base whose own
description is missing from it is a base the agent will not think to consult.
"""

from __future__ import annotations

import json

from langchain_core.messages import AIMessage, HumanMessage

from enxame.domain.models import Agent, Hit, KnowledgeBaseRef, Tool, ToolKind
from enxame.domain.protocols import ToolContext
from enxame.graph.builder import build_graph
from enxame.graph.knowledge_tool import SEARCH_TOOL_NAME, build_knowledge_tool
from tests.fakes import FakeChatModel

CONTEXT = ToolContext(run_id="0192f0c0-0000-7000-8000-0000000000fd")


def a_base(**overrides) -> KnowledgeBaseRef:
    fields = {
        "id": "kb-1",
        "name": "runbooks",
        "description": "Operational runbooks: how each process is meant to go.",
        "embedding_provider": "fastembed",
        "embedding_model": "a-model",
        "embedding_dim": 384,
    }
    fields.update(overrides)
    return KnowledgeBaseRef(**fields)


class StubSearcher:
    """Records the bases and query it was asked about; answers a fixed ranking."""

    def __init__(self, hits: list[Hit] | None = None) -> None:
        self.calls: list[tuple[list[str], str]] = []
        self._hits = hits or []

    async def search_as_json(self, bases: list[KnowledgeBaseRef], query: str) -> str:
        self.calls.append(([base.id for base in bases], query))
        return json.dumps(
            {"query": query, "hits": [hit.model_dump() for hit in self._hits]}, ensure_ascii=False
        )


def test_the_tool_has_the_name_the_design_gives_it() -> None:
    """Written as a literal: the name is what the model calls and what the runtime matches
    a result against to emit a ``retrieval`` step."""
    tool = build_knowledge_tool([a_base()], StubSearcher())

    assert tool.name == "search_knowledge_base"
    assert SEARCH_TOOL_NAME == "search_knowledge_base"


def test_the_description_enumerates_the_bases_and_what_is_in_them() -> None:
    """This text is the whole decision procedure the model has.

    A base missing from it is a base the agent never thinks to consult — and nothing about
    that failure looks like a failure: the agent simply answers from its own knowledge.
    """
    tool = build_knowledge_tool(
        [a_base(), a_base(id="kb-2", name="policies", description="Refund and SLA policies.")],
        StubSearcher(),
    )

    assert "runbooks" in tool.description
    assert "Operational runbooks: how each process is meant to go." in tool.description
    assert "policies" in tool.description
    assert "Refund and SLA policies." in tool.description


def test_the_model_is_asked_for_a_question_and_nothing_else() -> None:
    """One required argument. Anything else — a base to search, a result count — would be a
    knob the model has no basis for choosing and every opportunity to get wrong."""
    tool = build_knowledge_tool([a_base()], StubSearcher())

    assert set(tool.args_schema.model_fields) == {"query"}
    assert tool.args_schema.model_fields["query"].is_required()


async def test_calling_it_searches_every_attached_base() -> None:
    searcher = StubSearcher([Hit(document="runbook.md", score=0.8, excerpt="Restart it.")])
    tool = build_knowledge_tool([a_base(), a_base(id="kb-2")], searcher)

    answer = await tool.coroutine(query="how do I restart the worker")

    assert searcher.calls == [(["kb-1", "kb-2"], "how do I restart the worker")]
    assert json.loads(answer)["hits"][0]["document"] == "runbook.md"


async def test_the_answer_is_json_the_model_and_the_timeline_both_read() -> None:
    """The tool's result is the ``retrieval`` payload of §4.6 verbatim.

    The runtime parses this string rather than rebuilding it, so a change of shape here is a
    change of shape in the operator's timeline — which is the point: one shape, two readers.
    """
    tool = build_knowledge_tool(
        [a_base()], StubSearcher([Hit(document="runbook.md", score=0.81, excerpt="Restart it.")])
    )

    parsed = json.loads(await tool.coroutine(query="restart"))

    assert parsed == {
        "query": "restart",
        "hits": [
            {
                "document": "runbook.md",
                "score": 0.81,
                "excerpt": "Restart it.",
                "source_run_id": None,
            }
        ],
    }


async def test_promoted_hit_source_run_id_is_returned_by_the_tool() -> None:
    source_id = "0192f0c0-1234-7000-8000-000000000001"
    tool = build_knowledge_tool(
        [a_base()],
        StubSearcher(
            [
                Hit(
                    document="Promoted Case.md",
                    score=0.95,
                    excerpt="Resolved with manual fix.",
                    source_run_id=source_id,
                )
            ]
        ),
    )

    parsed = json.loads(await tool.coroutine(query="manual fix"))

    assert parsed == {
        "query": "manual fix",
        "hits": [
            {
                "document": "Promoted Case.md",
                "score": 0.95,
                "excerpt": "Resolved with manual fix.",
                "source_run_id": source_id,
            }
        ],
    }


# --- Exposure, which is the graph's decision ---------------------------------------


def an_agent(bases: list[KnowledgeBaseRef], with_tool: bool = False) -> Agent:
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
        id="0192f0c0-0000-7000-8000-000000000042",
        name="reader",
        objective="Answer from the documentation.",
        tools=tools,
        knowledge_bases=bases,
    )


class StubDispatcher:
    async def execute(self, tool, payload, context):  # pragma: no cover - never reached here
        raise AssertionError("no registered tool is called in these tests")


def bound_tool_names(model: FakeChatModel) -> list[str]:
    return [tool.name for tool in model.bound_tools]


async def test_an_agent_with_a_base_is_offered_the_search() -> None:
    model = FakeChatModel(responses=[AIMessage(content="done")])

    build_graph(an_agent([a_base()]), model, StubDispatcher(), CONTEXT, searcher=StubSearcher())

    assert SEARCH_TOOL_NAME in bound_tool_names(model)


async def test_an_agent_with_no_base_is_not_offered_it(recwarn) -> None:
    """D8. A search tool over nothing answers "nothing found" to every question, and the
    model reads that as a fact about the world."""
    model = FakeChatModel(responses=[AIMessage(content="done")])

    build_graph(an_agent([]), model, StubDispatcher(), CONTEXT, searcher=StubSearcher())

    assert SEARCH_TOOL_NAME not in bound_tool_names(model)


async def test_the_search_joins_the_registered_tools_rather_than_replacing_them() -> None:
    model = FakeChatModel(responses=[AIMessage(content="done")])

    build_graph(
        an_agent([a_base()], with_tool=True),
        model,
        StubDispatcher(),
        CONTEXT,
        searcher=StubSearcher(),
    )

    assert bound_tool_names(model) == ["get_order", SEARCH_TOOL_NAME]


async def test_a_base_without_a_searcher_is_not_offered_a_broken_tool() -> None:
    """The searcher is built by the worker's composition root, so anything else that compiles
    a graph — a test, a future debug route — has none. Binding a tool that cannot run would
    turn that into a failed tool call in the middle of a run."""
    model = FakeChatModel(responses=[AIMessage(content="done")])

    build_graph(an_agent([a_base()]), model, StubDispatcher(), CONTEXT)

    assert bound_tool_names(model) == []


async def test_the_search_reaches_the_searcher_through_the_graph() -> None:
    """End to end through the tools node: the model asks, the searcher answers."""
    searcher = StubSearcher([Hit(document="runbook.md", score=0.8, excerpt="Restart it.")])
    model = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": SEARCH_TOOL_NAME,
                        "args": {"query": "restart"},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content="Restart it before touching the queue."),
        ]
    )
    graph = build_graph(an_agent([a_base()]), model, StubDispatcher(), CONTEXT, searcher=searcher)

    await graph.ainvoke({"messages": [HumanMessage(content="how do I restart?")], "iteration": 0})

    assert searcher.calls == [(["kb-1"], "restart")]

"""The agent's graph: one model node, one tools node, and the edge that loops them.

The topology is the single-node-with-tools one of §3.5.2. The ``delegate`` node that section
also draws was never built: Phase 5 makes delegation a synthetic tool instead, executed by
the tools node that already exists, and ``graph.delegate_tool`` records why. The model node
keeps the name it was given for the node that was expected beside it.

Everything the graph needs is fixed when it is built: the tools are bound to the model
once, the system message is rendered once, and the iteration ceiling is read from the
agent. Nothing here reads configuration at run time, so a graph is a pure function of
the agent it was built from.
"""

from __future__ import annotations

import uuid
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from enxame.adapters.tool_dispatch import KindExecutor
from enxame.domain.models import MAX_DELEGATION_DEPTH, Agent, ContactMemory
from enxame.domain.protocols import ToolContext
from enxame.graph.contact_memory_tool import (
    ContactMemoryWriter,
    build_record_contact_memory_tool,
    format_contact_memory_prompt_block,
)
from enxame.graph.delegate_tool import DelegateRunner, build_delegate_tools
from enxame.graph.knowledge_tool import KnowledgeSearch, build_knowledge_tool
from enxame.graph.state import AgentState
from enxame.graph.tools import build_structured_tools

# One iteration costs two supersteps — the model node, then the tools node — plus a
# final model step for the iteration that trips the ceiling, and one to spare.
SUPERSTEPS_PER_ITERATION = 2
SUPERSTEP_MARGIN = 2


class IterationLimitExceeded(Exception):
    """The graph reached the agent's iteration ceiling."""


class DelegationTooDeep(Exception):
    """A subagent has subagents of its own, which §4.3 does not allow."""


def _assert_depth(agent: Agent) -> None:
    """D4's second half: the rule the registration route enforces, asserted again here.

    Registration is where an operator can still fix it, and that is why the refusal lives
    there. This is the backstop for a row that never went through it — written before the rule
    existed, or by hand — because what it produces is not a wrong answer but the
    combinatorial expansion of context and cost §4.3 exists to prevent (P4): a graph whose
    tools compile graphs whose tools compile graphs.

    An exception rather than an ``assert``, which ``python -O`` removes — and this is the one
    check whose absence costs money rather than correctness. It surfaces as a failed run
    naming both agents, which is what an operator can act on.
    """
    for subagent in agent.subagents:
        if subagent.agent.subagents:
            raise DelegationTooDeep(
                f"delegation goes {MAX_DELEGATION_DEPTH} level deep, but the subagent "
                f"{subagent.alias} ({subagent.agent.name}) has subagents of its own"
            )


def build_graph(
    agent: Agent,
    chat_model: BaseChatModel,
    dispatcher: KindExecutor,
    context: ToolContext,
    *,
    searcher: KnowledgeSearch | None = None,
    runner: DelegateRunner | None = None,
    external_contact_id: str | None = None,
    contact_memories: list[ContactMemory] | None = None,
    contact_memory_writer: ContactMemoryWriter | None = None,
    channel_id: Any | None = None,
) -> CompiledStateGraph:
    """Compile the agent's graph.

    ``context`` joins the agent and the model as something fixed at build time, which is
    what the module docstring above already claims of everything here: a graph is a pure
    function of what it was built from. A run id read at call time instead would be the
    one thing in this graph that is not.

    ``searcher`` is optional and its absence is not an error: it is built by the worker's
    composition root, so anything else that compiles a graph has none. An agent with bases but
    no searcher is offered no search tool rather than a tool that cannot run — a bound tool
    whose call fails is a failed step in the middle of a run, over a dependency the model had
    no part in.

    ``runner`` is optional on the same terms and for the same reason, and an agent with no
    subagent never needs one.

    ``external_contact_id``, when provided, binds the ``record_contact_memory`` tool and injects
    known contact facts into the system prompt.
    """
    _assert_depth(agent)
    structured_tools = build_structured_tools(agent.tools, dispatcher, context)
    # Appended after the registered tools, and only when there is something to search (D8).
    # A search tool over no base answers "nothing found" to every question, which the model
    # reads as a fact about the world rather than about this deployment.
    if agent.knowledge_bases and searcher is not None:
        structured_tools.append(
            build_knowledge_tool(agent.knowledge_bases, searcher, workspace_id=agent.workspace_id)
        )
    # Bound when an identified external contact is present and a writer is configured.
    if external_contact_id and contact_memory_writer is not None:
        source_run_uuid = uuid.UUID(context.run_id) if context.run_id else None
        ws_uuid = uuid.UUID(context.workspace_id) if context.workspace_id else agent.workspace_id
        chan_uuid = uuid.UUID(str(channel_id)) if channel_id else None
        structured_tools.append(
            build_record_contact_memory_tool(
                writer=contact_memory_writer,
                workspace_id=ws_uuid,
                external_contact_id=external_contact_id,
                source_run_id=source_run_uuid,
                channel_id=chan_uuid,
            )
        )
    # Last, so that one order is fixed across runs. The list is serialised into the prompt,
    # and a set of tools that reshuffles between two runs of the same agent invalidates the
    # provider's cache of a prefix that did not change — a cost with no symptom beyond the
    # cache-read counter falling to zero, which is the same argument §4.3.1 makes about the
    # order of the system prompt's blocks.
    if agent.subagents and runner is not None:
        structured_tools.extend(build_delegate_tools(agent.subagents, runner))
    model = chat_model.bind_tools(structured_tools) if structured_tools else chat_model

    base_prompt = agent.system_prompt()
    if external_contact_id and contact_memories:
        contact_block = format_contact_memory_prompt_block(external_contact_id, contact_memories)
        if contact_block:
            base_prompt = f"{base_prompt}\n\n{contact_block}"
    system = SystemMessage(content=base_prompt)

    async def call_model(state: AgentState) -> dict[str, Any]:
        iteration = state["iteration"] + 1
        if iteration > agent.max_iterations:
            raise IterationLimitExceeded(
                f"reached the ceiling of {agent.max_iterations} iterations"
            )
        # The system message leads every call and is not kept in the state: it is a
        # property of the agent, not of the conversation, and storing it would persist a
        # copy of the prompt into each run's step history.
        response = await model.ainvoke([system, *state["messages"]])
        return {"messages": [response], "iteration": iteration}

    def route(state: AgentState) -> str:
        last = state["messages"][-1]
        if getattr(last, "tool_calls", None):
            return "tools"
        return END

    graph = StateGraph(AgentState)
    graph.add_node("model", call_model)
    graph.add_edge(START, "model")

    if structured_tools:
        graph.add_node("tools", ToolNode(structured_tools))
        graph.add_conditional_edges("model", route, {"tools": "tools", END: END})
        graph.add_edge("tools", "model")
    else:
        # No tools means no reason to loop, so the router would only ever return END.
        graph.add_edge("model", END)

    # The engine counts supersteps and stops the graph on its own when it runs out of
    # them. Left at the library's default that ceiling is unrelated to anything the
    # operator configured: too low and a run dies of `GraphRecursionError` before
    # `max_iterations` is reached, reported as a failure rather than as exhaustion; too
    # high — five figures, as it happens to be on the pinned version — and a run whose
    # counter stops advancing keeps paying for model calls until something else gives.
    # Deriving the bound from `max_iterations` puts both cases behind our own error.
    recursion_limit = SUPERSTEPS_PER_ITERATION * agent.max_iterations + SUPERSTEP_MARGIN
    return graph.compile().with_config({"recursion_limit": recursion_limit})

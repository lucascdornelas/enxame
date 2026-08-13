"""The agent's graph: one model node, one tools node, and the edge that loops them.

Phase 1 implements the single-node-with-tools topology of §3.5.2. The ``delegate`` node
arrives in Phase 5, which is why the model node is named for its role rather than for
being the only one.

Everything the graph needs is fixed when it is built: the tools are bound to the model
once, the system message is rendered once, and the iteration ceiling is read from the
agent. Nothing here reads configuration at run time, so a graph is a pure function of
the agent it was built from.
"""

from __future__ import annotations

from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import SystemMessage
from langgraph.graph import END, START, StateGraph
from langgraph.graph.state import CompiledStateGraph
from langgraph.prebuilt import ToolNode

from enxame.adapters.tool_dispatch import KindExecutor
from enxame.domain.models import Agent
from enxame.domain.protocols import ToolContext
from enxame.graph.state import AgentState
from enxame.graph.tools import build_structured_tools

# One iteration costs two supersteps — the model node, then the tools node — plus a
# final model step for the iteration that trips the ceiling, and one to spare.
SUPERSTEPS_PER_ITERATION = 2
SUPERSTEP_MARGIN = 2


class IterationLimitExceeded(Exception):
    """The graph reached the agent's iteration ceiling."""


def build_graph(
    agent: Agent, chat_model: BaseChatModel, dispatcher: KindExecutor, context: ToolContext
) -> CompiledStateGraph:
    """Compile the agent's graph.

    ``context`` joins the agent and the model as something fixed at build time, which is
    what the module docstring above already claims of everything here: a graph is a pure
    function of what it was built from. A run id read at call time instead would be the
    one thing in this graph that is not.
    """
    structured_tools = build_structured_tools(agent.tools, dispatcher, context)
    model = chat_model.bind_tools(structured_tools) if structured_tools else chat_model
    system = SystemMessage(content=agent.system_prompt())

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

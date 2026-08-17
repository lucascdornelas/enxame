"""``delegate_to_<alias>``: the tools a coordinator's subagents become (§3.5.4).

The second family of synthetic tools, beside ``search_knowledge_base``, and here for the same
reason: there is nothing an operator could usefully configure about one of these. The name is
the alias, the argument is a task, and which agent it reaches is already recorded by the link
between the two.

**Deviation from the spec, deliberately.** §3.5.2 draws a ``delegate`` node beside ``tools``
and §3.5.1 puts ``delegations`` in the graph state. This module implements delegation as an
ordinary tool instead, executed by the ``ToolNode`` that already exists. What the node design
would have cost: a conditional edge splitting calls by kind, a second node re-implementing
execution, error capture and result translation, and a state field carrying what a
``ToolMessage`` already carries. What the tool design gives for free: the tool-calling loop,
several delegations running in parallel from one reply, and the error contract ``graph.tools``
established — a failure crosses as text, never as an exception.

Nothing observable changes: the model is shown a tool either way, and the operator is shown a
``delegation`` step either way. ``AgentState.delegations`` is not created.

**The subagent runs behind a port.** Building its graph here would mean importing
``graph.builder``, which imports this module — and, worse, reaching for the chat model, which
lives in ``adapters``. ``DelegateRunner`` is declared where it is consumed, like every other
port in this codebase, and ``adapters.langgraph_runtime`` satisfies it structurally.
"""

from __future__ import annotations

from typing import Annotated, Protocol

import structlog
from langchain_core.tools import InjectedToolCallId, StructuredTool
from pydantic import BaseModel, Field

from enxame.domain.models import DELEGATE_TOOL_PREFIX, Subagent
from enxame.graph.tools import ERROR_PREFIX

logger = structlog.get_logger(__name__)

#: What a coordinator reads when a subagent stopped at its own iteration ceiling.
#:
#: Deliberately not ``ERROR_PREFIX``: the work is partial, not failed, and §5.6 gives the
#: coordinator the decision about what to do next. Marked as an error, the text above this note
#: would read as the wreckage of a call that produced nothing, and a coordinator with every
#: reason to use it would throw it away.
EXHAUSTION_NOTE = (
    "The subagent stopped at its own iteration limit before finishing, so the answer above is "
    "as far as it got. Treat it as partial work rather than as the completed task."
)


def delegate_tool_name(alias: str) -> str:
    """The tool name one alias produces.

    A function rather than an f-string at each call site, because three places have to agree
    on it: what is bound to the model, what the runtime matches a result against to emit a
    ``delegation`` step, and what ``Tool.name`` refuses at registration.
    """
    return f"{DELEGATE_TOOL_PREFIX}{alias}"


def partial_answer(text: str) -> str:
    """What a subagent that ran out of iterations gives back to the coordinator (D8).

    The alternative — letting ``IterationLimitExceeded`` propagate — would end the
    *coordinator's* run as ``exhausted`` over a ceiling somebody set on a different agent, and
    discard whatever the subagent had already worked out.
    """
    return f"{text.strip()}\n\n{EXHAUSTION_NOTE}" if text.strip() else EXHAUSTION_NOTE


class DelegateArgs(BaseModel):
    """One argument the model writes, and one it never sees.

    ``tool_call_id`` is filled in by the tools node before validation and is stripped from the
    schema the provider is shown (``BaseTool.tool_call_schema``). It is the correlator the
    whole nesting rests on: the runtime files the subagent's steps under the delegation step
    carrying this id, which is what keeps two delegations in one reply apart.
    """

    task: str = Field(
        description=(
            "The whole task, written so it stands alone: what to do, every value it needs, "
            "and what to answer with. The subagent cannot see this conversation."
        )
    )
    tool_call_id: Annotated[str, InjectedToolCallId]


class DelegateRunner(Protocol):
    """What this tool needs in order to delegate, declared where it is consumed.

    Structural, like ``KnowledgeSearch`` next door: ``adapters.LangGraphRuntime`` satisfies it
    without importing this module for the purpose, which is what keeps ``graph`` from depending
    on ``adapters``.

    The implementation runs the subagent's graph over a *fresh* state — the isolation of
    context is the reason delegation exists (§3.5.4); replaying the coordinator's history into
    it would double the cost with no gain — and answers with the subagent's final text alone.
    """

    async def run_subagent(self, subagent: Subagent, task: str, *, tool_call_id: str) -> str: ...


def describe(subagent: Subagent) -> str:
    """The text the model reads when deciding whether to delegate.

    It carries the hint verbatim, for the reason ``knowledge_tool.describe`` carries a base's
    description verbatim: this is the whole decision procedure, and a hint that never reaches
    it is a subagent that is never used — a failure that looks exactly like a coordinator
    answering by itself.
    """
    return (
        f"Hands one task to {subagent.agent.name}, a separate agent that works on its own and "
        "answers with text. Use it for:\n"
        f"{subagent.task_hint}\n"
        "It cannot see this conversation, so the task has to carry everything needed to do it "
        "— naming a value rather than referring back to one. It answers once and cannot be "
        "asked a follow-up, so work that depends on an answer you do not have yet is two "
        "calls, not one."
    )


def _build_one(subagent: Subagent, runner: DelegateRunner) -> StructuredTool:
    async def run(task: str, tool_call_id: str) -> str:
        try:
            return await runner.run_subagent(subagent, task, tool_call_id=tool_call_id)
        except Exception as exc:  # noqa: BLE001 - the tool boundary reports, never raises
            # D8, and the same promise every other tool boundary here makes. An exception
            # raised inside the tools node ends the coordinator's run, so a subagent whose
            # provider refused one request would kill a run the coordinator could have
            # finished another way — and the run's error would name the subagent's provider
            # rather than the delegation.
            logger.warning("delegation.failed", alias=subagent.alias, error=str(exc))
            return f"{ERROR_PREFIX}the delegation to {subagent.alias} failed: {exc}"

    return StructuredTool.from_function(
        coroutine=run,
        name=delegate_tool_name(subagent.alias),
        description=describe(subagent),
        args_schema=DelegateArgs,
    )


def build_delegate_tools(subagents: list[Subagent], runner: DelegateRunner) -> list[StructuredTool]:
    """One tool per subagent, bound to the runner that executes them.

    An empty list in gives an empty list out, which is what an ordinary agent gets: no
    delegation tool at all, rather than one with nowhere to send.
    """
    return [_build_one(subagent, runner) for subagent in subagents]

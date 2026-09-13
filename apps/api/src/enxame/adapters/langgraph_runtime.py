"""The agent runtime: runs an agent's graph and reports it as domain events.

This is the seam named in the spec's invariant I2. ``graph/`` is the only package allowed
to import LangGraph, and this adapter is the deliberate exception — it exists to wrap that
package behind ``domain.protocols.AgentRuntime`` so that nothing above it, from the run
executor to the SSE stream, ever holds a library object. Everything that leaves ``stream``
is an ``AgentEvent`` whose payload is plain JSON-serialisable data, because that payload is
published to Redis, streamed to a browser and written to the run's step history.

Translation, not observation: the events are derived from the graph's state updates rather
than from callbacks, so the sequence a consumer sees is the sequence the graph committed.

It is also the ``DelegateRunner`` of ``graph.delegate_tool``, and that is not a second
responsibility but the same one at one remove: a delegation runs a second graph, and the
second graph's updates have to become events of the same run. What it must not do is let the
two traversals share anything — hence ``_Translation``, which holds everything that is per
traversal rather than per runtime.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator, Mapping
from decimal import Decimal
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage
from langgraph.graph.state import CompiledStateGraph

from enxame.adapters.chat_models import build_chat_model
from enxame.adapters.tool_dispatch import KindExecutor
from enxame.adapters.usage import usage_from
from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import Agent, Subagent
from enxame.domain.pricing import cost_of
from enxame.domain.protocols import ToolContext
from enxame.graph.builder import IterationLimitExceeded, build_graph
from enxame.graph.delegate_tool import delegate_tool_name, partial_answer
from enxame.graph.knowledge_tool import SEARCH_TOOL_NAME, KnowledgeSearch
from enxame.graph.tools import ERROR_PREFIX


def _failed(message: ToolMessage, content: str) -> bool:
    """Did the call fail? Two signals, because two different things fail.

    ``status`` is stamped by ``ToolNode`` when it refuses a call before any executor runs:
    a tool name the model invented, arguments that fail validation. Nothing this
    repository wrote reaches that path.

    Everything an executor reports arrives the other way. ``graph.tools`` promises the
    model a readable string rather than an exception, so a dispatcher's failure comes back
    as ordinary content on a message whose status is ``success``, tagged with
    ``ERROR_PREFIX`` — the wire format that boundary encodes it in, decoded here. Reading
    only the status records every failed tool call in the run's history, and in the
    operator's timeline, as a call that worked.
    """
    return message.status == "error" or content.startswith(ERROR_PREFIX)


class _Translation:
    """One graph traversal's messages turned into events, and the state that takes.

    Per traversal rather than per runtime, which is the whole reason this is a class at all:
    a coordinator's run *contains* a subagent's run, and the two cannot share any of it. The
    one that would go wrong quietly is ``final_output`` — the subagent's last sentence is the
    delegation's answer, and left on the runtime it would be reported as the coordinator's.

    ``subagents`` maps a delegation tool's name to the subagent behind it, and is empty for
    every traversal but a coordinator's. ``children`` is the buffer the runtime fills while a
    delegation is in flight; this class only drains it, at the moment the delegation's result
    comes back, because that is where the subagent's steps belong in the timeline.
    """

    def __init__(
        self,
        *,
        subagents: Mapping[str, Subagent] | None = None,
        children: dict[str, list[AgentEvent]] | None = None,
    ) -> None:
        self.final_output = ""
        # Which call ids belong to the search tool, learned from the reply that made them.
        #
        # A ``ToolMessage`` carries ``tool_call_id`` and *not* the name of the tool that
        # produced it, so nothing about a result says it came from a search — or from a
        # delegation, which is why ``_delegations`` below is filled the same way.
        self._searches: set[str] = set()
        self._by_tool_name = subagents or {}
        self._delegations: dict[str, Subagent] = {}
        self._children = children if children is not None else {}

    def translate(self, message: BaseMessage, iteration: int) -> list[AgentEvent]:
        if isinstance(message, AIMessage):
            return self._translate_ai(message, iteration)
        if isinstance(message, ToolMessage):
            return self._translate_tool(message, iteration)
        return []

    # --- results ---------------------------------------------------------------------

    def _translate_tool(self, message: ToolMessage, iteration: int) -> list[AgentEvent]:
        content = str(message.content)
        failed = _failed(message, content)

        subagent = self._delegations.get(message.tool_call_id)
        if subagent is not None:
            # The subagent's own steps, drained here rather than yielded as they happened:
            # a tool call is one superstep from the outside, so there is no earlier moment at
            # which the coordinator's stream is open. They come out before the result, which
            # is the order they happened in and the order they read in.
            children = self._children.pop(message.tool_call_id, [])
            if failed:
                # For the reason a failed search stays a ``tool_result``: a delegation that
                # could not run is not a delegation that answered, and a timeline that filed
                # it as one would show an operator an empty answer from an agent that never
                # got to speak.
                return [*children, self._tool_result(message, content, failed, iteration)]
            return [
                *children,
                self._delegation_result(
                    subagent, content, children, iteration, message.tool_call_id
                ),
            ]

        # A failed search is *not* a retrieval with no hits, and the difference is what an
        # operator would conclude: an empty retrieval says the documents do not cover the
        # question, while what happened is that the provider refused. It stays a
        # ``tool_result``, error-marked, like every other tool that failed.
        if message.tool_call_id in self._searches and not failed:
            retrieval = self._translate_retrieval(content, iteration)
            if retrieval is not None:
                return retrieval
        return [self._tool_result(message, content, failed, iteration)]

    def _tool_result(
        self, message: ToolMessage, content: str, failed: bool, iteration: int
    ) -> AgentEvent:
        return AgentEvent(
            type=StepType.TOOL_RESULT,
            iteration=iteration,
            payload={
                "tool_use_id": message.tool_call_id,
                "is_error": failed,
                # The prefix stays. This is the record of the turn as the model received
                # it, and the model received the prefix; stripping it would leave the step
                # history disagreeing with the transcript that produced the next reply. It
                # also keeps the two kinds of failure apart — a refusal by ``ToolNode``
                # carries no prefix — which a reader holding only ``is_error`` cannot
                # recover.
                "content": content,
            },
        )

    def _delegation_result(
        self,
        subagent: Subagent,
        content: str,
        children: list[AgentEvent],
        iteration: int,
        tool_use_id: str,
    ) -> AgentEvent:
        """The payload §4.6 fixes: what came back, how much of it there was, and what it cost.

        ``steps`` and ``cost_cents`` are the two things the coordinator's timeline cannot
        recover once the block is collapsed, which is the state it is read in. They are
        counted from the subagent's own events rather than from the run's totals: those are
        the coordinator's, and by the time anyone reads them the two are added together.
        """
        spent = sum((cost_of(subagent.agent.model, event.usage) for event in children), Decimal(0))
        return AgentEvent(
            type=StepType.DELEGATION_RESULT,
            iteration=iteration,
            payload={
                "alias": subagent.alias,
                "output": content,
                "steps": len(children),
                # Beside the three §4.6 names, and for the same reason the delegation carries
                # it: this is what pairs a result with the delegation it answers. Two
                # delegations to one alias in a single reply are otherwise indistinguishable,
                # and the timeline reads the cost off this step to label the other one's
                # block.
                "tool_use_id": tool_use_id,
                # A float because this is a payload, and a payload is JSON. The arithmetic
                # above is ``Decimal`` for the reason ``domain.pricing`` says: it is the
                # accumulating column that cannot be binary floating point. This figure
                # accumulates nothing — it is read once, by a person.
                "cost_cents": float(round(spent, 4)),
            },
            # No usage of its own. Every token this delegation spent is already reported on
            # one of the children above, each carrying the subagent's model so it is priced
            # at the rate that was actually charged (D9). Repeating the total here would
            # double the whole delegation in the run's cost.
            usage=Usage(),
        )

    def _translate_retrieval(self, content: str, iteration: int) -> list[AgentEvent] | None:
        """A search result as the step type §4.6 gives it, or ``None`` if it is not one.

        The payload is the tool's own JSON, parsed rather than rebuilt: it was written to be
        both the text the model reads and the step an operator reads, so parsing keeps the two
        the same thing. Rebuilding it here would be a second construction of the same shape,
        free to drift, with both versions looking plausible.

        ``None`` means "this is not something I can describe as a retrieval", and the caller
        falls back to an ordinary ``tool_result``. It should be unreachable — the only writer
        of this string is ``KnowledgeSearcher`` — but the alternative to the fallback is
        dropping the step, and a step that vanishes from a timeline is worse than one filed
        under the more general type.
        """
        try:
            payload = json.loads(content)
        except json.JSONDecodeError:
            return None
        if not isinstance(payload, dict):
            return None
        return [AgentEvent(type=StepType.RETRIEVAL, iteration=iteration, payload=payload)]

    # --- calls -----------------------------------------------------------------------

    def _translate_ai(self, message: AIMessage, iteration: int) -> list[AgentEvent]:
        events: list[AgentEvent] = []
        usage = usage_from(message)

        # ``text`` is a property. It also answers to a call, for one deprecation cycle,
        # which is the branch a ``callable()`` guard would pick — same value, plus a
        # ``LangChainDeprecationWarning`` per message. ``str`` because the property hands
        # back a library subclass of ``str``, and no library type crosses this boundary.
        text = str(message.text)

        if text:
            self.final_output = text
            events.append(
                AgentEvent(
                    type=StepType.TEXT,
                    iteration=iteration,
                    payload={"text": text},
                    usage=usage,
                )
            )

        for call in message.tool_calls or []:
            if call["name"] == SEARCH_TOOL_NAME:
                # Remembered here because this is the only message that says so. The result
                # arrives later carrying the id and nothing else, and by then the name is
                # gone.
                self._searches.add(call["id"])
            subagent = self._by_tool_name.get(call["name"])
            if subagent is not None:
                self._delegations[call["id"]] = subagent
            events.append(
                AgentEvent(
                    type=StepType.TOOL_CALL if subagent is None else StepType.DELEGATION,
                    iteration=iteration,
                    payload=(
                        {
                            "tool_name": call["name"],
                            "tool_use_id": call["id"],
                            "input": call["args"],
                        }
                        if subagent is None
                        else {
                            "alias": subagent.alias,
                            "subagent_id": subagent.agent.id,
                            "task": call["args"].get("task", ""),
                            # Carried as well as the two §4.6 names, because it is what the
                            # subagent's steps point back at: a reader holding a child step
                            # has a ``parent_ref`` and needs the delegation it belongs to.
                            "tool_use_id": call["id"],
                        }
                    ),
                    # Usage belongs to the reply, not to each event derived from it. It
                    # rides on the first one this message yields — the text, or the first
                    # call when the model wrote none — and the rest report zero, so a
                    # run's total is what the provider charged rather than a multiple of
                    # it that grows with the number of tools the model asked for.
                    usage=Usage() if events else usage,
                )
            )

        return events


class LangGraphRuntime:
    """Runs an agent's graph and translates its output into domain events."""

    def __init__(
        self,
        *,
        dispatcher: KindExecutor,
        chat_model: BaseChatModel | None = None,
        searcher: KnowledgeSearch | None = None,
        callbacks: list[Any] | None = None,
    ) -> None:
        self._dispatcher = dispatcher
        # Tracing, injected rather than resolved here — the same reason
        # ``RunExecutor.soft_time_limit_exceptions`` is injected. Building it in this
        # constructor would mean reading ``Settings`` to construct a runtime, so every test
        # that drives this class with doubles would need a database URL to do it.
        #
        # An empty list is exactly "no tracing", which is what a deployment that configured
        # no Langfuse gets, and it is also what every test gets without asking.
        self._callbacks = callbacks or []
        # Injected only by tests and by a caller that has already built one; a production
        # run has no model until it has an agent, since the agent names the provider.
        self._chat_model = chat_model
        # ``None`` is legitimate: a deployment where nothing was ever configured for
        # embeddings still runs agents, and an agent with no base never asks. What it must not
        # do is bind a search tool that cannot answer — see ``build_graph``.
        self._searcher = searcher
        # Replaced per run in ``stream``; declared here so the attributes exist for the
        # lifetime of the object rather than from the first run onwards.
        self._translation = _Translation()
        self._children: dict[str, list[AgentEvent]] = {}
        self._run_id = ""

    @property
    def final_output(self) -> str:
        return self._translation.final_output

    async def cancel(self) -> None:
        """Phase 1 does not interrupt a graph in flight; Celery revokes the task.

        Nothing calls this yet — not the run executor, not the routes — and
        ``domain.protocols.AgentRuntime`` deliberately does not require it. Kept rather
        than deleted because ``RunStatus.CANCELLED`` is already in the domain and the
        executor already records it when a cancellation reaches it from outside; what is
        missing is the path that asks a running graph to stop, which is Phase 2's. An
        earlier draft of this docstring claimed the executor called it on every runtime,
        which was never true.
        """

    async def stream(
        self,
        agent: Agent,
        user_input: str,
        run_id: str,
        *,
        messages: list[BaseMessage] | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """Run the agent's graph for one run, yielding what happened as it happens.

        ``run_id`` is taken as an argument rather than held on the instance for the same
        reason the translation is replaced below: a runtime outlives one run. Stored, it
        would be a second piece of per-run state to reset, and the one that goes wrong
        silently — a stale id does not produce a wrong answer, it lets a ``transform``
        read the previous run's steps. It *is* kept for the duration of this call, because
        a delegation's sub-graph runs inside it and belongs to the same run.
        """
        # Replaced per run, not per instance: a runtime outlives one run, and a second run
        # whose model produces no text would otherwise report the first run's answer as
        # its own — a plausible sentence attributed to a run that never said it. The same
        # applies to the buffers: ids are unique per reply in practice, but a map that grew
        # for the life of the process would be a leak whose only symptom is memory.
        self._run_id = run_id
        self._children = {}
        self._translation = _Translation(
            subagents={
                delegate_tool_name(subagent.alias): subagent for subagent in agent.subagents
            },
            children=self._children,
        )

        graph = self._graph_for(agent, runner_needed=bool(agent.subagents))
        async for event in self._traverse(
            graph, user_input, self._translation, initial_messages=messages
        ):
            yield event

    async def run_subagent(self, subagent: Subagent, task: str, *, tool_call_id: str) -> str:
        """Run one delegation to the end and answer with its final text (``DelegateRunner``).

        The state is new — the task and nothing else. That isolation is the reason delegation
        exists (§3.5.4): replaying the coordinator's history into the subagent would double
        the tokens of everything said so far, per delegation, for no information the task
        could not carry itself.

        Only the text comes back, but not only the text is kept: the subagent's steps are
        buffered here under the call id, and the coordinator's translation drains them when
        the result arrives, which is what puts them under the right delegation in the run's
        history.
        """
        translation = _Translation()
        events: list[AgentEvent] = []
        exhausted = False
        try:
            async for event in self._traverse(self._graph_for(subagent.agent), task, translation):
                # Stamped on the way out rather than by the translation, which knows nothing
                # about being nested: ``parent_ref`` is the delegation this run sits under,
                # and ``model`` is what its tokens are priced at (D9) — a subagent on a
                # cheaper model billed at the coordinator's rate is an invented invoice.
                events.append(
                    event.model_copy(
                        update={"parent_ref": tool_call_id, "model": subagent.agent.model}
                    )
                )
        except IterationLimitExceeded:
            # D8. Raised, this would end the *coordinator's* run as ``exhausted`` over a
            # ceiling set on a different agent, and throw away whatever the subagent had
            # already worked out. It comes back as partial work instead, and §5.6 leaves the
            # coordinator to decide what to do with it.
            exhausted = True
        finally:
            # In the ``finally``, so that a delegation which failed halfway still contributes
            # its steps: they happened, they were paid for, and a run whose cost includes
            # them but whose timeline does not is a bill with nothing behind it.
            self._children[tool_call_id] = events
        return partial_answer(translation.final_output) if exhausted else translation.final_output

    # --- the parts both traversals share -----------------------------------------------

    def _graph_for(self, agent: Agent, runner_needed: bool = False) -> CompiledStateGraph:
        model = self._chat_model or build_chat_model(agent)
        return build_graph(
            agent,
            model,
            self._dispatcher,
            ToolContext(run_id=self._run_id, workspace_id=str(agent.workspace_id)),
            searcher=self._searcher,
            # Only a coordinator is handed one, and handing it ``self`` is what makes a
            # delegation a nested traversal of this runtime rather than a second object with
            # its own idea of what run it is in.
            runner=self if runner_needed else None,
        )

    async def _traverse(
        self,
        graph: CompiledStateGraph,
        user_input: str,
        translation: _Translation,
        *,
        initial_messages: list[BaseMessage] | None = None,
    ) -> AsyncIterator[AgentEvent]:
        """One graph, from its first message to its last, as events.

        Shared by the run and by every delegation inside it, which is the point: a subagent's
        steps are steps of the same kind, translated by the same rules, and a second copy of
        this loop would be the place the two quietly stopped agreeing.
        """
        iteration = 0
        initial: dict[str, Any] = {
            "messages": (
                list(initial_messages)
                if initial_messages is not None
                else [HumanMessage(content=user_input)]
            ),
            "iteration": 0,
        }

        async for chunk in graph.astream(
            initial, stream_mode="updates", config={"callbacks": self._callbacks}
        ):
            for node, update in chunk.items():
                # Only the model node advances the counter. Carrying the last one over to
                # the tools node is what files a result under the iteration whose call
                # asked for it, rather than under the pass that reads it.
                if node == "model":
                    iteration = update.get("iteration", iteration)
                for message in update.get("messages", []):
                    for event in translation.translate(message, iteration):
                        yield event

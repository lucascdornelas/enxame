"""The agent runtime: runs an agent's graph and reports it as domain events.

This is the seam named in the spec's invariant I2. ``graph/`` is the only package allowed
to import LangGraph, and this adapter is the deliberate exception — it exists to wrap that
package behind ``domain.protocols.AgentRuntime`` so that nothing above it, from the run
executor to the SSE stream, ever holds a library object. Everything that leaves ``stream``
is an ``AgentEvent`` whose payload is plain JSON-serialisable data, because that payload is
published to Redis, streamed to a browser and written to the run's step history.

Translation, not observation: the events are derived from the graph's state updates rather
than from callbacks, so the sequence a consumer sees is the sequence the graph committed.
"""

from __future__ import annotations

import json
from collections.abc import AsyncIterator
from typing import Any

from langchain_core.language_models import BaseChatModel
from langchain_core.messages import AIMessage, BaseMessage, HumanMessage, ToolMessage

from enxame.adapters.chat_models import build_chat_model
from enxame.adapters.tool_dispatch import KindExecutor
from enxame.adapters.usage import usage_from
from enxame.domain.events import AgentEvent, StepType, Usage
from enxame.domain.models import Agent
from enxame.domain.protocols import ToolContext
from enxame.graph.builder import build_graph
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
        self._final_output = ""
        # Reset per run in ``stream``; declared here so the attribute exists for the lifetime
        # of the object rather than from the first run onwards.
        self._search_calls: set[str] = set()

    @property
    def final_output(self) -> str:
        return self._final_output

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

    async def stream(self, agent: Agent, user_input: str, run_id: str) -> AsyncIterator[AgentEvent]:
        """Run the agent's graph for one run, yielding what happened as it happens.

        ``run_id`` is taken as an argument rather than held on the instance for the same
        reason ``_final_output`` is cleared below: a runtime outlives one run. Stored, it
        would be a second piece of per-run state to reset, and the one that goes wrong
        silently — a stale id does not produce a wrong answer, it lets a ``transform``
        read the previous run's steps.
        """
        # Cleared per run, not per instance: a runtime outlives one run, and a second run
        # whose model produces no text would otherwise report the first run's answer as
        # its own — a plausible sentence attributed to a run that never said it.
        self._final_output = ""

        # Which call ids belong to the search tool, learned from the reply that made them.
        #
        # A ``ToolMessage`` carries ``tool_call_id`` and *not* the name of the tool that
        # produced it, so nothing about a result says it came from a search. Cleared per run
        # for the reason ``_final_output`` is: ids are unique per reply in practice, but a map
        # that grew for the life of the process would be a leak whose only symptom is memory.
        self._search_calls: set[str] = set()

        model = self._chat_model or build_chat_model(agent)
        graph = build_graph(
            agent, model, self._dispatcher, ToolContext(run_id=run_id), searcher=self._searcher
        )

        iteration = 0
        initial: dict[str, Any] = {
            "messages": [HumanMessage(content=user_input)],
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
                    for event in self._translate(message, iteration):
                        yield event

    def _translate(self, message: BaseMessage, iteration: int) -> list[AgentEvent]:
        if isinstance(message, AIMessage):
            return self._translate_ai(message, iteration)
        if isinstance(message, ToolMessage):
            content = str(message.content)
            failed = _failed(message, content)
            # A failed search is *not* a retrieval with no hits, and the difference is what an
            # operator would conclude: an empty retrieval says the documents do not cover the
            # question, while what happened is that the provider refused. It stays a
            # ``tool_result``, error-marked, like every other tool that failed.
            if message.tool_call_id in self._search_calls and not failed:
                retrieval = self._translate_retrieval(content, iteration)
                if retrieval is not None:
                    return retrieval
            return [
                AgentEvent(
                    type=StepType.TOOL_RESULT,
                    iteration=iteration,
                    payload={
                        "tool_use_id": message.tool_call_id,
                        "is_error": failed,
                        # The prefix stays. This is the record of the turn as the model
                        # received it, and the model received the prefix; stripping it
                        # would leave the step history disagreeing with the transcript
                        # that produced the next reply. It also keeps the two kinds of
                        # failure apart — a refusal by ``ToolNode`` carries no prefix —
                        # which a reader holding only ``is_error`` cannot recover.
                        "content": content,
                    },
                )
            ]
        return []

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

    def _translate_ai(self, message: AIMessage, iteration: int) -> list[AgentEvent]:
        events: list[AgentEvent] = []
        usage = usage_from(message)

        # ``text`` is a property. It also answers to a call, for one deprecation cycle,
        # which is the branch a ``callable()`` guard would pick — same value, plus a
        # ``LangChainDeprecationWarning`` per message. ``str`` because the property hands
        # back a library subclass of ``str``, and no library type crosses this boundary.
        text = str(message.text)

        if text:
            self._final_output = text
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
                self._search_calls.add(call["id"])
            events.append(
                AgentEvent(
                    type=StepType.TOOL_CALL,
                    iteration=iteration,
                    payload={
                        "tool_name": call["name"],
                        "tool_use_id": call["id"],
                        "input": call["args"],
                    },
                    # Usage belongs to the reply, not to each event derived from it. It
                    # rides on the first one this message yields — the text, or the first
                    # call when the model wrote none — and the rest report zero, so a
                    # run's total is what the provider charged rather than a multiple of
                    # it that grows with the number of tools the model asked for.
                    usage=Usage() if events else usage,
                )
            )

        return events

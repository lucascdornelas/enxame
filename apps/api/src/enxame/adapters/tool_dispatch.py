"""Routing from a tool's declared kind to the executor that can run it."""

from __future__ import annotations

from typing import Any, Protocol

from enxame.adapters.http_tool import ExecutionResult, HttpToolExecutor
from enxame.adapters.mcp_tool import McpToolExecutor
from enxame.adapters.transform_tool import StepReader, TransformExecutor
from enxame.domain.models import Tool, ToolKind
from enxame.domain.protocols import ToolContext


class KindExecutor(Protocol):
    """What every executor owes the dispatcher.

    The contract includes not raising: an executor reports failure by returning an
    error-marked result, so the dispatcher never has to decide what an exception from
    one kind means for the run as a whole.

    ``context`` is passed to every kind, whether or not the kind reads it — see
    ``domain.protocols.ToolContext`` for why it rides on the call rather than on the
    executor.
    """

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult: ...


class ToolDispatcher:
    """Picks the executor for a tool by its ``kind``.

    Adding a kind — ``transform`` in Phase 3, say — means registering one more entry
    in the map. Nothing else in the system learns about it, which is the reason the
    kind is data on the tool rather than a branch in the caller.
    """

    def __init__(self, executors: dict[ToolKind, KindExecutor]) -> None:
        self._executors = executors

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        # Checked first, and deliberately: a disabled tool of an unsupported kind is
        # still a tool someone switched off, and that is the fact worth reporting.
        if not tool.enabled:
            return ExecutionResult(content=f"The tool '{tool.name}' is disabled.", is_error=True)

        executor = self._executors.get(tool.kind)
        if executor is None:
            # A configuration gap, not a bug in the call. The agent cannot fix it
            # mid-run, so it gets a result it can reason about instead of an
            # exception that would end the run.
            return ExecutionResult(
                content=f"Tool kind not supported in this version: {tool.kind}",
                is_error=True,
            )

        return await executor.execute(tool, payload, context)


def build_dispatcher(steps: StepReader) -> ToolDispatcher:
    """The dispatcher every caller should use, with one executor per supported kind.

    Written once because the two callers — the worker's task and ``POST /tools/{id}/test``
    — must agree. They did not have to while ``http`` was the only kind; with a second one
    they do, and a test route that quietly lacked ``transform`` would answer "kind not
    supported in this version" for a tool the interface had just accepted.

    ``steps`` arrives already built rather than as a session factory this function turns
    into one. The concrete reader lives in ``services``, and an adapter reaching into that
    package to construct it would invert the dependency the layering exists to keep one
    way round. Each composition root builds its own and hands it over; what is shared here
    is the part that has to be identical, which is the map.
    """
    return ToolDispatcher(
        executors={
            ToolKind.HTTP: HttpToolExecutor(),
            ToolKind.TRANSFORM: TransformExecutor(steps=steps),
            ToolKind.MCP: McpToolExecutor(),
        }
    )

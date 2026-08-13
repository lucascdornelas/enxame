"""Tests for the tool dispatcher.

The dispatcher owns two refusals — a disabled tool and an unregistered kind — and
one delegation. The tests below check that the refusals happen *before* any executor
is reached, which is why the double records its calls rather than merely returning a
value: "returned an error" and "returned an error without running the tool" are
different guarantees, and only the second one is worth having.
"""

from __future__ import annotations

from typing import Any

from enxame.adapters.http_tool import ExecutionResult
from enxame.adapters.tool_dispatch import ToolDispatcher
from enxame.domain.models import Tool, ToolKind
from enxame.domain.protocols import ToolContext

SCHEMA: dict[str, Any] = {"type": "object", "properties": {}, "required": []}
CONTEXT = ToolContext(run_id="0192f0c0-0000-7000-8000-0000000000fd")


class RecordingExecutor:
    """A stand-in executor that remembers what it was asked to run."""

    def __init__(self) -> None:
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.contexts: list[ToolContext] = []

    async def execute(
        self, tool: Tool, payload: dict[str, Any], context: ToolContext
    ) -> ExecutionResult:
        self.calls.append((tool.name, payload))
        self.contexts.append(context)
        return ExecutionResult(content="ok", is_error=False, status_code=200)


def http_tool() -> Tool:
    return Tool(
        id="0192f0c0-0000-7000-8000-000000000020",
        kind=ToolKind.HTTP,
        name="t",
        description="d",
        input_schema=SCHEMA,
        config={"method": "GET", "url_template": "https://x.com/a"},
    )


async def test_http_kind_reaches_the_http_executor() -> None:
    """The payload arrives untouched: the dispatcher routes, it does not transform."""
    http = RecordingExecutor()
    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: http})

    result = await dispatcher.execute(http_tool(), {"a": 1}, CONTEXT)

    assert result.content == "ok"
    assert result.is_error is False
    assert http.calls == [("t", {"a": 1})]


async def test_the_context_is_forwarded_to_the_executor_unchanged() -> None:
    """The dispatcher routes; it does not decide what a call belongs to.

    Worth its own test because the dispatcher is the only thing between the graph and an
    executor, and a context it dropped or rebuilt would leave ``transform`` resolving
    ``source_step`` against nothing — with every other assertion in this file still green.
    """
    http = RecordingExecutor()
    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: http})

    await dispatcher.execute(http_tool(), {}, CONTEXT)

    assert http.contexts == [CONTEXT]


async def test_an_unregistered_kind_is_reported_as_a_tool_error() -> None:
    """Phase 1 registers no `transform` executor, and the agent has to learn why.

    An exception here would surface as a crashed run; an error result keeps the
    failure inside the conversation, where the agent can act on it.
    """
    dispatcher = ToolDispatcher(executors={})

    result = await dispatcher.execute(http_tool(), {}, CONTEXT)

    assert result.is_error is True
    assert "http" in result.content


async def test_a_disabled_tool_is_refused_without_reaching_its_executor() -> None:
    """Disabling is a kill switch, so it has to bite before the call is made."""
    http = RecordingExecutor()
    dispatcher = ToolDispatcher(executors={ToolKind.HTTP: http})
    tool = http_tool()
    tool.enabled = False

    result = await dispatcher.execute(tool, {}, CONTEXT)

    assert result.is_error is True
    assert tool.name in result.content
    assert http.calls == []


async def test_the_disabled_check_precedes_the_kind_lookup() -> None:
    """A disabled tool of an unregistered kind reports the disabling, not the kind.

    Both refusals apply, and the order decides which message the agent reads. The
    useful one names the switch someone can flip.
    """
    dispatcher = ToolDispatcher(executors={})
    tool = http_tool()
    tool.enabled = False

    result = await dispatcher.execute(tool, {}, CONTEXT)

    assert result.is_error is True
    assert "disabled" in result.content

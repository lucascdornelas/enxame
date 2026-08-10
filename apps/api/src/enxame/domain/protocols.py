from __future__ import annotations

from collections.abc import AsyncIterator
from typing import Any, Protocol, runtime_checkable

from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, Tool


class ExecutedTool(Protocol):
    content: str
    is_error: bool
    status_code: int | None


@runtime_checkable
class ToolExecutor(Protocol):
    async def execute(self, tool: Tool, payload: dict[str, Any]) -> ExecutedTool: ...


@runtime_checkable
class AgentRuntime(Protocol):
    def stream(self, agent: Agent, user_input: str) -> AsyncIterator[AgentEvent]: ...

    @property
    def final_output(self) -> str: ...


@runtime_checkable
class EventBus(Protocol):
    async def publish(self, run_id: str, event: AgentEvent) -> None: ...

    def subscribe(self, run_id: str) -> AsyncIterator[AgentEvent]: ...

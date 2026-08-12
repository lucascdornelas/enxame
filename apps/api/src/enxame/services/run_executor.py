"""The run executor: one run, from a stored row to a terminal state.

The tool-calling loop lives in the graph. What happens here is the bookkeeping around it —
every event the runtime emits becomes a step in the run's history, a frame on the live bus
and a line in the run's usage — plus the guarantee the rest of the system reads back: a run
this executor marked ``running`` does not stay there (spec invariant I3).

I3 as implemented is narrower than "no run is ever left in ``running``", and the difference
is worth stating rather than discovering. It holds for everything raised inside this
process: an exception, the iteration ceiling, a cancellation. It does not survive the
process ending — SIGKILL, an evicted worker, a host that reboots — and it is best effort
under repeated cancellation, because the terminal write is an ``await`` like any other and
a second cancellation can land on it before it completes. Recovering those runs is a sweep
over stale rows, which Phase 1 does not have. What this module promises is narrower and
true: no failure it observed leaves a run running.
"""

from __future__ import annotations

import asyncio
from typing import Protocol

import structlog

from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, RunStatus
from enxame.domain.protocols import AgentRuntime, EventBus
from enxame.graph.builder import IterationLimitExceeded

logger = structlog.get_logger(__name__)


class RunStore(Protocol):
    """Everything a run needs written down, named where it is used rather than in
    ``domain.protocols``: this is the executor's port, and the SQLAlchemy implementation
    satisfies it structurally without importing it."""

    async def load(self, run_id: str) -> tuple[Agent, str]: ...
    async def mark_running(self, run_id: str) -> None: ...
    async def add_step(self, run_id: str, event: AgentEvent) -> None: ...
    async def accumulate_usage(self, run_id: str, event: AgentEvent) -> None: ...
    async def finish(
        self, run_id: str, status: RunStatus, output: str | None = None, error: str | None = None
    ) -> None: ...


def _describe(exc: BaseException) -> str:
    """The exception's type, then its message.

    ``str(RuntimeError())`` is the empty string, which is falsy in every consumer and
    blank in the operator's timeline: a run marked failed reporting no error at all. The
    type name is the one part always there to read.
    """
    return f"{type(exc).__name__}: {exc}"


class RunExecutor:
    """Runs one execution: refuse or start it, consume the runtime's stream, end it."""

    def __init__(self, *, store: RunStore, bus: EventBus, runtime: AgentRuntime) -> None:
        self._store = store
        self._bus = bus
        self._runtime = runtime

    async def execute(self, run_id: str) -> None:
        agent, user_input = await self._store.load(run_id)

        # ``!= "active"`` rather than ``== "paused"``. The two agree while the literal has
        # exactly those two members, but this is a refusal gate: read as an equality, the
        # day a third status arrives — archived, over budget — is the day it starts
        # running the agents it was written to stop. The recorded reason stays
        # ``agent_paused``, the code the spec and the run-creation route already publish.
        if agent.status != "active":
            await self._store.finish(run_id, RunStatus.FAILED, error="agent_paused")
            return

        await self._store.mark_running(run_id)

        # Failure is the default, and success is written only by the path that reached the
        # end of the stream. The other way round — starting at ``succeeded`` — every
        # exception not named below arrives at the ``finally`` unnoticed: ``KeyboardInterrupt``,
        # ``SystemExit``, an ``except`` clause someone deletes later. Each of them would
        # record a killed run as having answered, with an empty answer.
        status = RunStatus.FAILED
        output: str | None = None
        error: str | None = "the run ended without reporting an outcome"

        try:
            async for event in self._runtime.stream(agent, user_input):
                await self._store.add_step(run_id, event)
                await self._publish(run_id, event)
                await self._store.accumulate_usage(run_id, event)
            status, output, error = RunStatus.SUCCEEDED, self._runtime.final_output, None
        except IterationLimitExceeded as exc:
            # Not a failure: the agent worked up to the ceiling it was given. The message
            # names that ceiling, which nothing else in the run's row records.
            status, error = RunStatus.EXHAUSTED, _describe(exc)
            logger.warning("run.exhausted", run_id=run_id, agent_id=agent.id)
        except asyncio.CancelledError:
            # Recorded *and* re-raised. ``CancelledError`` descends from ``BaseException``,
            # so without this clause a cancelled run would skip every handler and be
            # finished with the default state — which is why it is named. And swallowing
            # it tells whoever cancelled the task that it finished by itself, leaving them
            # waiting on a cancellation that never arrives. The terminal write still
            # happens: ``finally`` runs before the exception continues on its way.
            status, error = RunStatus.CANCELLED, None
            logger.warning("run.cancelled", run_id=run_id, agent_id=agent.id)
            raise
        except Exception as exc:
            # Blind on purpose: a terminal state is mandatory, so there is no exception
            # this executor is entitled to let past without recording one first.
            status, error = RunStatus.FAILED, _describe(exc)
            logger.exception("run.failed", run_id=run_id, agent_id=agent.id)
        finally:
            # Deliberately not shielded. ``asyncio.shield`` would carry this write past a
            # second cancellation, but it does so by detaching it into a task the caller
            # stops awaiting — and the store borrows the caller's database session, which
            # is closed the moment this coroutine returns, so the shielded write would run
            # against a session being torn down under it. A single cancellation is
            # delivered once and leaves this ``await`` free to complete, which is the case
            # Phase 1 has: nothing calls ``Task.cancel`` twice, and a Celery revoke kills
            # the process outright, where no shield would help either.
            await self._store.finish(run_id, status, output=output, error=error)

    async def _publish(self, run_id: str, event: AgentEvent) -> None:
        """Publish one event to the live view, treating the bus as best effort.

        The step is already durable when this runs. The bus only feeds the timeline an
        operator may or may not have open, and that timeline replays from the database on
        reload — so letting a Redis hiccup out of here would end a run as failed whose
        work is complete and stored, trading the whole run for one frame of a view that
        can rebuild itself. The plan did not decide this; the asymmetry does.

        ``Exception``, not ``BaseException``: a cancellation delivered while publishing is
        the run being stopped, and it has to keep going.
        """
        try:
            await self._bus.publish(run_id, event)
        except Exception:
            logger.warning("run.publish_failed", run_id=run_id, exc_info=True)

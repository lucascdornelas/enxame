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

The second guarantee is that a run executes once. Delivery is not exactly-once — a task
whose worker was killed is redelivered, and a broker may deliver a message twice by itself
— and a run executed twice appends a second history to the first and pays the provider
again for it. ``claim`` is the whole of the defence: it is a transition, not a status
update, and everything after it in ``execute`` runs on the strength of having won it.
"""

from __future__ import annotations

import asyncio
import uuid
from typing import Any, Protocol, runtime_checkable

import structlog

from enxame.domain.events import AgentEvent, StepType
from enxame.domain.models import (
    AGENT_ACTIVE,
    SOFT_TIME_LIMIT_EXCEEDED,
    Agent,
    RunStatus,
    refusal_for,
)
from enxame.domain.pricing import price_for
from enxame.domain.protocols import AgentRuntime, EventBus
from enxame.graph.builder import IterationLimitExceeded

logger = structlog.get_logger(__name__)


@runtime_checkable
class RunStore(Protocol):
    """Everything a run needs written down, named where it is used rather than in
    ``domain.protocols``: this is the executor's port, and the SQLAlchemy implementation
    satisfies it structurally without importing it.

    ``runtime_checkable``, like every protocol in ``domain.protocols``, and for the same
    reason: nothing imports this class, so structural drift between it and the store the
    worker actually runs is invisible until a run fails in production. The only thing that
    can notice is a test that asks.
    """

    async def load(self, run_id: str) -> tuple[Agent, str]: ...

    async def claim(self, run_id: str) -> bool:
        """Move a pending run to ``running``, reporting whether this caller won it.

        ``False`` means another delivery of the same run got there first, or the run is
        already finished. It is an ordinary outcome, not a failure.
        """
        ...

    async def add_step(
        self, run_id: str, event: AgentEvent, parent_step_id: uuid.UUID | None = None
    ) -> tuple[int, uuid.UUID]:
        """Append the event, answering the ordinal and the key it was stored under.

        The ordinal is returned rather than discarded because the SSE stream needs it: it
        subscribes to the live bus before reading the stored history, which trades a lost
        event for a duplicated one, and the ordinal the INSERT computed is the only key
        that tells a duplicate from a new step. A count kept by the reader is not — it
        diverges from the maximum for ever after one rejected insert or one deleted row.

        The id is returned because a delegation's children are written under it, and it is
        assigned by the same statement: there is no moment between the two at which the
        caller could go and look it up.
        """
        ...

    async def accumulate_usage(self, run_id: str, event: AgentEvent, model: str) -> None: ...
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

    def __init__(
        self,
        *,
        store: RunStore,
        bus: EventBus,
        runtime: AgentRuntime,
        soft_time_limit_exceptions: tuple[type[BaseException], ...] = (),
    ) -> None:
        """``soft_time_limit_exceptions`` is injected, and the injection is the point.

        The exception that means "this run outlived ``RUN_SOFT_TIME_LIMIT``" is Celery's
        ``SoftTimeLimitExceeded``, and this package may not import Celery — nothing under
        ``services`` knows what a broker is, which is what lets these tests run without one.
        Phase 1's version of this handler lived in the task module instead and was dead code:
        the exception derives from ``Exception``, so the broad handler below caught it first,
        and the error code the design names (§5.6) never appeared in a single row.

        So the worker's composition root passes the type in, and the empty default means an
        executor built anywhere else simply has no such clause — ``except ()`` matches
        nothing.
        """
        self._store = store
        self._bus = bus
        self._runtime = runtime
        self._soft_time_limit_exceptions = soft_time_limit_exceptions

    async def execute(self, run_id: str, *, messages: list[Any] | None = None) -> None:
        try:
            agent, user_input = await self._store.load(run_id)
        except Exception as exc:
            # Recorded and re-raised. Loading is the one thing that happens before the run
            # is this executor's, so a run whose agent row is gone would otherwise sit in
            # ``pending`` with nothing left that will ever terminate it — invisible, since
            # ``pending`` is what a run that is merely queued looks like. Re-raised because
            # the caller is a Celery task and a run that could not be loaded is a failure
            # worth seeing in the worker's log as well as in the row.
            logger.exception("run.load_failed", run_id=run_id)
            await self._store.finish(run_id, RunStatus.FAILED, error=_describe(exc))
            raise

        # Claimed before the agent's status is looked at, not after. The refusal below is a
        # write like any other, and a second delivery arriving at a run that has already
        # finished would overwrite its recorded answer with ``agent_paused`` — the agent
        # having been paused in the meantime is exactly when that happens. Past this line
        # the run belongs to this delivery, and every write that follows is entitled.
        if not await self._store.claim(run_id):
            logger.warning("run.not_claimed", run_id=run_id, agent_id=agent.id)
            return

        # ``!= "active"`` rather than ``== "paused"``. Phase 4 is the day the comment here
        # anticipated: ``archived`` is a third status, and the gate did not have to change to
        # cover it — only the word it records, which ``refusal_for`` decides.
        if agent.status != AGENT_ACTIVE:
            # The gate is unchanged; the word recorded on the run follows the status. A run
            # refused by an archived agent that says ``agent_paused`` sends whoever reads it
            # looking for a pause nobody applied.
            await self._store.finish(run_id, RunStatus.FAILED, error=refusal_for(agent.status))
            return

        # Failure is the default, and success is written only by the path that reached the
        # end of the stream. The other way round — starting at ``succeeded`` — every
        # exception not named below arrives at the ``finally`` unnoticed: ``KeyboardInterrupt``,
        # ``SystemExit``, an ``except`` clause someone deletes later. Each of them would
        # record a killed run as having answered, with an empty answer.
        # Once per run, where the agent is in hand and the model can be named. The
        # alternative — warning from the accumulator — fires once per event, so a single
        # unpriced run would fill the log with one line per step, all saying the same thing.
        #
        # Reported rather than refused: an unpriced model is this deployment's price table
        # being out of date, which is nobody's fault at the moment of the run and not a
        # reason to stop one. What the operator gets is a run that shows zero cost and a log
        # line saying why, instead of a zero they would read as free.
        #
        # Every subagent's model too, because a delegation's cost lands on this run: an
        # unpriced subagent is a coordinator whose total is quietly short by whatever the
        # delegation actually cost, and the coordinator's own model being priced is exactly
        # what would make that look fine.
        for model in {agent.model, *(sub.agent.model for sub in agent.subagents)}:
            if price_for(model) is None:
                logger.warning(
                    "run.model_not_priced", run_id=run_id, agent_id=agent.id, model=model
                )

        status = RunStatus.FAILED
        output: str | None = None
        error: str | None = "the run ended without reporting an outcome"

        # Which stored step each delegation was written as, keyed by the id of the tool call
        # that made it. This is the whole of D1: the runtime knows a child belongs to a call
        # and the database knows steps by their key, and this executor is the only thing that
        # ever sees both. Local to one execution, because the ids are the provider's and are
        # unique per reply rather than per process.
        delegations: dict[str, uuid.UUID] = {}

        try:
            async for event in self._runtime.stream(agent, user_input, run_id, messages=messages):
                # The stored step's ordinal and key travel with the published event. A copy
                # rather than an assignment: the event belongs to the runtime that yielded it,
                # and the store has already read the version without them — mutating it here
                # would make what was written depend on when each side happened to look.
                parent = delegations.get(event.parent_ref) if event.parent_ref else None
                ordinal, step_id = await self._store.add_step(run_id, event, parent)
                if event.type is StepType.DELEGATION:
                    delegations[str(event.payload.get("tool_use_id"))] = step_id
                await self._publish(
                    run_id,
                    event.model_copy(
                        update={"ordinal": ordinal, "id": step_id, "parent_step_id": parent}
                    ),
                )
                # ``event.model`` first, and it is set only on a subagent's steps (D9). A
                # delegation's tokens are added to this run — §5.2 — but they were bought
                # from whichever model the subagent runs on, and pricing a cheaper model's
                # tokens at the coordinator's rate is a figure the provider never charged.
                await self._store.accumulate_usage(run_id, event, event.model or agent.model)
            status, output, error = RunStatus.SUCCEEDED, self._runtime.final_output, None
        except IterationLimitExceeded as exc:
            # Not a failure: the agent worked up to the ceiling it was given. The message
            # names that ceiling, which nothing else in the run's row records.
            status, error = RunStatus.EXHAUSTED, _describe(exc)
            logger.warning("run.exhausted", run_id=run_id, agent_id=agent.id)
        except self._soft_time_limit_exceptions:
            # Named before the broad clause below, which is the whole reason this exists: the
            # exception derives from ``Exception``, so the order is what decides whether the
            # run records ``soft_time_limit_exceeded`` or the exception's type name.
            #
            # Not re-raised. The run's row is the answer to "what happened", and it now says
            # so; letting it out would fail the Celery task as well, which adds nothing and
            # would stop the chaining task being published for a run that did reach a
            # terminal state. The hard limit is still there for a task that ignores this.
            status, error = RunStatus.FAILED, SOFT_TIME_LIMIT_EXCEEDED
            logger.warning("run.soft_time_limit", run_id=run_id, agent_id=agent.id)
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

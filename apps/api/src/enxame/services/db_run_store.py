"""The run store the worker writes through: ``RunStore`` over SQLAlchemy.

Mostly this is ``RunRepository`` with the executor's vocabulary — string ids in, domain
objects out, one commit per call so that a run's history is readable while it is still
being written. Three things here are decisions rather than delegation.

``claim`` is a conditional UPDATE, and its result is load-bearing: it is what stops a
redelivered task from executing a run a second time. See ``db.repositories._claim_update``.

``finish`` rolls the session back before it writes. It is the executor's ``finally``, so it
runs on the path where a database error just aborted the transaction — and on PostgreSQL
every further statement in an aborted transaction fails until it is rolled back. Without
the rollback the terminal write raises ``PendingRollbackError`` and the run stays
``running``, which is precisely the invariant (I3) the ``finally`` exists to uphold. The
rollback discards nothing on any other path: every method here commits, so at the moment
``finish`` is called there is no work in flight that a rollback could throw away.

``finish`` also tolerates a run row that is not there, where the other methods raise. It is
the last write of the run's life and the exception it would raise would replace whatever
sent the executor into the ``finally`` — losing the real failure to report a second one
about a row nothing can write to anyway.

What none of this covers: a worker that dies without reaching ``finish`` leaves the run
``running``, and because ``claim`` only matches a *pending* run, every redelivery of that
task then refuses it. The run is stuck until a human moves it. That is the deliberate half
of the trade — refusing is the only answer that cannot double-charge a run — and the
missing half is a sweep over stale ``running`` rows, which Phase 1 does not have. Nothing
writes ``RunStatus.CANCELLED`` either: revoking a task kills the process, and the process
is what would have recorded it.
"""

from __future__ import annotations

import uuid

import structlog
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.models import RunRow
from enxame.db.repositories import AgentRepository, RunRepository, to_agent
from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, RunStatus

logger = structlog.get_logger(__name__)


class DbRunStore:
    """Reads and writes one run through a session it borrows from the caller."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session
        self._runs = RunRepository(session)
        self._agents = AgentRepository(session)

    async def _require(self, run_id: str) -> RunRow:
        """The run's row, or a ``LookupError`` naming what is missing.

        ``RunRepository.get`` answers ``RunRow | None`` and every repository method below
        takes a ``RunRow``; passing the ``None`` straight through turns a deleted run into
        an ``AttributeError`` about ``status`` somewhere inside the data layer.
        """
        run = await self._runs.get(uuid.UUID(run_id))
        if run is None:
            raise LookupError(f"run not found: {run_id}")
        return run

    async def load(self, run_id: str) -> tuple[Agent, str]:
        run = await self._require(run_id)
        agent_row = await self._agents.get_row(run.agent_id)
        if agent_row is None:
            raise LookupError(f"agent not found: {run.agent_id}")
        return to_agent(agent_row), run.input

    async def claim(self, run_id: str) -> bool:
        claimed = await self._runs.claim(uuid.UUID(run_id))
        # Committed either way. A claim that matched no row still opened a transaction —
        # SQLAlchemy begins one on the first statement — and leaving it open would hold a
        # connection for a task that is about to return.
        await self._session.commit()
        return claimed

    async def add_step(
        self, run_id: str, event: AgentEvent, parent_step_id: uuid.UUID | None = None
    ) -> tuple[int, uuid.UUID]:
        """Append the step, answering both of the keys the caller cannot work out itself.

        The ordinal orders and deduplicates; the id identifies, and a delegation's children
        point at it — ``run_steps.parent_step_id`` is a foreign key to a row, not a position.
        """
        step = await self._runs.add_step(uuid.UUID(run_id), event, parent_step_id)
        # Read off the returned row before the commit, not after. The session factory sets
        # ``expire_on_commit=False`` today, so both orders work — but only this one keeps
        # working if it is ever turned back on, where the attribute would otherwise be
        # expired and re-fetched with a SELECT, or raise on a session already closed.
        ordinal, step_id = step.ordinal, step.id
        await self._session.commit()
        return ordinal, step_id

    async def accumulate_usage(self, run_id: str, event: AgentEvent, model: str) -> None:
        """``model`` is the executor's, not this store's, and that is the cheap answer.

        Pricing needs to know which model produced the tokens, and the run's row carries
        only ``agent_id``. Reading the agent here would be one extra query per event — per
        *step*, on every run — to re-fetch a value the caller already holds, because it
        loaded the agent before the run began.
        """
        run = await self._require(run_id)
        await self._runs.accumulate_usage(run, event, model)
        await self._session.commit()

    async def finish(
        self, run_id: str, status: RunStatus, output: str | None = None, error: str | None = None
    ) -> None:
        await self._session.rollback()
        run = await self._runs.get(uuid.UUID(run_id))
        if run is None:
            logger.warning("run.finish_without_row", run_id=run_id, status=str(status))
            return
        # ``str(status)`` rather than the enum: the column is text, and a ``StrEnum`` is a
        # ``str`` only for as long as it derives from one.
        written = await self._runs.finish(run.id, str(status), output=output, error=error)
        await self._session.commit()
        if not written:
            # The run reached a terminal state without this executor writing it, which is
            # what a cancellation is: the API records ``cancelled`` and revokes the task, and
            # what arrives here afterwards is the ``finally`` of a worker being killed. Worth
            # one line, because the alternative reading — a run finishing twice — is not
            # something a reader should have to infer from silence.
            logger.info("run.finish_declined", run_id=run_id, status=str(status))

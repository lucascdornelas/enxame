"""The step reader the transform executor reads through: ``StepReader`` over SQLAlchemy.

Named for ``db_run_store`` next door, and the same kind of thing — a port declared beside
its consumer, satisfied here without importing it. What differs is where the session comes
from, and the difference is the whole reason this file exists rather than another method
on ``DbRunStore``.

**A factory, not a borrowed session.** Every other store in this package takes the
caller's session, which is right when the caller owns a unit of work. This one is called
from inside the graph, and LangGraph's ``ToolNode`` runs a reply's tool calls
*concurrently*: two ``transform`` calls in one reply would then issue two statements on
one ``AsyncSession``, which is not safe for concurrent use and answers with
``IllegalStateChangeError`` from somewhere inside SQLAlchemy — naming nothing that leads
back to a tool node. Worse, the session the executor would borrow is the one the run
executor is writing steps through, so the failure would take the run down with it.

Opening a short session per call costs one checkout from the pool and removes the whole
class of problem. The read is a single statement with no transaction to hold open.
"""

from __future__ import annotations

import uuid
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from enxame.db.repositories import RunRepository


class DbStepReader:
    """Reads one stored step, in a session of its own."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def payload_at(self, run_id: str, ordinal: int) -> dict[str, Any] | None:
        """The payload of ``ordinal`` in ``run_id``, or ``None`` when there is no such step.

        ``None`` covers both "no step with that ordinal" and "that step belongs to another
        run", and collapsing them is deliberate: they are the same fact to the agent, which
        can only respond by correcting the ordinal, and keeping them apart would let a tool
        report whether some other run has a step 3.

        A malformed id is also ``None`` rather than an exception. The ordinal comes from
        the model and the run id from this process, so a bad ``UUID`` here would be our
        bug — but it would surface as a crashed run, and the executor's contract is that a
        transform reports rather than raises.
        """
        try:
            run_uuid = uuid.UUID(run_id)
        except ValueError:
            return None

        async with self._session_factory() as session:
            return await RunRepository(session).step_payload(run_uuid, ordinal)

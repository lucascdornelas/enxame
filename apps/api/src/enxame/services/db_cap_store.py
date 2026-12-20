"""The cap store the ceiling service writes through: ``CapStore`` over SQLAlchemy.

A session factory rather than a borrowed session, like ``DbMemoryStore`` and for a related
reason: this runs from ``execute_run`` *after* the run's own session has been closed, so
there is no session to borrow. Each call is its own short transaction, which is also what
keeps a pause from being rolled back by a failure in the read beside it.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from enxame.db.models import AgentRow, RunRow
from enxame.db.repositories import AgentRepository
from enxame.domain.models import MONTHLY_COST_CAP

#: What ``paused_reason`` says when the ceiling did the pausing. Named rather than written at
#: the write site because the interface reads it to decide whether to offer "resume" — an
#: operator resuming a cost pause is making a decision about money, and the screen says so.
COST_CAP_REASON = MONTHLY_COST_CAP


class DbCapStore:
    """Four small transactions: read the state, sum the month, and the two ways to write."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def agent_of(self, run_id: uuid.UUID) -> uuid.UUID | None:
        """Whose ceiling this run counts against, or ``None`` if the run is gone.

        The task is handed a run id — that is what a Celery message carries — and the ceiling
        is a fact about an agent. One column, so the run's input and output are not read to
        answer a question about its owner.
        """
        async with self._session_factory() as session:
            result = await session.execute(select(RunRow.agent_id).where(RunRow.id == run_id))
            return result.scalar_one_or_none()

    async def cap_state(
        self, agent_id: uuid.UUID
    ) -> tuple[Decimal | None, str, str | None, str | None]:
        """The ceiling and the three things that decide what to do about it, read at once.

        Four columns rather than the row, because the row carries a memory summary that can
        be kilobytes of prompt and is of no interest here — this runs after every run of
        every agent.
        """
        async with self._session_factory() as session:
            result = await session.execute(
                select(
                    AgentRow.monthly_cap_cents,
                    AgentRow.status,
                    AgentRow.cap_warned_month,
                    AgentRow.cap_override_month,
                ).where(AgentRow.id == agent_id)
            )
            row = result.one_or_none()

        if row is None:
            # The agent was deleted between the run finishing and this query. Nothing to
            # enforce and nothing wrong: reported as "no ceiling", which is true of an agent
            # that no longer exists.
            return None, "", None, None
        cap, status, warned, override = row
        return (None if cap is None else Decimal(cap)), status, warned, override

    async def month_to_date_cents(
        self, agent_id: uuid.UUID, start: datetime, end: datetime
    ) -> Decimal:
        async with self._session_factory() as session:
            agent = await AgentRepository(session).get_row(agent_id)
            ws_id = getattr(agent, "workspace_id", None)
            return await AgentRepository(session).month_to_date_cents(
                agent_id, start, end, workspace_id=ws_id
            )

    async def pause_for_cost(self, agent_id: uuid.UUID, month: str) -> None:
        """Pause the agent, and record the month so a resume can be about *this* month.

        Conditional on the agent still being active, in the statement rather than in Python:
        between the read above and this write an operator may have paused it by hand with a
        reason of their own, and overwriting that would replace what they wrote with a
        sentence about money.
        """
        async with self._session_factory() as session:
            await session.execute(
                update(AgentRow)
                .where(AgentRow.id == agent_id, AgentRow.status == "active")
                .values(status="paused", paused_reason=COST_CAP_REASON, cap_warned_month=month)
            )
            await session.commit()

    async def mark_warned(self, agent_id: uuid.UUID, month: str) -> None:
        async with self._session_factory() as session:
            await session.execute(
                update(AgentRow).where(AgentRow.id == agent_id).values(cap_warned_month=month)
            )
            await session.commit()

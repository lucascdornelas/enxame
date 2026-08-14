"""The memory store the summariser writes through: ``MemoryStore`` over SQLAlchemy.

A session factory rather than a borrowed session, and here the reason is time: a model call
sits between ``source`` and ``save``. Holding a session across it would keep a pooled
connection checked out and a transaction open for the length of somebody else's HTTP request,
on a task that runs after every successful run of every agent.

The three calls are three transactions, and that is correct rather than merely convenient.
The read decides what to summarise, the write is conditional on what the read saw — the
optimistic lock is what makes that safe without a transaction spanning the model call — and
the charge lands on a different table for a different reason.
"""

from __future__ import annotations

import uuid
from decimal import Decimal

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from enxame.db.repositories import AgentRepository, RunRepository
from enxame.services.memory import MemorySource


class DbMemoryStore:
    """Reads what to summarise and writes the result, each in a session of its own."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def source(self, run_id: str) -> MemorySource | None:
        async with self._session_factory() as session:
            row = await AgentRepository(session).memory_source(uuid.UUID(run_id))

        if row is None:
            return None
        if not (row.output or "").strip():
            # A run that succeeded without saying anything. Nothing to fold in, and asking a
            # model to summarise an empty answer spends tokens to be told so.
            return None

        return MemorySource(
            agent_id=str(row.id),
            provider=row.provider,
            summary=row.memory_summary,
            summary_runs=row.memory_summary_runs,
            run_input=row.input,
            run_output=row.output,
        )

    async def save(self, agent_id: str, summary: str, expected_runs: int) -> bool:
        async with self._session_factory() as session:
            saved = await AgentRepository(session).save_memory(
                uuid.UUID(agent_id), summary, expected_runs
            )
            # Committed either way: a conditional UPDATE that matched no row still opened a
            # transaction, and leaving it open holds a connection for a task about to return.
            await session.commit()
            return saved

    async def charge(self, run_id: str, cost_cents: Decimal) -> None:
        async with self._session_factory() as session:
            await RunRepository(session).add_cost(uuid.UUID(run_id), cost_cents)
            await session.commit()

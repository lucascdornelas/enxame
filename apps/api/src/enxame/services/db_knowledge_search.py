"""The chunk search the graph reads through: ``ChunkSearch`` over SQLAlchemy.

A factory rather than a borrowed session, for the reason ``db_step_reader`` gives at length:
this is called from inside the graph, and LangGraph's ``ToolNode`` runs a reply's tool calls
*concurrently*. Two tools in one reply sharing an ``AsyncSession`` is not safe, and the
session an executor would borrow is the one the run executor is writing steps through — so
the failure would take down the run rather than the search.

One short session per call, one statement, no transaction held open.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from enxame.db.repositories import ChunkRepository
from enxame.domain.models import Hit


class DbChunkSearch:
    """Reads the nearest passages, in a session of its own."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def nearest(
        self,
        *,
        dim: int,
        base_ids: list[str],
        vector: list[float],
        limit: int,
        workspace_id: uuid.UUID | None = None,
    ) -> list[Hit]:
        async with self._session_factory() as session:
            return await ChunkRepository(session).nearest(
                dim=dim, base_ids=base_ids, vector=vector, limit=limit, workspace_id=workspace_id
            )

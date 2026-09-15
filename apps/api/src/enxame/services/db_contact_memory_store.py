"""A contact memory store for reading and recording contact-level memories: ContactMemoryWriter."""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from enxame.db.repositories import ContactMemoryRepository, to_contact_memory
from enxame.domain.models import ContactMemory


class DbContactMemoryStore:
    """Reads and records contact memories using a session factory for isolation."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def list_active_memories(
        self,
        workspace_id: uuid.UUID,
        external_contact_id: str,
        limit: int = 50,
    ) -> list[ContactMemory]:
        """Load contact memories ordered newest first."""
        async with self._session_factory() as session:
            repo = ContactMemoryRepository(session)
            page = await repo.list(
                external_contact_id=external_contact_id,
                workspace_id=workspace_id,
                limit=limit,
            )
            return [to_contact_memory(r) for r in page.rows]

    async def record_contact_memory(
        self,
        *,
        workspace_id: uuid.UUID,
        external_contact_id: str,
        fact: str,
        category: str,
        source_run_id: uuid.UUID | None = None,
        channel_id: uuid.UUID | None = None,
    ) -> ContactMemory:
        """Record a newly discovered fact/preference about a contact."""
        async with self._session_factory() as session:
            repo = ContactMemoryRepository(session)
            row = await repo.create(
                workspace_id=workspace_id,
                external_contact_id=external_contact_id,
                fact=fact,
                category=category,
                source_run_id=source_run_id,
                channel_id=channel_id,
            )
            await session.commit()
            return to_contact_memory(row)

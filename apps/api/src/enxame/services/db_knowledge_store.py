"""The knowledge store ingestion writes through: ``KnowledgeStore`` over SQLAlchemy.

Named for ``db_run_store`` next door and the same kind of thing — a port declared beside its
consumer, satisfied here without importing it. What differs is where the session comes from,
and the difference is the reason this is a factory like ``db_step_reader``'s rather than a
borrowed session like ``db_run_store``'s.

**A session per call, because of what happens between the calls.** Ingestion claims a
document, then reads a file, extracts text, and embeds every passage — minutes, on a large
PDF against a hosted provider — and only then writes. A session held across that keeps a
pooled connection checked out and an open transaction on the document's row for the whole
time, so a handful of concurrent ingestions exhaust the pool while doing nothing but waiting
on someone else's HTTP.

It also makes ``mark_failed`` work on the path that needs it most. The failure that sends the
executor there may be a database error, and on PostgreSQL every further statement in an
aborted transaction fails until it is rolled back; a fresh session has nothing to roll back,
so the terminal status is written where a shared session would have raised
``PendingRollbackError`` and left the document in ``processing`` for ever.

The cost is that the claim commits separately from the chunks, which is correct: they are
different decisions taken minutes apart, and a claim that is not durable until the ingestion
finishes is not a claim.
"""

from __future__ import annotations

import uuid

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from enxame.db.repositories import DocumentRepository
from enxame.services.knowledge import Chunk, IngestionTarget


class DbKnowledgeStore:
    """Claims a document, stores its chunks, records its failure — each in its own session."""

    def __init__(self, session_factory: async_sessionmaker[AsyncSession]) -> None:
        self._session_factory = session_factory

    async def claim(self, document_id: str) -> IngestionTarget | None:
        document_uuid = uuid.UUID(document_id)
        async with self._session_factory() as session:
            row = await DocumentRepository(session).claim(document_uuid)
            # Committed either way. A claim that matched no row still opened a transaction —
            # SQLAlchemy begins one on the first statement — and leaving it open would hold a
            # connection for a task that is about to return.
            await session.commit()

        if row is None:
            return None
        return IngestionTarget(
            document_id=document_id,
            filename=row.filename,
            storage_path=row.storage_path,
            embedding_provider=row.embedding_provider,
            embedding_model=row.embedding_model,
            embedding_dim=row.embedding_dim,
        )

    async def store_chunks(self, target: IngestionTarget, chunks: list[Chunk]) -> None:
        """The chunks and the ``ready`` status, in one transaction.

        One commit, at the end, and that is the whole point of writing them together: a
        document that read ``ready`` while its chunks were still arriving would answer
        searches from half of itself, which looks like it worked.
        """
        payload = [
            {
                "ordinal": chunk.ordinal,
                "content": chunk.content,
                "token_count": chunk.token_count,
                "embedding": chunk.embedding,
            }
            for chunk in chunks
        ]
        async with self._session_factory() as session:
            await DocumentRepository(session).replace_chunks(
                uuid.UUID(target.document_id), target.embedding_dim, payload
            )
            await session.commit()

    async def mark_failed(self, document_id: str, error: str) -> None:
        async with self._session_factory() as session:
            await DocumentRepository(session).mark_failed(uuid.UUID(document_id), error)
            await session.commit()

"""The knowledge schema, against the database that enforces it.

Everything here is Postgres's rather than Python's: a ``CHECK`` that refuses a dimension
with no table behind it, a ``RESTRICT`` that refuses to strip a capability from an agent, a
``CASCADE`` that takes a document's chunks with it, and a ``vector`` column that has to
round-trip its floats. None of it can be asserted against a double — a double would report
the guarantee it was written to report.

The HNSW index is checked too, and by operator class rather than by existence. An index
built for the wrong one is not an error and is not used: the search still answers, correctly
and by sequential scan, which is the failure mode that hides longest.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select, text
from sqlalchemy.exc import IntegrityError

from enxame.db.base import get_session_factory
from enxame.db.models import (
    CHUNK_ROWS,
    EMBEDDING_DIMS,
    AgentKnowledgeBaseRow,
    AgentRow,
    DocumentRow,
    KnowledgeBaseRow,
)

pytestmark = pytest.mark.integration


def a_base(**overrides) -> KnowledgeBaseRow:
    fields = {
        "name": f"base_{uuid.uuid4().hex[:10]}",
        "description": "Operational runbooks. Search it for how a process is meant to go.",
        "embedding_provider": "fastembed",
        "embedding_model": "intfloat/multilingual-e5-small",
        "embedding_dim": 384,
    }
    fields.update(overrides)
    return KnowledgeBaseRow(**fields)


def a_document(base_id: uuid.UUID, **overrides) -> DocumentRow:
    fields = {
        "knowledge_base_id": base_id,
        "filename": "runbook.md",
        "content_type": "text/markdown",
        "size_bytes": 2048,
        "storage_path": f"/data/files/{uuid.uuid4()}",
    }
    fields.update(overrides)
    return DocumentRow(**fields)


async def test_a_base_a_document_and_a_chunk_can_be_stored_and_read_back() -> None:
    """The happy path end to end, including the vector itself.

    The embedding is the column nothing else in this schema resembles: a fixed-width float
    array with its own wire format. Read through the mapped column, which is the path
    production takes and the only one that decodes it — the codec is registered on the
    ``Vector`` *type*, so a raw ``text()`` query gets pgvector's literal back as a string
    (``'[0.5,0.5,…]'``) and every later comparison is against text that merely looks right.
    """
    chunk_row = CHUNK_ROWS[384]

    async with get_session_factory()() as session:
        base = a_base()
        session.add(base)
        await session.flush()
        document = a_document(base.id)
        session.add(document)
        await session.flush()
        session.add(
            chunk_row(
                document_id=document.id,
                ordinal=0,
                content="Restart the worker before touching the queue.",
                token_count=9,
                embedding=[0.5] * 384,
            )
        )
        await session.commit()
        document_id = document.id

    async with get_session_factory()() as session:
        stored = (
            await session.execute(select(chunk_row).where(chunk_row.document_id == document_id))
        ).scalar_one()

        assert len(stored.embedding) == 384
        assert stored.embedding[0] == pytest.approx(0.5)
        assert stored.content == "Restart the worker before touching the queue."
        assert stored.token_count == 9


async def test_a_dimension_with_no_table_behind_it_is_refused_at_the_write() -> None:
    """The constraint §4.5 does not ask for, and the reason it is here.

    ``embedding_dim`` is what every reader resolves a *table name* from. Unconstrained, a
    base holding 1024 is accepted quietly and surfaces as "relation chunks_1024 does not
    exist" from inside a search — a message about the schema for a fault in a row.
    """
    async with get_session_factory()() as session:
        session.add(a_base(embedding_dim=1024))
        with pytest.raises(IntegrityError, match="ck_knowledge_bases_embedding_dim"):
            await session.commit()


async def test_a_document_status_outside_the_four_is_refused() -> None:
    """Text with a ``CHECK`` rather than an enum, and it has to bite like one."""
    async with get_session_factory()() as session:
        base = a_base()
        session.add(base)
        await session.flush()
        session.add(a_document(base.id, status="halfway"))
        with pytest.raises(IntegrityError, match="ck_documents_status"):
            await session.commit()


async def test_deleting_a_base_an_agent_lists_is_refused() -> None:
    """``RESTRICT``, the same choice ``agent_tools`` makes about a tool.

    Cascading instead would strip a capability from the agent in silence, and the agent
    would go on describing a search it can no longer perform.
    """
    async with get_session_factory()() as session:
        agent = AgentRow(name=f"reader_{uuid.uuid4().hex[:10]}", objective="Answer from the docs.")
        base = a_base()
        session.add_all([agent, base])
        await session.flush()
        session.add(AgentKnowledgeBaseRow(agent_id=agent.id, knowledge_base_id=base.id))
        await session.commit()
        base_id = base.id

    async with get_session_factory()() as session:
        stored = await session.get(KnowledgeBaseRow, base_id)
        assert stored is not None
        await session.delete(stored)
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_deleting_a_document_takes_its_chunks_with_it() -> None:
    """``CASCADE`` here, unlike the base above, and the asymmetry is the point.

    A chunk has no meaning without the document it was cut from — it is derived data, not
    history — so leaving it would leave a searchable fragment of a file nobody can open.
    """
    chunk_row = CHUNK_ROWS[384]

    async with get_session_factory()() as session:
        base = a_base()
        session.add(base)
        await session.flush()
        document = a_document(base.id)
        session.add(document)
        await session.flush()
        session.add_all(
            chunk_row(
                document_id=document.id,
                ordinal=n,
                content=f"chunk {n}",
                token_count=3,
                embedding=[0.1] * 384,
            )
            for n in range(3)
        )
        await session.commit()
        document_id = document.id

    async with get_session_factory()() as session:
        stored = await session.get(DocumentRow, document_id)
        assert stored is not None
        await session.delete(stored)
        await session.commit()

    async with get_session_factory()() as session:
        remaining = (
            await session.execute(
                text("SELECT count(*) FROM chunks_384 WHERE document_id = :id"),
                {"id": document_id},
            )
        ).scalar_one()

    assert remaining == 0


async def test_the_same_ordinal_cannot_be_written_twice_for_one_document() -> None:
    """Reprocessing deletes a document's chunks and writes them again.

    The pair is what makes a half-finished reprocess collide rather than leave the base with
    two copies of the same passage — which a search would then return twice.
    """
    chunk_row = CHUNK_ROWS[384]

    async with get_session_factory()() as session:
        base = a_base()
        session.add(base)
        await session.flush()
        document = a_document(base.id)
        session.add(document)
        await session.flush()
        session.add_all(
            chunk_row(
                document_id=document.id,
                ordinal=0,
                content=f"copy {n}",
                token_count=2,
                embedding=[0.2] * 384,
            )
            for n in range(2)
        )
        with pytest.raises(IntegrityError, match="uq_chunks_384_ordinal"):
            await session.commit()


@pytest.mark.parametrize("dim", EMBEDDING_DIMS)
async def test_every_dimension_has_a_table_and_a_cosine_hnsw_index(dim: int) -> None:
    """Checked by operator class, not by existence.

    An index built for L2 while §5.4.2 ranks by cosine distance is not an error and is not
    used: the search answers correctly, by sequential scan, and the only symptom is that it
    gets slower as the base grows.
    """
    async with get_session_factory()() as session:
        definition = (
            await session.execute(
                text("SELECT indexdef FROM pg_indexes WHERE indexname = :name"),
                {"name": f"idx_chunks_{dim}_embedding"},
            )
        ).scalar_one()

    assert "USING hnsw" in definition
    assert "vector_cosine_ops" in definition

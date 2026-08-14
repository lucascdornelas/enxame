"""Ingestion against the database that stores it.

What cannot be asserted with a double lives here: the conditional claim, which is a race
between two UPDATEs and is settled by Postgres rather than by Python; the transaction that
carries a document's chunks and its ``ready`` status together; and the vectors themselves,
which pass through pgvector's own wire format on the way in and out.

The embedder is still a fake — loading real weights to prove that a float array survives a
round trip would put a 200 MB download in the suite, and the model has nothing to do with
what is being checked.
"""

from __future__ import annotations

import uuid

import pytest
from sqlalchemy import select

from enxame.db.base import get_session_factory
from enxame.db.models import CHUNK_ROWS, DocumentRow, KnowledgeBaseRow
from enxame.services.db_knowledge_store import DbKnowledgeStore
from enxame.services.knowledge import Chunk, ingest_document

pytestmark = pytest.mark.integration

DIM = 384


class FakeFiles:
    def __init__(self, data: bytes) -> None:
        self._data = data

    async def read(self, path: str) -> bytes:
        return self._data


class FakeEmbedder:
    """One vector per passage, each carrying its passage's length in the first position."""

    dimensions = DIM

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [[float(len(text))] + [0.1] * (DIM - 1) for text in texts]

    async def embed_query(self, text: str) -> list[float]:  # pragma: no cover - unused here
        return [0.0] * DIM


async def a_document(status: str = "pending") -> tuple[uuid.UUID, uuid.UUID]:
    """A base and a pending document in it, committed. Answers both ids."""
    async with get_session_factory()() as session:
        base = KnowledgeBaseRow(
            name=f"base_{uuid.uuid4().hex[:10]}",
            description="Operational runbooks.",
            embedding_provider="fastembed",
            embedding_model="a-model",
            embedding_dim=DIM,
        )
        session.add(base)
        await session.flush()
        document = DocumentRow(
            knowledge_base_id=base.id,
            filename="runbook.md",
            content_type="text/markdown",
            size_bytes=64,
            storage_path=f"{uuid.uuid4()}.md",
            status=status,
        )
        session.add(document)
        await session.commit()
        return base.id, document.id


async def read_document(document_id: uuid.UUID) -> DocumentRow:
    async with get_session_factory()() as session:
        stored = await session.get(DocumentRow, document_id)
        assert stored is not None
        return stored


async def test_claiming_moves_the_document_and_answers_how_to_ingest_it() -> None:
    """The file to read and the model to read it with arrive together.

    Joined rather than fetched in two steps: a worker that read them separately could see a
    base whose model changed between the reads and embed a document with one model into the
    table of another.
    """
    _, document_id = await a_document()
    store = DbKnowledgeStore(get_session_factory())

    target = await store.claim(str(document_id))

    assert target is not None
    assert target.filename == "runbook.md"
    assert target.embedding_model == "a-model"
    assert target.embedding_dim == DIM
    assert (await read_document(document_id)).status == "processing"


async def test_a_second_delivery_of_the_same_document_is_refused() -> None:
    """The guard that stops a redelivered task from embedding a file twice.

    ``task_acks_late`` means a worker killed mid-ingestion gets the task back, and without
    the conditional UPDATE both deliveries would embed the whole document — paid for twice on
    a hosted provider — and write two full sets of chunks.
    """
    _, document_id = await a_document()
    store = DbKnowledgeStore(get_session_factory())

    first = await store.claim(str(document_id))
    second = await store.claim(str(document_id))

    assert first is not None
    assert second is None


async def test_a_document_that_is_gone_is_an_ordinary_none() -> None:
    """Deleted between the upload and the worker picking it up. Not a failure to record."""
    store = DbKnowledgeStore(get_session_factory())

    assert await store.claim(str(uuid.uuid4())) is None


async def test_the_chunks_and_the_ready_status_land_together() -> None:
    """One transaction, and the vector survives the round trip.

    A document reading ``ready`` while its chunks were still arriving would answer searches
    from half of itself — which, unlike an empty answer, looks like it worked.
    """
    _, document_id = await a_document()
    store = DbKnowledgeStore(get_session_factory())
    target = await store.claim(str(document_id))
    assert target is not None

    await store.store_chunks(
        target,
        [
            Chunk(ordinal=0, content="first", token_count=2, embedding=[0.25] + [0.1] * (DIM - 1)),
            Chunk(ordinal=1, content="second", token_count=2, embedding=[0.75] + [0.1] * (DIM - 1)),
        ],
    )

    stored = await read_document(document_id)
    assert stored.status == "ready"
    assert stored.chunk_count == 2

    chunk_row = CHUNK_ROWS[DIM]
    async with get_session_factory()() as session:
        chunks = list(
            (
                await session.execute(
                    select(chunk_row)
                    .where(chunk_row.document_id == document_id)
                    .order_by(chunk_row.ordinal)
                )
            ).scalars()
        )

    assert [chunk.content for chunk in chunks] == ["first", "second"]
    assert chunks[0].embedding[0] == pytest.approx(0.25)
    assert chunks[1].embedding[0] == pytest.approx(0.75)


async def test_reprocessing_replaces_the_chunks_rather_than_adding_to_them() -> None:
    """Otherwise every reprocess doubles the base, and a search returns each passage twice."""
    _, document_id = await a_document()
    store = DbKnowledgeStore(get_session_factory())
    target = await store.claim(str(document_id))
    assert target is not None

    await store.store_chunks(
        target,
        [
            Chunk(ordinal=n, content=f"old {n}", token_count=2, embedding=[0.1] * DIM)
            for n in range(3)
        ],
    )
    await store.store_chunks(
        target, [Chunk(ordinal=0, content="new", token_count=1, embedding=[0.2] * DIM)]
    )

    chunk_row = CHUNK_ROWS[DIM]
    async with get_session_factory()() as session:
        contents = list(
            (
                await session.execute(
                    select(chunk_row.content).where(chunk_row.document_id == document_id)
                )
            ).scalars()
        )

    assert contents == ["new"]
    assert (await read_document(document_id)).chunk_count == 1


async def test_a_failure_is_readable_in_the_row_the_operator_opens() -> None:
    _, document_id = await a_document()
    store = DbKnowledgeStore(get_session_factory())
    await store.claim(str(document_id))

    await store.mark_failed(str(document_id), "no text could be extracted")

    stored = await read_document(document_id)
    assert stored.status == "failed"
    assert stored.error == "no text could be extracted"


async def test_a_document_goes_from_pending_to_searchable_chunks() -> None:
    """The whole pipeline over the real store — the one test that exercises the composition.

    Everything below the embedder is production code: the claim, the extraction, the chunker,
    the transaction and the vector column.
    """
    _, document_id = await a_document()
    text = "\n\n".join(f"Paragraph {n} about restarting the worker." for n in range(5))

    await ingest_document(
        str(document_id),
        store=DbKnowledgeStore(get_session_factory()),
        files=FakeFiles(text.encode()),
        embedder_for=lambda provider, model: FakeEmbedder(),
    )

    stored = await read_document(document_id)
    assert stored.status == "ready"
    assert stored.chunk_count >= 1
    assert stored.error is None

    chunk_row = CHUNK_ROWS[DIM]
    async with get_session_factory()() as session:
        chunks = list(
            (
                await session.execute(
                    select(chunk_row)
                    .where(chunk_row.document_id == document_id)
                    .order_by(chunk_row.ordinal)
                )
            ).scalars()
        )

    assert [chunk.ordinal for chunk in chunks] == list(range(len(chunks)))
    # Each vector is the one computed from the passage it is stored beside — the alignment
    # that nothing else would report if it were wrong.
    for chunk in chunks:
        assert chunk.embedding[0] == pytest.approx(float(len(chunk.content)))


async def test_a_pipeline_failure_leaves_a_terminal_status_rather_than_processing() -> None:
    """A document stuck in ``processing`` is refused by every later claim.

    It is the one state nothing recovers from — runs got a sweep in Phase 2, documents have
    none — so the pipeline's blind ``except`` has to reach the row through a session that is
    not the one that just failed.
    """
    _, document_id = await a_document()

    class Broken:
        async def read(self, path: str) -> bytes:
            raise OSError("the volume is gone")

    await ingest_document(
        str(document_id),
        store=DbKnowledgeStore(get_session_factory()),
        files=Broken(),
        embedder_for=lambda provider, model: FakeEmbedder(),
    )

    stored = await read_document(document_id)
    assert stored.status == "failed"
    assert "the volume is gone" in (stored.error or "")

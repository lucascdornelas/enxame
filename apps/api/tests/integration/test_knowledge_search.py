"""Semantic search against the database that ranks it.

Everything asserted here is pgvector's or Postgres's: that the operator ranks by cosine
distance, that the score is the similarity the design defines rather than the distance, that a
document still being processed is invisible, and that a base the agent does not hold is not
searched. None of it can be shown with a double — a double would rank in whatever order it was
written to rank in.

The vectors are hand-built rather than embedded, so the expected order is arithmetic rather
than a property of some model.
"""

from __future__ import annotations

import uuid

import pytest

from enxame.db.base import get_session_factory
from enxame.db.models import CHUNK_ROWS, DocumentRow, KnowledgeBaseRow
from enxame.db.repositories import ChunkRepository
from enxame.domain.models import KnowledgeBaseRef
from enxame.services.db_knowledge_search import DbChunkSearch
from enxame.services.knowledge import KnowledgeSearcher

pytestmark = pytest.mark.integration

DIM = 384


def unit(first: float, second: float) -> list[float]:
    """A vector in the plane of the first two axes, so cosine similarity is readable."""
    return [first, second] + [0.0] * (DIM - 2)


async def a_base_with_chunks(
    passages: list[tuple[str, list[float]]],
    status: str = "ready",
    filename: str = "runbook.md",
    source_run_id: uuid.UUID | None = None,
) -> uuid.UUID:
    """A ready base holding one document with the given passages. Answers the base's id."""
    chunk_row = CHUNK_ROWS[DIM]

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
            filename=filename,
            content_type="text/markdown",
            size_bytes=64,
            storage_path=f"{uuid.uuid4()}.md",
            status=status,
            chunk_count=len(passages),
            source_run_id=source_run_id,
        )
        session.add(document)
        await session.flush()
        session.add_all(
            chunk_row(
                document_id=document.id,
                ordinal=ordinal,
                content=content,
                token_count=4,
                embedding=embedding,
            )
            for ordinal, (content, embedding) in enumerate(passages)
        )
        await session.commit()
        return base.id


async def nearest(base_ids: list[uuid.UUID], vector: list[float], limit: int = 5):
    async with get_session_factory()() as session:
        return await ChunkRepository(session).nearest(
            dim=DIM, base_ids=[str(base_id) for base_id in base_ids], vector=vector, limit=limit
        )


async def test_the_closest_passage_comes_first_and_carries_its_document() -> None:
    """The filename is in the result because otherwise the agent cannot cite its source."""
    base_id = await a_base_with_chunks(
        [("about restarting", unit(1.0, 0.0)), ("about invoices", unit(0.0, 1.0))]
    )

    hits = await nearest([base_id], unit(1.0, 0.0))

    assert [hit.excerpt for hit in hits] == ["about restarting", "about invoices"]
    assert hits[0].document == "runbook.md"


async def test_the_score_is_similarity_rather_than_distance() -> None:
    """``1 - cosine_distance``, as §5.4.2 writes it.

    Returning the distance instead would still order correctly and would invert the floor:
    every weak match would pass 0.3 and every strong one would be dropped.
    """
    base_id = await a_base_with_chunks([("identical", unit(1.0, 0.0))])

    hits = await nearest([base_id], unit(1.0, 0.0))

    assert hits[0].score == pytest.approx(1.0, abs=1e-6)


async def test_a_perpendicular_passage_scores_near_zero() -> None:
    """The other end of the same scale, which is what makes the floor meaningful."""
    base_id = await a_base_with_chunks([("unrelated", unit(0.0, 1.0))])

    hits = await nearest([base_id], unit(1.0, 0.0))

    assert hits[0].score == pytest.approx(0.0, abs=1e-6)


async def test_a_document_that_is_not_ready_is_not_searched() -> None:
    """Its chunks are written, and a half-ingested document must not answer.

    ``store_chunks`` writes the passages and the ``ready`` status in one transaction, so this
    guards the other direction: a document that failed *after* some earlier ingestion left
    rows behind is one whose passages nobody vouched for.
    """
    base_id = await a_base_with_chunks([("about restarting", unit(1.0, 0.0))], status="processing")

    assert await nearest([base_id], unit(1.0, 0.0)) == []


async def test_only_the_bases_the_agent_holds_are_searched() -> None:
    """The isolation between bases, enforced in the ``WHERE`` rather than after the read."""
    mine = await a_base_with_chunks([("mine", unit(1.0, 0.0))])
    other = await a_base_with_chunks([("theirs", unit(1.0, 0.0))], filename="other.md")

    hits = await nearest([mine], unit(1.0, 0.0))

    assert [hit.excerpt for hit in hits] == ["mine"]
    assert other is not None


async def test_two_bases_are_ranked_as_one_list() -> None:
    """One query over the union: the ranking has to interleave, not concatenate."""
    first = await a_base_with_chunks([("far", unit(0.2, 1.0))], filename="a.md")
    second = await a_base_with_chunks([("near", unit(1.0, 0.0))], filename="b.md")

    hits = await nearest([first, second], unit(1.0, 0.0))

    assert [hit.excerpt for hit in hits] == ["near", "far"]


async def test_no_more_than_the_limit_comes_back() -> None:
    base_id = await a_base_with_chunks(
        [(f"passage {n}", unit(1.0, n / 10)) for n in range(8)],
    )

    hits = await nearest([base_id], unit(1.0, 0.0), limit=5)

    assert len(hits) == 5


async def test_searching_no_bases_answers_nothing_rather_than_everything() -> None:
    """An empty ``ANY`` array. A missing ``WHERE`` here would search the whole deployment."""
    await a_base_with_chunks([("somebody else's", unit(1.0, 0.0))])

    assert await nearest([], unit(1.0, 0.0)) == []


async def test_the_floor_drops_a_weak_match_over_the_real_ranking() -> None:
    """The composition, end to end: searcher over ``DbChunkSearch`` over pgvector.

    The floor is a service-layer decision and the scores are the database's, so this is the
    only place both are visible at once — and getting the score's *direction* wrong would
    pass every unit test on either side of the boundary.
    """
    base_id = await a_base_with_chunks(
        [("about restarting", unit(1.0, 0.0)), ("unrelated", unit(0.0, 1.0))]
    )
    base = KnowledgeBaseRef(
        id=str(base_id),
        name="runbooks",
        description="Operational runbooks.",
        embedding_provider="fastembed",
        embedding_model="a-model",
        embedding_dim=DIM,
    )

    class FixedEmbedder:
        dimensions = DIM

        async def embed_query(self, text: str) -> list[float]:
            return unit(1.0, 0.0)

        async def embed_passages(self, texts: list[str]) -> list[list[float]]:
            raise AssertionError("a search embeds a query, never a passage")

    searcher = KnowledgeSearcher(
        chunks=DbChunkSearch(get_session_factory()),
        embedder_for=lambda provider, model: FixedEmbedder(),
    )

    hits = await searcher.search([base], "how do I restart the worker")

    assert [hit.excerpt for hit in hits] == ["about restarting"]


async def test_nearest_carries_source_run_id_for_promoted_documents() -> None:
    """Passages from documents promoted from a run retain source_run_id in search results."""
    source_run_id = uuid.uuid4()
    base_id = await a_base_with_chunks(
        [("promoted fix for timeout issue", unit(1.0, 0.0))],
        filename="Case Fix.md",
        source_run_id=source_run_id,
    )

    hits = await nearest([base_id], unit(1.0, 0.0))

    assert len(hits) == 1
    assert hits[0].document == "Case Fix.md"
    assert hits[0].source_run_id == str(source_run_id)

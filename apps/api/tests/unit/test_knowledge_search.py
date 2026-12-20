"""Tests for semantic search: the constraint that makes it meaningful, and the search itself.

The constraint comes first because it is the least obvious thing in this task. Cosine
distances produced by two different embedding models are not comparable quantities — the
numbers are all between 0 and 1 and none of them is wrong on its own, so a search across two
such bases returns a confidently ordered list whose order means nothing.

The search is driven with a fake chunk store, because what is under test here is which
vector the query is embedded as, which table the search is aimed at, and which hits survive
the floor. Whether pgvector orders correctly is Postgres's business and is covered against a
real one.
"""

from __future__ import annotations

import json
import uuid

import pytest

from enxame.domain.models import Agent, KnowledgeBaseRef, MixedEmbeddingModelsError, one_embedding
from enxame.services.knowledge import (
    MIN_SCORE,
    SEARCH_LIMIT,
    Hit,
    KnowledgeSearcher,
)


def a_base(**overrides) -> KnowledgeBaseRef:
    fields = {
        "id": "kb-1",
        "name": "runbooks",
        "description": "Operational runbooks.",
        "embedding_provider": "fastembed",
        "embedding_model": "a-model",
        "embedding_dim": 384,
    }
    fields.update(overrides)
    return KnowledgeBaseRef(**fields)


# --- The constraint ----------------------------------------------------------------


def test_bases_on_one_model_resolve_to_that_model() -> None:
    provider, model, dim = one_embedding([a_base(), a_base(id="kb-2", name="policies")])

    assert (provider, model, dim) == ("fastembed", "a-model", 384)


def test_two_models_on_one_agent_are_refused_naming_both_bases() -> None:
    """The most important validation of this task and the least evident.

    Nothing fails at search time: both bases answer, the scores are all plausible, and the
    ranking between them is arbitrary. The operator sees an agent that quotes the wrong
    document and has no reason to suspect the embedding model.
    """
    bases = [a_base(), a_base(id="kb-2", name="policies", embedding_model="another-model")]

    with pytest.raises(MixedEmbeddingModelsError) as caught:
        one_embedding(bases)

    message = str(caught.value)
    assert "runbooks" in message
    assert "policies" in message


def test_the_same_model_on_two_providers_is_still_two_models() -> None:
    """Compared by provider *and* model. A hosted and a local model may share a name and
    will not share a vector space."""
    bases = [a_base(), a_base(id="kb-2", name="policies", embedding_provider="openai")]

    with pytest.raises(MixedEmbeddingModelsError):
        one_embedding(bases)


def test_an_agent_with_no_base_has_nothing_to_resolve() -> None:
    assert one_embedding([]) is None


def test_an_agent_carries_its_bases() -> None:
    agent = Agent(id="a-1", name="reader", objective="Answer from the docs.")
    assert agent.knowledge_bases == []


# --- The search --------------------------------------------------------------------


class FakeChunks:
    """Records what it was asked for; answers a fixed ranking."""

    def __init__(self, hits: list[Hit] | None = None) -> None:
        self.calls: list[dict] = []
        self._hits = hits or []

    async def nearest(
        self,
        *,
        dim: int,
        base_ids: list[str],
        vector: list[float],
        limit: int,
        workspace_id: uuid.UUID | None = None,
    ) -> list[Hit]:
        self.calls.append(
            {
                "dim": dim,
                "base_ids": base_ids,
                "vector": vector,
                "limit": limit,
                "workspace_id": workspace_id,
            }
        )
        return self._hits


class FakeEmbedder:
    dimensions = 384

    def __init__(self) -> None:
        self.queries: list[str] = []
        self.passages: list[str] = []

    async def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return [0.5] * 384

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        self.passages.extend(texts)
        return [[0.1] * 384 for _ in texts]


def searcher(chunks: FakeChunks, embedder: FakeEmbedder) -> KnowledgeSearcher:
    return KnowledgeSearcher(chunks=chunks, embedder_for=lambda provider, model: embedder)


async def test_the_query_is_embedded_as_a_query_and_not_as_a_passage() -> None:
    """The E5 prefixes, checked from the side the design says is most often got wrong.

    A query embedded through the passage path carries the wrong marker, degrades retrieval
    silently, and produces a base that answers — just worse. ``Embedder`` has two methods for
    this reason (§5.4.2), and this asserts the search uses the right one.
    """
    embedder = FakeEmbedder()
    chunks = FakeChunks()

    await searcher(chunks, embedder).search([a_base()], "how do I restart the worker")

    assert embedder.queries == ["how do I restart the worker"]
    assert embedder.passages == []


async def test_the_search_is_aimed_at_the_table_the_bases_dimension_names() -> None:
    """``<dim>`` is resolved from the registration and never from user input (§5.4.2)."""
    chunks = FakeChunks()

    await searcher(chunks, FakeEmbedder()).search(
        [a_base(embedding_dim=1536, embedding_provider="openai", embedding_model="m")], "query"
    )

    assert chunks.calls[0]["dim"] == 1536


async def test_every_attached_base_is_searched_at_once() -> None:
    """One query over the union, not one query per base.

    Per-base searches would have to be merged by score afterwards, which is the same ranking
    the database already does — and doing it twice is where a per-base ``k`` quietly becomes a
    ceiling on how much of one base can win.
    """
    chunks = FakeChunks()

    await searcher(chunks, FakeEmbedder()).search(
        [a_base(), a_base(id="kb-2", name="policies")], "query"
    )

    assert chunks.calls[0]["base_ids"] == ["kb-1", "kb-2"]
    assert chunks.calls[0]["limit"] == SEARCH_LIMIT


async def test_a_weak_match_is_dropped_rather_than_offered() -> None:
    """The floor of §5.4.2, and it is what stops a base answering every question.

    Nearest-neighbour search always returns something: with no floor, a question the base has
    nothing to say about comes back with its five least-unrelated passages, which the model
    then quotes as if they were an answer.
    """
    chunks = FakeChunks(
        [
            Hit(document="runbook.md", score=0.81, excerpt="Restart the worker."),
            Hit(document="policy.md", score=MIN_SCORE - 0.01, excerpt="Unrelated."),
        ]
    )

    hits = await searcher(chunks, FakeEmbedder()).search([a_base()], "restart")

    assert [hit.document for hit in hits] == ["runbook.md"]


async def test_a_base_with_nothing_to_say_answers_nothing_rather_than_failing() -> None:
    """An empty result is an answer. The model has to be able to tell it from a failure."""
    hits = await searcher(FakeChunks([]), FakeEmbedder()).search([a_base()], "restart")

    assert hits == []


async def test_searching_no_bases_touches_neither_the_provider_nor_the_database() -> None:
    """Defensive: the tool is not exposed without a base, so this is unreachable by design —
    and paying a provider to embed a query nothing will be compared against is the wrong way
    to find that out."""
    chunks = FakeChunks()
    embedder = FakeEmbedder()

    assert await searcher(chunks, embedder).search([], "restart") == []
    assert chunks.calls == []
    assert embedder.queries == []


async def test_bases_on_two_models_refuse_the_search_as_well_as_the_association() -> None:
    """The association is where this is caught; here is where it would do damage.

    Both checks, because the rows can be edited by something other than the form that
    validated them — and a ranking over two vector spaces is wrong in a way no reader can see.
    """
    chunks = FakeChunks()
    bases = [a_base(), a_base(id="kb-2", name="policies", embedding_model="another-model")]

    with pytest.raises(MixedEmbeddingModelsError):
        await searcher(chunks, FakeEmbedder()).search(bases, "restart")


async def test_the_result_is_the_retrieval_payload_the_timeline_stores() -> None:
    """The tool's JSON *is* the step payload of §4.6 — one shape, not two.

    The model reads it and the timeline stores it. Building the payload separately would let
    the operator's timeline and the text the model actually saw drift apart.
    """
    chunks = FakeChunks([Hit(document="runbook.md", score=0.81, excerpt="Restart the worker.")])

    answer = await searcher(chunks, FakeEmbedder()).search_as_json([a_base()], "restart")
    parsed = json.loads(answer)

    assert parsed == {
        "query": "restart",
        "hits": [
            {
                "document": "runbook.md",
                "score": 0.81,
                "excerpt": "Restart the worker.",
                "source_run_id": None,
            }
        ],
    }


async def test_the_result_includes_source_run_id_for_promoted_documents() -> None:
    """Chunks originating from a human-promoted run retain source_run_id for auditability."""
    source_id = "0192f0c0-1234-7000-8000-000000000001"
    chunks = FakeChunks(
        [
            Hit(
                document="Case 1234.md",
                score=0.92,
                excerpt="Fixed via config reset.",
                source_run_id=source_id,
            )
        ]
    )

    answer = await searcher(chunks, FakeEmbedder()).search_as_json([a_base()], "config reset")
    parsed = json.loads(answer)

    assert parsed == {
        "query": "config reset",
        "hits": [
            {
                "document": "Case 1234.md",
                "score": 0.92,
                "excerpt": "Fixed via config reset.",
                "source_run_id": source_id,
            }
        ],
    }

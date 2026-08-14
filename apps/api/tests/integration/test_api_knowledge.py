"""The knowledge routes, against a real Postgres and a real filesystem.

Almost everything here needs the real thing. A base's dimension is decided by a registry and
enforced by a ``CHECK``; the document limit is a count over rows; the upload writes a file and
then a row and has to leave neither behind on its own; and the debug search reads vectors back
out of pgvector. A double could report any of that.

Two seams stand in for what is not here. The task queue is replaced through
``routes.knowledge.enqueue_ingestion``, the same module-level function ``routes.agents`` uses
for the same reason — the real one imports the worker's composition root. And the embedder is
replaced through ``routes.knowledge.build_embedder``, because the real one downloads a model:
what the search route is being asked to prove is that it reaches the right base's vectors, not
that ONNX works.
"""

from __future__ import annotations

import uuid
from collections.abc import Iterator
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.api.routes import knowledge as routes
from enxame.config import get_settings
from enxame.db.base import get_session_factory
from enxame.db.models import CHUNK_ROWS, DocumentRow
from enxame.domain.models import Hit

pytestmark = pytest.mark.integration

DIM = 384


@pytest.fixture(autouse=True)
def storage(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Iterator[Path]:
    """A storage root under the test's own directory rather than the mounted volume."""
    root = tmp_path / "files"
    monkeypatch.setenv("KNOWLEDGE_STORAGE_ROOT", str(root))
    get_settings.cache_clear()
    yield root
    get_settings.cache_clear()


@pytest.fixture
def queued(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """What the route asked the worker to ingest. Nothing reaches a broker."""
    published: list[str] = []
    monkeypatch.setattr(routes, "enqueue_ingestion", published.append)
    return published


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


def unique(prefix: str) -> str:
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def base_body(**overrides: Any) -> dict[str, Any]:
    return {
        "name": unique("base"),
        "description": "Operational runbooks: how each process is meant to go.",
    } | overrides


def upload(name: str = "runbook.md", data: bytes = b"# Runbook\n\nRestart it.") -> dict[str, Any]:
    return {"file": (name, data, "text/markdown")}


async def created_base(http: AsyncClient, **overrides: Any) -> str:
    response = await http.post("/api/v1/knowledge-bases", json=base_body(**overrides))
    assert response.status_code == 201, response.text
    return response.json()["id"]


# --- Registering a base ------------------------------------------------------------


async def test_a_base_registers_on_this_deployments_default_embedding_model() -> None:
    """The dimension is not the client's to send: it is resolved from the model.

    Sent by the client it would be a second answer to a question the registry already
    answers, and the two would disagree exactly when it mattered — vectors of one width in
    the table of another.
    """
    settings = get_settings()

    async with await client() as http:
        response = await http.post("/api/v1/knowledge-bases", json=base_body())

    assert response.status_code == 201
    body = response.json()
    assert body["embedding_provider"] == settings.default_embedding_provider
    assert body["embedding_model"] == settings.default_embedding_model
    assert body["embedding_dim"] == DIM
    assert body["document_count"] == 0


async def test_a_model_the_provider_does_not_offer_is_refused_at_the_form() -> None:
    """Refused here or discovered at the first ingestion, minutes later, by a worker."""
    async with await client() as http:
        response = await http.post(
            "/api/v1/knowledge-bases", json=base_body(embedding_model="no-such-model")
        )

    assert response.status_code == 422
    assert "no-such-model" in response.text


async def test_a_provider_this_deployment_holds_no_key_for_is_refused() -> None:
    """``OPENAI_API_KEY`` is unset in this suite, so the offer is not a real one.

    The failure it replaces is the worst kind: the base registers, documents upload, and
    every one of them fails in a worker against a credential the operator never set.
    """
    async with await client() as http:
        response = await http.post(
            "/api/v1/knowledge-bases",
            json=base_body(embedding_provider="openai", embedding_model="text-embedding-3-small"),
        )

    assert response.status_code == 422
    assert "OPENAI_API_KEY" in response.text


async def test_a_repeated_base_name_is_a_conflict() -> None:
    body = base_body()

    async with await client() as http:
        first = await http.post("/api/v1/knowledge-bases", json=body)
        second = await http.post("/api/v1/knowledge-bases", json=body)

    assert first.status_code == 201
    assert second.status_code == 409


async def test_the_list_carries_how_many_documents_each_base_holds(queued: list[str]) -> None:
    """The count is what the screen shows, and it is an aggregate rather than a column —
    a stored counter would be a second answer to a question the rows already answer."""
    async with await client() as http:
        base_id = await created_base(http)
        await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())

        listed = await http.get("/api/v1/knowledge-bases")

    mine = next(item for item in listed.json()["items"] if item["id"] == base_id)
    assert mine["document_count"] == 1


# --- Uploading a document ----------------------------------------------------------


async def test_an_upload_stores_the_file_writes_the_row_and_queues_the_work(
    queued: list[str], storage: Path
) -> None:
    """The three things that have to happen together, asserted together.

    The row without the file is a document that fails ingestion for a missing file; the file
    without the row is an orphan nobody can see; and either without the task is a document
    that sits in ``pending`` for ever, which looks exactly like a queue that is merely busy.
    """
    async with await client() as http:
        base_id = await created_base(http)
        response = await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())

    assert response.status_code == 202
    body = response.json()
    assert body["filename"] == "runbook.md"
    assert body["status"] == "pending"
    assert queued == [body["id"]]
    # One file, under a generated name — never the one the client sent.
    stored = list(storage.iterdir())
    assert len(stored) == 1
    assert stored[0].name != "runbook.md"
    assert stored[0].read_bytes() == b"# Runbook\n\nRestart it."


async def test_a_format_this_platform_cannot_read_is_refused_before_it_is_stored(
    queued: list[str], storage: Path
) -> None:
    """At registration, not in the worker (§5.4.1).

    Accepted here, it becomes a document in ``failed`` with a message the upload form could
    have given immediately — and a file on the volume that nothing will ever read.
    """
    async with await client() as http:
        base_id = await created_base(http)
        response = await http.post(
            f"/api/v1/knowledge-bases/{base_id}/documents",
            files={"file": ("archive.zip", b"PK\x03\x04", "application/zip")},
        )

    assert response.status_code == 422
    assert ".pdf" in response.text
    assert queued == []
    assert not storage.exists() or list(storage.iterdir()) == []


async def test_a_file_over_the_ceiling_is_refused(queued: list[str]) -> None:
    """20 MiB (§7.3.4), enforced on the bytes rather than on the declared length."""
    async with await client() as http:
        base_id = await created_base(http)
        oversized = b"x" * (get_settings().document_max_bytes + 1)
        response = await http.post(
            f"/api/v1/knowledge-bases/{base_id}/documents", files=upload(data=oversized)
        )

    assert response.status_code == 413
    assert queued == []


async def test_an_empty_file_is_refused_rather_than_ingested(queued: list[str]) -> None:
    """It can only ever end as ``failed``, and the operator learns that here instead."""
    async with await client() as http:
        base_id = await created_base(http)
        response = await http.post(
            f"/api/v1/knowledge-bases/{base_id}/documents", files=upload(data=b"")
        )

    assert response.status_code == 422
    assert queued == []


async def test_a_base_that_is_full_refuses_the_next_document(
    queued: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """200 per base (§7.3.4). Two documents and a ceiling of one, to keep the suite quick."""
    monkeypatch.setenv("DOCUMENTS_PER_BASE", "1")
    get_settings.cache_clear()

    async with await client() as http:
        base_id = await created_base(http)
        first = await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())
        second = await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())

    assert first.status_code == 202
    assert second.status_code == 409
    assert len(queued) == 1


async def test_uploading_to_a_base_that_does_not_exist_is_a_404(queued: list[str]) -> None:
    async with await client() as http:
        response = await http.post(
            f"/api/v1/knowledge-bases/{uuid.uuid4()}/documents", files=upload()
        )

    assert response.status_code == 404
    assert queued == []


async def test_a_document_that_could_not_be_queued_is_failed_rather_than_left_pending(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The same recovery ``routes.agents`` makes for a run that could not be published.

    The row is committed before the publish, because a worker can claim it before this
    transaction closes. So a publish that raises leaves a durable row no worker will ever
    see — and ``pending`` is indistinguishable from "queued and waiting".
    """

    def refuse(document_id: str) -> None:
        raise OSError("connection refused")

    monkeypatch.setattr(routes, "enqueue_ingestion", refuse)

    async with await client() as http:
        base_id = await created_base(http)
        response = await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())

    assert response.status_code == 503
    documents = await documents_of(base_id)
    assert [document.status for document in documents] == ["failed"]
    assert "queue" in (documents[0].error or "")


async def documents_of(base_id: str) -> list[DocumentRow]:
    from sqlalchemy import select

    async with get_session_factory()() as session:
        result = await session.execute(
            select(DocumentRow).where(DocumentRow.knowledge_base_id == uuid.UUID(base_id))
        )
        return list(result.scalars())


async def test_the_document_list_reports_what_ingestion_did_to_each_one(
    queued: list[str],
) -> None:
    """The list is the screen's whole point: a PDF that failed extraction is otherwise
    indistinguishable from one still being processed."""
    async with await client() as http:
        base_id = await created_base(http)
        uploaded = await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())
        await mark_failed(uploaded.json()["id"], "no text could be extracted")

        listed = await http.get(f"/api/v1/knowledge-bases/{base_id}/documents")

    document = listed.json()["items"][0]
    assert document["status"] == "failed"
    assert document["error"] == "no text could be extracted"
    assert document["filename"] == "runbook.md"


async def mark_failed(document_id: str, error: str) -> None:
    async with get_session_factory()() as session:
        row = await session.get(DocumentRow, uuid.UUID(document_id))
        assert row is not None
        row.status = "failed"
        row.error = error
        await session.commit()


async def test_deleting_a_document_takes_its_file_with_it(queued: list[str], storage: Path) -> None:
    """Reprocessing is re-uploading, so a base fills with failures unless they can go.

    The file goes too: leaving it would accumulate bytes on the volume that nothing lists
    and nothing will ever read.
    """
    async with await client() as http:
        base_id = await created_base(http)
        uploaded = await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())

        deleted = await http.delete(
            f"/api/v1/knowledge-bases/{base_id}/documents/{uploaded.json()['id']}"
        )
        listed = await http.get(f"/api/v1/knowledge-bases/{base_id}/documents")

    assert deleted.status_code == 204
    assert listed.json()["items"] == []
    assert list(storage.iterdir()) == []


# --- Deleting a base ---------------------------------------------------------------


async def test_deleting_a_base_an_agent_holds_is_refused(queued: list[str]) -> None:
    """``RESTRICT``, the same answer ``DELETE /tools/{id}`` gives.

    Cascading would strip a capability from the agent in silence, and it would go on
    describing a search it can no longer perform.
    """
    async with await client() as http:
        base_id = await created_base(http)
        await http.post(
            "/api/v1/agents",
            json={
                "name": unique("agent"),
                "objective": "Answer from the docs.",
                "knowledge_base_ids": [base_id],
            },
        )

        response = await http.delete(f"/api/v1/knowledge-bases/{base_id}")

    assert response.status_code == 409


async def test_deleting_a_free_base_takes_its_documents_with_it(
    queued: list[str], storage: Path
) -> None:
    async with await client() as http:
        base_id = await created_base(http)
        await http.post(f"/api/v1/knowledge-bases/{base_id}/documents", files=upload())

        response = await http.delete(f"/api/v1/knowledge-bases/{base_id}")
        listed = await http.get("/api/v1/knowledge-bases")

    assert response.status_code == 204
    assert all(item["id"] != base_id for item in listed.json()["items"])
    assert list(storage.iterdir()) == []


# --- The debug search --------------------------------------------------------------


class FixedEmbedder:
    """Answers one vector, so the ranking under test is the database's."""

    dimensions = DIM

    def __init__(self, vector: list[float]) -> None:
        self._vector = vector
        self.queries: list[str] = []

    async def embed_query(self, text: str) -> list[float]:
        self.queries.append(text)
        return self._vector

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        raise AssertionError("a search embeds a query, never a passage")


def unit(first: float, second: float) -> list[float]:
    return [first, second] + [0.0] * (DIM - 2)


async def with_chunks(base_id: str, passages: list[tuple[str, list[float]]]) -> None:
    """A ready document holding these passages, written directly."""
    chunk_row = CHUNK_ROWS[DIM]
    async with get_session_factory()() as session:
        document = DocumentRow(
            knowledge_base_id=uuid.UUID(base_id),
            filename="runbook.md",
            content_type="text/markdown",
            size_bytes=64,
            storage_path=f"{uuid.uuid4()}.md",
            status="ready",
            chunk_count=len(passages),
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


@pytest.fixture
def embedder(monkeypatch: pytest.MonkeyPatch) -> FixedEmbedder:
    fixed = FixedEmbedder(unit(1.0, 0.0))
    monkeypatch.setattr(routes, "build_embedder", lambda provider, model, settings=None: fixed)
    return fixed


async def test_the_debug_search_answers_with_the_passages_and_their_scores(
    embedder: FixedEmbedder,
) -> None:
    """The route exists so an operator can tell a bad base from a bad agent.

    Without it, "the agent did not use my documents" has two explanations — nothing matched,
    or the agent never searched — and no way to tell them apart.
    """
    async with await client() as http:
        base_id = await created_base(http)
        await with_chunks(
            base_id, [("about restarting", unit(1.0, 0.0)), ("unrelated", unit(0.0, 1.0))]
        )

        response = await http.get(
            f"/api/v1/knowledge-bases/{base_id}/search", params={"query": "how do I restart"}
        )

    assert response.status_code == 200
    body = response.json()
    assert body["query"] == "how do I restart"
    assert [hit["excerpt"] for hit in body["hits"]] == ["about restarting"]
    assert body["hits"][0]["score"] == pytest.approx(1.0, abs=1e-6)
    assert body["hits"][0]["document"] == "runbook.md"
    assert embedder.queries == ["how do I restart"]


async def test_a_search_that_matches_nothing_is_an_empty_answer_not_a_404(
    embedder: FixedEmbedder,
) -> None:
    async with await client() as http:
        base_id = await created_base(http)
        await with_chunks(base_id, [("unrelated", unit(0.0, 1.0))])

        response = await http.get(
            f"/api/v1/knowledge-bases/{base_id}/search", params={"query": "restart"}
        )

    assert response.status_code == 200
    assert response.json()["hits"] == []


async def test_searching_a_base_that_does_not_exist_is_a_404(embedder: FixedEmbedder) -> None:
    async with await client() as http:
        response = await http.get(
            f"/api/v1/knowledge-bases/{uuid.uuid4()}/search", params={"query": "restart"}
        )

    assert response.status_code == 404


async def test_a_search_with_no_query_is_refused_by_the_signature(
    embedder: FixedEmbedder,
) -> None:
    """A required query parameter: an empty search would embed nothing and rank everything."""
    async with await client() as http:
        base_id = await created_base(http)
        response = await http.get(f"/api/v1/knowledge-bases/{base_id}/search")

    assert response.status_code == 422


def test_the_hit_shape_is_the_domains(embedder: FixedEmbedder) -> None:
    """The route publishes ``Hit`` as it is; the debug screen and the agent see one shape."""
    assert set(Hit.model_fields) == {"document", "score", "excerpt"}

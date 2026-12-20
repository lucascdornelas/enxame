"""Integration tests for knowledge base and pgvector chunk isolation across workspaces."""

from __future__ import annotations

import uuid

import pytest

from enxame.db.base import get_session_factory
from enxame.db.models import CHUNK_ROWS, DocumentRow, KnowledgeBaseRow, WorkspaceRow
from enxame.db.repositories import ChunkRepository

pytestmark = pytest.mark.integration

DIM = 384


def unit(first: float, second: float) -> list[float]:
    return [first, second] + [0.0] * (DIM - 2)


@pytest.mark.asyncio
async def test_pgvector_chunks_isolated_by_workspace() -> None:
    chunk_row = CHUNK_ROWS[DIM]
    ws_alpha = uuid.uuid4()
    ws_beta = uuid.uuid4()

    async with get_session_factory()() as session:
        # Create 2 workspaces
        session.add(
            WorkspaceRow(
                id=ws_alpha, slug=f"alpha-{ws_alpha.hex[:6]}", name="Alpha", status="active"
            )
        )
        session.add(
            WorkspaceRow(id=ws_beta, slug=f"beta-{ws_beta.hex[:6]}", name="Beta", status="active")
        )
        await session.flush()

        # Create KB in Alpha
        base_alpha = KnowledgeBaseRow(
            id=uuid.uuid4(),
            workspace_id=ws_alpha,
            name=f"kb_{uuid.uuid4().hex[:8]}",
            description="Alpha KB",
            embedding_provider="fastembed",
            embedding_model="model",
            embedding_dim=DIM,
        )
        # Create KB in Beta with same vector characteristics
        base_beta = KnowledgeBaseRow(
            id=uuid.uuid4(),
            workspace_id=ws_beta,
            name=f"kb_{uuid.uuid4().hex[:8]}",
            description="Beta KB",
            embedding_provider="fastembed",
            embedding_model="model",
            embedding_dim=DIM,
        )
        session.add_all([base_alpha, base_beta])
        await session.flush()

        # Add document and chunk to Alpha
        doc_alpha = DocumentRow(
            id=uuid.uuid4(),
            workspace_id=ws_alpha,
            knowledge_base_id=base_alpha.id,
            filename="alpha_doc.txt",
            content_type="text/plain",
            size_bytes=100,
            storage_path="alpha.txt",
            status="ready",
            chunk_count=1,
        )
        session.add(doc_alpha)
        await session.flush()

        session.add(
            chunk_row(
                id=uuid.uuid4(),
                workspace_id=ws_alpha,
                document_id=doc_alpha.id,
                ordinal=0,
                content="Alpha confidential secret",
                token_count=10,
                embedding=unit(1.0, 0.0),
            )
        )

        # Add document and chunk to Beta
        doc_beta = DocumentRow(
            id=uuid.uuid4(),
            workspace_id=ws_beta,
            knowledge_base_id=base_beta.id,
            filename="beta_doc.txt",
            content_type="text/plain",
            size_bytes=100,
            storage_path="beta.txt",
            status="ready",
            chunk_count=1,
        )
        session.add(doc_beta)
        await session.flush()

        session.add(
            chunk_row(
                id=uuid.uuid4(),
                workspace_id=ws_beta,
                document_id=doc_beta.id,
                ordinal=0,
                content="Beta confidential secret",
                token_count=10,
                embedding=unit(1.0, 0.0),
            )
        )
        await session.commit()

        # Query vector search with ws_alpha
        repo = ChunkRepository(session)
        hits_alpha = await repo.nearest(
            dim=DIM,
            base_ids=[str(base_alpha.id), str(base_beta.id)],
            vector=unit(1.0, 0.0),
            limit=10,
            workspace_id=ws_alpha,
        )

        # Assert only Alpha's document is returned, Beta's chunk is completely invisible!
        assert len(hits_alpha) == 1
        assert hits_alpha[0].document == "alpha_doc.txt"
        assert hits_alpha[0].excerpt == "Alpha confidential secret"

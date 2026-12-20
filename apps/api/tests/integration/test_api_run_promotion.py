"""Integration tests for POST /api/v1/runs/{run_id}/promote-to-knowledge against real database."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, KnowledgeBaseRow, RunRow, WorkspaceRow
from enxame.db.repositories import DocumentRepository, RunRepository

pytestmark = pytest.mark.integration


async def make_workspace_run_and_kb() -> tuple[WorkspaceRow, RunRow, KnowledgeBaseRow]:
    async with get_session_factory()() as session:
        ws_id = uuid.uuid4()
        ws = WorkspaceRow(
            id=ws_id,
            slug=f"ws-{ws_id.hex[:8]}",
            name="Test Workspace",
            status="active",
        )
        session.add(ws)
        await session.flush()

        agent = AgentRow(
            workspace_id=ws.id,
            name=f"agent-{uuid.uuid4().hex[:8]}",
            objective="Customer Support",
        )
        session.add(agent)
        await session.flush()

        run = RunRow(
            workspace_id=ws.id,
            agent_id=agent.id,
            input="How to configure custom domain?",
            output="Go to settings and enter domain.",
            status="succeeded",
        )
        session.add(run)
        await session.flush()

        kb = KnowledgeBaseRow(
            workspace_id=ws.id,
            name=f"kb-{uuid.uuid4().hex[:8]}",
            description="General KB",
            embedding_provider="google",
            embedding_model="text-embedding-004",
            embedding_dim=768,
        )
        session.add(kb)
        await session.commit()
        await session.refresh(ws)
        await session.refresh(run)
        await session.refresh(kb)
        return ws, run, kb


@pytest.mark.asyncio
async def test_promote_run_to_knowledge_integration(monkeypatch: pytest.MonkeyPatch) -> None:
    enqueued: list[str] = []

    def fake_enqueue(doc_id: str) -> None:
        enqueued.append(doc_id)

    monkeypatch.setattr("enxame.api.routes.runs.enqueue_ingestion", fake_enqueue)

    ws, run, kb = await make_workspace_run_and_kb()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        payload = {
            "knowledge_base_id": str(kb.id),
            "title": "Custom Domain Setup",
            "content": "# Question\nHow to configure custom domain?\n\n# Answer\nGo to settings and enter domain.",
        }
        res = await client.post(
            f"/api/v1/runs/{run.id}/promote-to-knowledge",
            headers={"X-Workspace-ID": str(ws.id)},
            json=payload,
        )
        assert res.status_code == 202
        data = res.json()
        doc_id = uuid.UUID(data["id"])

        assert data["filename"] == "Custom Domain Setup.md"
        assert data["source_run_id"] == str(run.id)
        assert data["status"] == "pending"
        assert len(enqueued) == 1
        assert enqueued[0] == str(doc_id)

        # Verify DB states
        async with get_session_factory()() as session:
            run_repo = RunRepository(session)
            updated_run = await run_repo.get(run.id, workspace_id=ws.id)
            assert updated_run is not None
            assert updated_run.promoted_to_knowledge_at is not None

            doc_repo = DocumentRepository(session)
            doc_row = await doc_repo.get(doc_id, workspace_id=ws.id)
            assert doc_row is not None
            assert doc_row.source_run_id == run.id
            assert doc_row.knowledge_base_id == kb.id
            assert doc_row.workspace_id == ws.id

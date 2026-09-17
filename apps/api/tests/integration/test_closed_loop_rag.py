"""Integration test for the closed-loop RAG and traceability cycle against real database.

1. Execução original (Run 1) registrada.
2. Feedback e correção registrados via API.
3. Promoção da run para documento da base de conhecimento (com source_run_id).
4. Ingestão de chunk vetorial no pgvector (tabela chunks_<dim>).
5. Nova execução buscando via search_knowledge_base e recuperando o chunk promovido com source_run_id.
6. Validação da resposta e da trilha de auditoria.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import (
    CHUNK_ROWS,
    AgentKnowledgeBaseRow,
    AgentRow,
    KnowledgeBaseRow,
    RunRow,
    WorkspaceRow,
)
from enxame.db.repositories import ChunkRepository, DocumentRepository
from enxame.domain.events import StepType
from enxame.domain.models import Agent, DocumentStatus, KnowledgeBaseRef
from enxame.services.db_knowledge_search import DbChunkSearch
from enxame.services.knowledge import KnowledgeSearcher
from tests.fakes import FakeChatModel
from tests.unit.test_graph_builder import StubDispatcher

pytestmark = pytest.mark.integration

DIM = 384


def unit(first: float, second: float) -> list[float]:
    return [first, second] + [0.0] * (DIM - 2)


class MockIntegrationEmbedder:
    dimensions = DIM

    def __init__(self, vector: list[float]) -> None:
        self._vector = vector

    async def embed_query(self, text: str) -> list[float]:
        return self._vector

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._vector for _ in texts]


@pytest.mark.asyncio
async def test_closed_loop_rag_integration_end_to_end(monkeypatch: pytest.MonkeyPatch) -> None:
    enqueued: list[str] = []

    def fake_enqueue(doc_id: str) -> None:
        enqueued.append(doc_id)

    monkeypatch.setattr("enxame.api.routes.runs.enqueue_ingestion", fake_enqueue)

    # 1. Setup workspace, agent, knowledge base, and original run (Run 1)
    async with get_session_factory()() as session:
        ws_id = uuid.uuid4()
        ws = WorkspaceRow(id=ws_id, slug=f"ws-{ws_id.hex[:8]}", name="Support Workspace")
        session.add(ws)
        await session.flush()

        agent_row = AgentRow(
            workspace_id=ws.id,
            name="Support Agent",
            objective="Customer Support Specialist",
            provider="google",
            model="gemini-3.5-flash",
        )
        session.add(agent_row)
        await session.flush()

        kb_row = KnowledgeBaseRow(
            workspace_id=ws.id,
            name="Support Runbooks",
            description="Audited customer support precedents and runbooks.",
            embedding_provider="fastembed",
            embedding_model="BAAI/bge-small-en-v1.5",
            embedding_dim=DIM,
        )
        session.add(kb_row)
        await session.flush()

        session.add(
            AgentKnowledgeBaseRow(
                agent_id=agent_row.id,
                knowledge_base_id=kb_row.id,
                workspace_id=ws.id,
            )
        )

        run_1 = RunRow(
            workspace_id=ws.id,
            agent_id=agent_row.id,
            input="How to setup custom domain?",
            output="Please refer to our documentation.",
            status="succeeded",
        )
        session.add(run_1)
        await session.commit()

        run_1_id = run_1.id
        kb_id = kb_row.id
        agent_id = agent_row.id

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 2. Operator submits HITL feedback & correction
        feedback_payload = {
            "rating": "negative",
            "operator_notes": "Omitted DNS CNAME instructions.",
            "corrected_output": "Configure a CNAME record pointing to proxy.enxame.ai and verify.",
        }
        res_fb = await client.post(
            f"/api/v1/runs/{run_1_id}/feedback",
            headers={"X-Workspace-ID": str(ws_id)},
            json=feedback_payload,
        )
        assert res_fb.status_code == 201

        # 3. Operator promotes run to Knowledge Base
        promote_payload = {
            "knowledge_base_id": str(kb_id),
            "title": "Custom Domain Resolution",
            "content": "# Question\nHow to setup custom domain?\n\n# Audited Solution\nConfigure a CNAME record pointing to proxy.enxame.ai and verify.",
        }
        res_promote = await client.post(
            f"/api/v1/runs/{run_1_id}/promote-to-knowledge",
            headers={"X-Workspace-ID": str(ws_id)},
            json=promote_payload,
        )
        assert res_promote.status_code == 202
        doc_data = res_promote.json()
        doc_id = uuid.UUID(doc_data["id"])
        assert doc_data["source_run_id"] == str(run_1_id)

    # 4. Ingest chunk in pgvector table chunks_<dim>
    chunk_vector = unit(1.0, 0.0)
    chunk_row_cls = CHUNK_ROWS[DIM]
    async with get_session_factory()() as session:
        doc_repo = DocumentRepository(session)
        doc = await doc_repo.get(doc_id, workspace_id=ws_id)
        assert doc is not None
        assert doc.source_run_id == run_1_id

        # Update document to ready and add chunk
        doc.status = str(DocumentStatus.READY)
        doc.chunk_count = 1
        chunk = chunk_row_cls(
            workspace_id=ws_id,
            document_id=doc_id,
            ordinal=0,
            content="Configure a CNAME record pointing to proxy.enxame.ai and verify.",
            token_count=12,
            embedding=chunk_vector,
        )
        session.add(chunk)
        await session.commit()

    # 5. Verify direct vector search retrieval
    search_vector = unit(1.0, 0.0)
    async with get_session_factory()() as session:
        chunk_repo = ChunkRepository(session)
        hits = await chunk_repo.nearest(
            dim=DIM,
            base_ids=[str(kb_id)],
            vector=search_vector,
            limit=5,
            workspace_id=ws_id,
        )
        assert len(hits) == 1
        assert hits[0].source_run_id == str(run_1_id)
        assert hits[0].document == "Custom Domain Resolution.md"
        assert hits[0].score == pytest.approx(1.0, abs=1e-5)

    # 6. Execute Run 2 with semantically similar query through agent runtime
    embedder = MockIntegrationEmbedder(search_vector)
    searcher = KnowledgeSearcher(
        chunks=DbChunkSearch(get_session_factory()),
        embedder_for=lambda p, m: embedder,
    )

    adherent_answer = (
        "To configure your domain, create a CNAME record pointing to proxy.enxame.ai and verify."
    )
    chat_model = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_knowledge_base",
                        "args": {"query": "how do I point my domain to this platform?"},
                        "id": "call-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content=adherent_answer),
        ]
    )

    kb_ref = KnowledgeBaseRef(
        id=str(kb_id),
        name=kb_row.name,
        description=kb_row.description,
        embedding_provider=kb_row.embedding_provider,
        embedding_model=kb_row.embedding_model,
        embedding_dim=kb_row.embedding_dim,
    )

    domain_agent = Agent(
        id=str(agent_id),
        workspace_id=str(ws_id),
        name=agent_row.name,
        objective=agent_row.objective,
        guidance="",
        provider=agent_row.provider,
        model=agent_row.model,
        tools=[],
        knowledge_bases=[kb_ref],
    )

    runtime = LangGraphRuntime(
        chat_model=chat_model,
        dispatcher=StubDispatcher(),
        searcher=searcher,
    )

    run_2_id = str(uuid.uuid4())
    events = [
        event
        async for event in runtime.stream(
            domain_agent, "how do I point my domain to this platform?", run_2_id
        )
    ]

    # Verify retrieval event preserved source_run_id
    retrieval_event = next(e for e in events if e.type == StepType.RETRIEVAL)
    assert retrieval_event.payload["hits"][0]["source_run_id"] == str(run_1_id)
    assert retrieval_event.payload["hits"][0]["document"] == "Custom Domain Resolution.md"

    # Verify final output adheres to precedent
    text_event = next(e for e in events if e.type == StepType.TEXT)
    assert text_event.payload["text"] == adherent_answer

"""End-to-end unit integration tests for the closed-loop RAG and traceability cycle.

Tests the complete lifecycle:
1. Original run execution with imperfect output.
2. Human-in-the-loop (HITL) evaluation and correction.
3. Curated promotion of the audited case into the workspace Knowledge Base.
4. Vector chunking and semantic similarity search with score calculation.
5. New run with semantically similar inquiry retrieving the promoted case carrying
   `source_run_id` and producing an answer adhering to the precedent.
6. Full auditability: retrieval step event preserves `source_run_id`.
"""

from __future__ import annotations

import math
import uuid
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from langchain_core.messages import AIMessage

from enxame.adapters.langgraph_runtime import LangGraphRuntime
from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import (
    AgentKnowledgeBaseRow,
    AgentRow,
    DocumentRow,
    KnowledgeBaseRow,
    RunFeedbackRow,
    RunRow,
    WorkspaceRow,
)
from enxame.domain.events import StepType
from enxame.domain.models import Agent, Hit, KnowledgeBaseRef
from enxame.domain.protocols import Embedder
from enxame.services.knowledge import ChunkSearch, KnowledgeSearcher
from tests.fakes import FakeChatModel
from tests.unit.test_graph_builder import StubDispatcher

NOW = datetime.now(UTC)
DIM = 384


class SemanticVectorChunkStore(ChunkSearch):
    """In-memory vector store that computes real cosine similarity scores for chunks."""

    def __init__(self) -> None:
        # (chunk_id, base_id, document_filename, content, embedding, source_run_id)
        self.chunks: list[dict[str, Any]] = []

    def add_chunk(
        self,
        *,
        base_id: str,
        document_filename: str,
        content: str,
        embedding: list[float],
        source_run_id: str | None = None,
    ) -> None:
        self.chunks.append(
            {
                "base_id": base_id,
                "document": document_filename,
                "content": content,
                "embedding": embedding,
                "source_run_id": source_run_id,
            }
        )

    async def nearest(
        self,
        *,
        dim: int,
        base_ids: list[str],
        vector: list[float],
        limit: int,
        workspace_id: uuid.UUID | None = None,
    ) -> list[Hit]:
        results: list[tuple[float, dict[str, Any]]] = []
        for ch in self.chunks:
            if ch["base_id"] not in base_ids:
                continue
            # Cosine similarity: (a . b) / (|a| * |b|)
            dot = sum(a * b for a, b in zip(vector, ch["embedding"], strict=False))
            norm_a = math.sqrt(sum(a * a for a in vector))
            norm_b = math.sqrt(sum(b * b for b in ch["embedding"]))
            sim = (dot / (norm_a * norm_b)) if norm_a > 0 and norm_b > 0 else 0.0
            results.append((sim, ch))

        results.sort(key=lambda x: x[0], reverse=True)
        hits: list[Hit] = []
        for score, ch in results[:limit]:
            hits.append(
                Hit(
                    document=ch["document"],
                    score=float(score),
                    excerpt=ch["content"],
                    source_run_id=ch["source_run_id"],
                )
            )
        return hits


class KeywordEmbedder(Embedder):
    """Deterministic embedding vector based on keyword frequency."""

    dimensions: int = DIM

    def __init__(self, vocabulary: list[str]) -> None:
        self.vocabulary = vocabulary

    def _embed(self, text: str) -> list[float]:
        vec = [0.0] * self.dimensions
        lower = text.lower()
        for idx, word in enumerate(self.vocabulary[: self.dimensions]):
            if word in lower:
                vec[idx] = 1.0
        return vec

    async def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    async def embed_passages(self, texts: list[str]) -> list[list[float]]:
        return [self._embed(t) for t in texts]


class FakeClosedLoopSession:
    """Session supporting workspaces, runs, feedbacks, knowledge bases, and documents."""

    def __init__(self) -> None:
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {}
        self.agents: dict[uuid.UUID, AgentRow] = {}
        self.knowledge_bases: dict[uuid.UUID, KnowledgeBaseRow] = {}
        self.agent_kbs: dict[tuple[uuid.UUID, uuid.UUID], AgentKnowledgeBaseRow] = {}
        self.runs: dict[uuid.UUID, RunRow] = {}
        self.feedbacks: dict[uuid.UUID, RunFeedbackRow] = {}
        self.documents: dict[uuid.UUID, DocumentRow] = {}

    def add(self, instance: Any) -> None:
        if isinstance(instance, DocumentRow):
            if not getattr(instance, "id", None):
                instance.id = uuid.uuid4()
            if not getattr(instance, "created_at", None):
                instance.created_at = NOW
            self.documents[instance.id] = instance
        elif isinstance(instance, WorkspaceRow):
            self.workspaces[instance.id] = instance
        elif isinstance(instance, AgentRow):
            self.agents[instance.id] = instance
        elif isinstance(instance, KnowledgeBaseRow):
            self.knowledge_bases[instance.id] = instance
        elif isinstance(instance, AgentKnowledgeBaseRow):
            self.agent_kbs[(instance.agent_id, instance.knowledge_base_id)] = instance
        elif isinstance(instance, RunRow):
            self.runs[instance.id] = instance
        elif isinstance(instance, RunFeedbackRow):
            self.feedbacks[instance.run_id] = instance

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def refresh(self, instance: Any) -> None:
        pass

    async def get(self, entity: type, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is KnowledgeBaseRow:
            return self.knowledge_bases.get(ident)
        if entity is RunRow:
            return self.runs.get(ident)
        if entity is DocumentRow:
            return self.documents.get(ident)
        return None

    async def execute(self, statement: Any, params: Any = None) -> Any:
        compiled = statement.compile()
        sql = str(compiled).lower()
        stmt_params = compiled.params

        if "update runs set promoted_to_knowledge_at" in sql:
            run_id = stmt_params.get("id_1") or stmt_params.get("runs_id") or stmt_params.get("id")
            if run_id in self.runs:
                self.runs[run_id].promoted_to_knowledge_at = stmt_params.get(
                    "promoted_to_knowledge_at", NOW
                )

        if "count(documents.id)" in sql:
            class CountResult:
                def scalar_one(self) -> int:
                    return 0

            return CountResult()

        return FakeResult([])


class FakeResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalar_one_or_none(self) -> Any:
        return self._items[0] if self._items else None

    def scalars(self) -> Any:
        class ScalarItems:
            def __init__(self, it: list[Any]):
                self._it = it

            def all(self) -> list[Any]:
                return self._it

        return ScalarItems(self._items)

    def all(self) -> list[Any]:
        return self._items


@pytest.mark.asyncio
async def test_complete_closed_loop_rag_and_traceability(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    """Complete cycle test:

    1. Original execution (Run 1) asks about custom domain and gets incomplete reply.
    2. Human operator provides negative feedback and corrected canonical answer.
    3. Operator promotes Run 1 to the Knowledge Base.
    4. Document is ingested with vector embedding and linked to source_run_id=Run 1.
    5. New execution (Run 2) asks a semantically similar question.
    6. search_knowledge_base retrieves the promoted case with similarity score.
    7. Retrieval step records the hit with source_run_id.
    8. Agent produces answer adhering to the precedent.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("KNOWLEDGE_STORAGE_ROOT", str(tmp_path))

    session = FakeClosedLoopSession()

    ws_id = uuid.uuid4()
    ws = WorkspaceRow(id=ws_id, slug="ops-workspace", name="Ops Workspace", status="active")
    session.add(ws)

    agent_id = uuid.uuid4()
    kb_id = uuid.uuid4()

    kb = KnowledgeBaseRow(
        id=kb_id,
        workspace_id=ws_id,
        name="Suporte Técnico",
        description="Runbooks e precedentes de suporte técnico.",
        embedding_provider="fastembed",
        embedding_model="BAAI/bge-small-en-v1.5",
        embedding_dim=DIM,
    )
    session.add(kb)

    agent_row = AgentRow(
        id=agent_id,
        workspace_id=ws_id,
        name="Atendente Virtual",
        objective="Auxiliar clientes a configurar serviços e resolver dúvidas.",
        provider="google",
        model="gemini-3.5-flash",
    )
    session.add(agent_row)

    # --- Phase 1: Original Run Execution ---
    run_1_id = uuid.uuid4()
    run_1 = RunRow(
        id=run_1_id,
        workspace_id=ws_id,
        agent_id=agent_id,
        input="Como configuro meu domínio customizado?",
        output="Consulte a documentação geral de DNS.",
        status="succeeded",
        created_at=NOW,
    )
    session.add(run_1)

    # --- Phase 2: HITL Feedback and Correction ---
    corrected_solution = (
        "Para configurar domínio customizado, crie um registro CNAME apontando para "
        "proxy.enxame.ai e valide no painel em Configurações > Domínios."
    )
    feedback = RunFeedbackRow(
        id=uuid.uuid4(),
        workspace_id=ws_id,
        run_id=run_1_id,
        rating="negative",
        operator_notes="Agente omitiu o CNAME do proxy.enxame.ai.",
        corrected_output=corrected_solution,
        created_at=NOW,
    )
    session.add(feedback)

    # --- Phase 3: Curated Run Promotion to Knowledge Base ---
    enqueued_docs: list[str] = []

    def fake_enqueue(doc_id: str) -> None:
        enqueued_docs.append(doc_id)

    monkeypatch.setattr("enxame.api.routes.runs.enqueue_ingestion", fake_enqueue)

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: session

    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        promote_payload = {
            "knowledge_base_id": str(kb_id),
            "title": "Configuração de Domínio Personalizado",
            "content": f"# Pergunta\nComo configuro meu domínio customizado?\n\n# Solução Auditada\n{corrected_solution}",
        }
        resp = await client.post(
            f"/api/v1/runs/{run_1_id}/promote-to-knowledge",
            headers={"X-Workspace-ID": str(ws_id)},
            json=promote_payload,
        )
        assert resp.status_code == 202
        doc_data = resp.json()
        doc_id = uuid.UUID(doc_data["id"])

        # Validate promotion metadata
        assert doc_data["source_run_id"] == str(run_1_id)
        assert doc_data["filename"] == "Configuração de Domínio Personalizado.md"
        assert run_1.promoted_to_knowledge_at is not None
        assert len(enqueued_docs) == 1
        assert enqueued_docs[0] == str(doc_id)

    # --- Phase 4: Vector Ingestion and Semantic Search Setup ---
    # Setup vocabulary containing key terms for custom domain setup
    vocabulary = [
        "domínio",
        "customizado",
        "personalizado",
        "apontar",
        "cname",
        "proxy.enxame.ai",
        "painel",
    ]
    embedder = KeywordEmbedder(vocabulary)
    vector_store = SemanticVectorChunkStore()

    # Simulate ingestion: document chunk is embedded and stored with source_run_id
    promoted_chunk_content = (
        f"Pergunta: Como configuro meu domínio customizado?\n"
        f"Solução: {corrected_solution}"
    )
    chunk_vector = await embedder.embed_query(promoted_chunk_content)
    vector_store.add_chunk(
        base_id=str(kb_id),
        document_filename="Configuração de Domínio Personalizado.md",
        content=promoted_chunk_content,
        embedding=chunk_vector,
        source_run_id=str(run_1_id),
    )

    searcher = KnowledgeSearcher(
        chunks=vector_store,
        embedder_for=lambda provider, model: embedder,
    )

    # Verify search directly over knowledge service
    kb_ref = KnowledgeBaseRef(
        id=str(kb_id),
        name=kb.name,
        description=kb.description,
        embedding_provider=kb.embedding_provider,
        embedding_model=kb.embedding_model,
        embedding_dim=kb.embedding_dim,
    )
    test_hits = await searcher.search([kb_ref], "como apontar meu próprio domínio")
    assert len(test_hits) >= 1
    assert test_hits[0].source_run_id == str(run_1_id)
    assert test_hits[0].score >= 0.3
    assert "proxy.enxame.ai" in test_hits[0].excerpt

    # --- Phase 5: New Execution (Run 2) with Semantically Similar Inquiry ---
    run_2_id = str(uuid.uuid4())
    inquiry = "Como apontar meu próprio domínio na plataforma?"

    # Model scripted response:
    # 1. Turn 1: Model calls search_knowledge_base tool
    # 2. Turn 2: Model uses the retrieved precedent chunk to answer authoritatively
    expected_adherent_answer = (
        "Para apontar seu próprio domínio na plataforma, crie um registro CNAME "
        "apontando para proxy.enxame.ai e depois valide no painel em Configurações > Domínios."
    )
    chat_model = FakeChatModel(
        responses=[
            AIMessage(
                content="",
                tool_calls=[
                    {
                        "name": "search_knowledge_base",
                        "args": {"query": "como apontar meu próprio domínio"},
                        "id": "call-search-1",
                        "type": "tool_call",
                    }
                ],
            ),
            AIMessage(content=expected_adherent_answer),
        ]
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

    # Stream agent execution for Run 2
    events = [event async for event in runtime.stream(domain_agent, inquiry, run_2_id)]

    # --- Phase 6: Verify Closed-Loop Traceability and Result ---
    event_types = [e.type for e in events]
    assert StepType.TOOL_CALL in event_types
    assert StepType.RETRIEVAL in event_types
    assert StepType.TEXT in event_types

    # Find the retrieval event
    retrieval_event = next(e for e in events if e.type == StepType.RETRIEVAL)
    assert retrieval_event.payload["query"] == "como apontar meu próprio domínio"
    hits = retrieval_event.payload["hits"]
    assert len(hits) == 1

    retrieved_hit = hits[0]
    assert retrieved_hit["document"] == "Configuração de Domínio Personalizado.md"
    assert retrieved_hit["source_run_id"] == str(run_1_id)
    assert retrieved_hit["score"] >= 0.3
    assert "proxy.enxame.ai" in retrieved_hit["excerpt"]

    # Final response adheres to the audited precedent
    text_events = [e for e in events if e.type == StepType.TEXT]
    final_output = text_events[-1].payload["text"]
    assert "proxy.enxame.ai" in final_output
    assert "CNAME" in final_output
    assert final_output == expected_adherent_answer


@pytest.mark.asyncio
async def test_closed_loop_unrelated_query_filters_out_precedent() -> None:
    """When a subsequent run asks an unrelated question, relevance floor drops the precedent."""
    kb_id = str(uuid.uuid4())
    vocabulary = ["domínio", "customizado", "cname"]
    embedder = KeywordEmbedder(vocabulary)
    vector_store = SemanticVectorChunkStore()

    vector_store.add_chunk(
        base_id=kb_id,
        document_filename="Domain Setup.md",
        content="Configuração de CNAME para domínio customizado.",
        embedding=await embedder.embed_query("Configuração de CNAME para domínio customizado."),
        source_run_id=str(uuid.uuid4()),
    )

    searcher = KnowledgeSearcher(
        chunks=vector_store,
        embedder_for=lambda provider, model: embedder,
    )

    kb_ref = KnowledgeBaseRef(
        id=kb_id,
        name="Tech Support",
        description="Runbooks",
        embedding_provider="fastembed",
        embedding_model="model",
        embedding_dim=DIM,
    )

    # Completely unrelated question sharing 0 vocabulary terms
    hits = await searcher.search([kb_ref], "como pedir reembolso da fatura")
    assert hits == []


@pytest.mark.asyncio
async def test_multiple_promoted_documents_trace_to_distinct_runs() -> None:
    """Chunks from multiple promoted documents retain their individual source_run_id."""
    kb_id = str(uuid.uuid4())
    vocabulary = ["domínio", "fatura", "cname", "reembolso"]
    embedder = KeywordEmbedder(vocabulary)
    vector_store = SemanticVectorChunkStore()

    run_domain_id = str(uuid.uuid4())
    run_billing_id = str(uuid.uuid4())

    vector_store.add_chunk(
        base_id=kb_id,
        document_filename="Domain Case.md",
        content="Instruções sobre domínio e CNAME.",
        embedding=await embedder.embed_query("domínio e CNAME"),
        source_run_id=run_domain_id,
    )
    vector_store.add_chunk(
        base_id=kb_id,
        document_filename="Billing Case.md",
        content="Instruções sobre fatura e reembolso.",
        embedding=await embedder.embed_query("fatura e reembolso"),
        source_run_id=run_billing_id,
    )

    searcher = KnowledgeSearcher(
        chunks=vector_store,
        embedder_for=lambda provider, model: embedder,
    )

    kb_ref = KnowledgeBaseRef(
        id=kb_id,
        name="Knowledge",
        description="Docs",
        embedding_provider="fastembed",
        embedding_model="model",
        embedding_dim=DIM,
    )

    hits_domain = await searcher.search([kb_ref], "preciso de ajuda com domínio")
    assert len(hits_domain) == 1
    assert hits_domain[0].source_run_id == run_domain_id
    assert hits_domain[0].document == "Domain Case.md"

    hits_billing = await searcher.search([kb_ref], "preciso de reembolso na fatura")
    assert len(hits_billing) == 1
    assert hits_billing[0].source_run_id == run_billing_id
    assert hits_billing[0].document == "Billing Case.md"

"""Unit tests for POST /api/v1/runs/{run_id}/promote-to-knowledge."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import DocumentRow, KnowledgeBaseRow, RunRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 14, 12, 0, 0, tzinfo=UTC)
WS_A_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_B_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")
RUN_A_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000001")
RUN_B_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000002")
KB_A_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000011")
KB_B_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000022")


class FakePromoteSession:
    def __init__(self) -> None:
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {
            DEFAULT_WORKSPACE_ID: WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_A_ID: WorkspaceRow(
                id=WS_A_ID,
                slug="ws-a",
                name="Workspace A",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_B_ID: WorkspaceRow(
                id=WS_B_ID,
                slug="ws-b",
                name="Workspace B",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
        }
        self.knowledge_bases: dict[uuid.UUID, KnowledgeBaseRow] = {
            KB_A_ID: KnowledgeBaseRow(
                id=KB_A_ID,
                workspace_id=WS_A_ID,
                name="Base A",
                description="KB for workspace A",
                embedding_provider="google",
                embedding_model="text-embedding-004",
                embedding_dim=768,
                created_at=NOW,
            ),
            KB_B_ID: KnowledgeBaseRow(
                id=KB_B_ID,
                workspace_id=WS_B_ID,
                name="Base B",
                description="KB for workspace B",
                embedding_provider="google",
                embedding_model="text-embedding-004",
                embedding_dim=768,
                created_at=NOW,
            ),
        }
        self.runs: dict[uuid.UUID, RunRow] = {
            RUN_A_ID: RunRow(
                id=RUN_A_ID,
                workspace_id=WS_A_ID,
                agent_id=uuid.uuid4(),
                status="succeeded",
                input="Question A",
                output="Answer A",
                created_at=NOW,
            ),
            RUN_B_ID: RunRow(
                id=RUN_B_ID,
                workspace_id=WS_B_ID,
                agent_id=uuid.uuid4(),
                status="succeeded",
                input="Question B",
                output="Answer B",
                created_at=NOW,
            ),
        }
        self.documents: dict[uuid.UUID, DocumentRow] = {}
        self.committed = False

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(identity)
        if entity is RunRow:
            return self.runs.get(identity)
        if entity is KnowledgeBaseRow:
            return self.knowledge_bases.get(identity)
        if entity is DocumentRow:
            return self.documents.get(identity)
        return None

    def add(self, obj: Any) -> None:
        if isinstance(obj, DocumentRow):
            if not getattr(obj, "id", None):
                obj.id = uuid.uuid4()
            if not getattr(obj, "created_at", None):
                obj.created_at = NOW
            self.documents[obj.id] = obj

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        self.committed = True

    async def refresh(self, obj: Any) -> None:
        pass

    async def execute(self, statement: Any, params: Any = None) -> Any:
        compiled = statement.compile()
        sql = str(compiled).lower()
        stmt_params = compiled.params

        if "update runs set promoted_to_knowledge_at" in sql:
            run_id = stmt_params.get("id_1") or stmt_params.get("runs_id") or stmt_params.get("id")
            if run_id in self.runs:
                self.runs[run_id].promoted_to_knowledge_at = stmt_params.get(
                    "promoted_to_knowledge_at"
                )

        if "count(documents.id)" in sql:
            count = len(self.documents)

            class CountResult:
                def scalar_one(self) -> int:
                    return count

            return CountResult()

        return FakePromoteResult([])


class FakePromoteResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakePromoteResult:
        return self

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None


@pytest.fixture
def fake_session() -> FakePromoteSession:
    return FakePromoteSession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakePromoteSession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    application = main.create_app()
    application.dependency_overrides[get_session] = lambda: fake_session
    return application


@pytest.fixture
async def client(app: Any) -> AsyncClient:
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as c:
        yield c


@pytest.mark.asyncio
async def test_promote_run_success(
    client: AsyncClient, fake_session: FakePromoteSession, monkeypatch: pytest.MonkeyPatch
) -> None:
    enqueued: list[str] = []

    def fake_enqueue(doc_id: str) -> None:
        enqueued.append(doc_id)

    monkeypatch.setattr("enxame.api.routes.runs.enqueue_ingestion", fake_enqueue)

    payload = {
        "knowledge_base_id": str(KB_A_ID),
        "title": "How to resolve problem A",
        "content": "# Problem\nQuestion A\n\n# Solution\nAnswer A",
    }
    resp = await client.post(
        f"/api/v1/runs/{RUN_A_ID}/promote-to-knowledge",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json=payload,
    )

    assert resp.status_code == 202
    data = resp.json()
    assert data["filename"] == "How to resolve problem A.md"
    assert data["source_run_id"] == str(RUN_A_ID)
    assert data["status"] == "pending"
    assert len(enqueued) == 1
    assert enqueued[0] == data["id"]
    assert fake_session.runs[RUN_A_ID].promoted_to_knowledge_at is not None


@pytest.mark.asyncio
async def test_promote_run_missing_or_cross_tenant_run(client: AsyncClient) -> None:
    payload = {
        "knowledge_base_id": str(KB_A_ID),
        "content": "Some case content",
    }
    # Cross tenant run (RUN_A_ID under WS_B_ID)
    resp = await client.post(
        f"/api/v1/runs/{RUN_A_ID}/promote-to-knowledge",
        headers={"X-Workspace-ID": str(WS_B_ID)},
        json=payload,
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "run_not_found"


@pytest.mark.asyncio
async def test_promote_run_missing_or_cross_tenant_kb(client: AsyncClient) -> None:
    # KB_B_ID is from WS_B_ID, called from WS_A_ID
    payload = {
        "knowledge_base_id": str(KB_B_ID),
        "content": "Some case content",
    }
    resp = await client.post(
        f"/api/v1/runs/{RUN_A_ID}/promote-to-knowledge",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json=payload,
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "base_not_found"

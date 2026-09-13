"""Unit tests for knowledge base isolation across workspaces."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import DocumentRow, KnowledgeBaseRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)
WS_ALPHA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_BETA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")


class FakeKnowledgeSession:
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
            WS_ALPHA_ID: WorkspaceRow(
                id=WS_ALPHA_ID,
                slug="alpha",
                name="Alpha",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_BETA_ID: WorkspaceRow(
                id=WS_BETA_ID,
                slug="beta",
                name="Beta",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
        }
        self.bases: dict[uuid.UUID, KnowledgeBaseRow] = {}
        self.documents: dict[uuid.UUID, DocumentRow] = {}

    async def execute(self, statement: Any, params: Any = None) -> Any:
        compiled = statement.compile()
        sql = str(compiled)
        params_dict = compiled.params

        target_ws: uuid.UUID | None = None
        for val in params_dict.values():
            if isinstance(val, uuid.UUID) and val in self.workspaces:
                target_ws = val
                break

        if "FROM workspaces" in sql:
            for val in params_dict.values():
                if isinstance(val, str):
                    for w in self.workspaces.values():
                        if w.slug == val:
                            return FakeResult([w])
            return FakeResult(list(self.workspaces.values()))

        if "FROM knowledge_bases" in sql:
            rows = list(self.bases.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.bases:
                    rows = [self.bases[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]

            if "knowledge_bases.id IN" in sql or "knowledge_bases.id in" in sql:
                id_list = []
                for v in params_dict.values():
                    if isinstance(v, (list, tuple)):
                        id_list.extend(v)
                    elif isinstance(v, uuid.UUID):
                        id_list.append(v)
                rows = [r for r in rows if r.id in id_list]

            # If join with count(DocumentRow.id)
            if "count(" in sql.lower():
                return FakeResult([(r, 0) for r in rows])
            return FakeResult(rows)

        if "FROM documents" in sql:
            rows = list(self.documents.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.documents:
                    rows = [self.documents[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if getattr(r, "workspace_id", None) == target_ws]
            return FakeResult(rows)

        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is KnowledgeBaseRow:
            return self.bases.get(ident)
        if entity is DocumentRow:
            return self.documents.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, KnowledgeBaseRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            for b in self.bases.values():
                if (
                    b.workspace_id == instance.workspace_id
                    and b.name == instance.name
                    and b.id != instance.id
                ):
                    raise IntegrityError(
                        "duplicate kb name", {}, Exception("unique constraint violation")
                    )
            self.bases[instance.id] = instance
        elif isinstance(instance, DocumentRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            self.documents[instance.id] = instance

    async def delete(self, instance: Any) -> None:
        if isinstance(instance, KnowledgeBaseRow) and instance.id in self.bases:
            del self.bases[instance.id]
        elif isinstance(instance, DocumentRow) and instance.id in self.documents:
            del self.documents[instance.id]

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def __iter__(self) -> Any:
        return iter(self._rows)


@pytest.fixture
def fake_session() -> FakeKnowledgeSession:
    return FakeKnowledgeSession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeKnowledgeSession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_session
    return app


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


BASE_PAYLOAD = {
    "name": "company_docs",
    "description": "Internal policy documentation",
    "embedding_provider": "fastembed",
    "embedding_model": "sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
}


@pytest.mark.asyncio
async def test_knowledge_bases_isolation_and_same_name_in_different_workspaces(
    http: AsyncClient,
) -> None:
    # 1. Create KB in Alpha
    res_alpha = await http.post(
        "/api/v1/knowledge-bases", json=BASE_PAYLOAD, headers={"X-Workspace-ID": "alpha"}
    )
    assert res_alpha.status_code == 201, res_alpha.json()
    alpha_base_id = res_alpha.json()["id"]

    # 2. Create KB with SAME NAME in Beta -> 201
    res_beta = await http.post(
        "/api/v1/knowledge-bases", json=BASE_PAYLOAD, headers={"X-Workspace-ID": "beta"}
    )
    assert res_beta.status_code == 201
    beta_base_id = res_beta.json()["id"]
    assert alpha_base_id != beta_base_id

    # 3. Duplicate in Alpha -> 409
    res_dup = await http.post(
        "/api/v1/knowledge-bases", json=BASE_PAYLOAD, headers={"X-Workspace-ID": "alpha"}
    )
    assert res_dup.status_code == 409

    # 4. List bases in Alpha -> only sees alpha's base
    list_alpha = await http.get("/api/v1/knowledge-bases", headers={"X-Workspace-ID": "alpha"})
    assert list_alpha.status_code == 200
    ids_alpha = [b["id"] for b in list_alpha.json()["items"]]
    assert alpha_base_id in ids_alpha
    assert beta_base_id not in ids_alpha

    # 5. Access Alpha's base from Beta -> 404 Not Found
    cross_patch = await http.patch(
        f"/api/v1/knowledge-bases/{alpha_base_id}",
        json={"description": "new desc"},
        headers={"X-Workspace-ID": "beta"},
    )
    assert cross_patch.status_code == 404

    cross_delete = await http.delete(
        f"/api/v1/knowledge-bases/{alpha_base_id}",
        headers={"X-Workspace-ID": "beta"},
    )
    assert cross_delete.status_code == 404


@pytest.mark.asyncio
async def test_agent_cannot_bind_knowledge_base_from_another_workspace(http: AsyncClient) -> None:
    # 1. Create KB in Beta
    kb_res = await http.post(
        "/api/v1/knowledge-bases", json=BASE_PAYLOAD, headers={"X-Workspace-ID": "beta"}
    )
    beta_base_id = kb_res.json()["id"]

    # 2. Try to create agent in Alpha referencing KB from Beta -> 422
    agent_payload = {
        "name": "reader_agent",
        "objective": "Read docs",
        "knowledge_base_ids": [beta_base_id],
    }
    res = await http.post("/api/v1/agents", json=agent_payload, headers={"X-Workspace-ID": "alpha"})
    assert res.status_code == 422
    assert "no knowledge base is registered under" in res.json()["detail"]


@pytest.mark.asyncio
async def test_document_and_search_cross_workspace_access_is_404(http: AsyncClient) -> None:
    # 1. Create KB in Alpha
    kb_res = await http.post(
        "/api/v1/knowledge-bases", json=BASE_PAYLOAD, headers={"X-Workspace-ID": "alpha"}
    )
    alpha_base_id = kb_res.json()["id"]

    # 2. Try to list documents from Beta -> 404
    docs_res = await http.get(
        f"/api/v1/knowledge-bases/{alpha_base_id}/documents",
        headers={"X-Workspace-ID": "beta"},
    )
    assert docs_res.status_code == 404

    # 3. Try to search base from Beta -> 404
    search_res = await http.get(
        f"/api/v1/knowledge-bases/{alpha_base_id}/search?query=test",
        headers={"X-Workspace-ID": "beta"},
    )
    assert search_res.status_code == 404

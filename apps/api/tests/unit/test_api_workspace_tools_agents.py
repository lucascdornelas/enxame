"""Unit tests for tool and agent isolation across workspaces."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import AgentRow, ToolRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)
WS_ALPHA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_BETA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")


class FakeMemorySession:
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
        self.tools: dict[uuid.UUID, ToolRow] = {}
        self.agents: dict[uuid.UUID, AgentRow] = {}

    async def execute(self, statement: Any, params: Any = None) -> Any:
        compiled = statement.compile()
        sql = str(compiled)
        params_dict = compiled.params

        # Detect workspace_id filter
        target_ws: uuid.UUID | None = None
        for val in params_dict.values():
            if isinstance(val, uuid.UUID) and val in self.workspaces:
                target_ws = val
                break

        # Workspace lookup
        if "FROM workspaces" in sql:
            for val in params_dict.values():
                if isinstance(val, str):
                    for w in self.workspaces.values():
                        if w.slug == val:
                            return FakeResult([w])
            return FakeResult(list(self.workspaces.values()))

        # Tools lookup
        if "FROM tools" in sql:
            rows = list(self.tools.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.tools:
                    rows = [self.tools[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            if "tools.id IN" in sql or "tools.id in" in sql:
                id_list = []
                for v in params_dict.values():
                    if isinstance(v, (list, tuple)):
                        id_list.extend(v)
                    elif isinstance(v, uuid.UUID):
                        id_list.append(v)
                rows = [r for r in rows if r.id in id_list]

                class IdResult:
                    def __init__(self, ids: list[uuid.UUID]) -> None:
                        self._ids = ids

                    def scalars(self) -> list[uuid.UUID]:
                        return self._ids

                return IdResult([r.id for r in rows])
            return FakeResult(rows)

        # Agents lookup
        if "FROM agents" in sql:
            rows = list(self.agents.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.agents:
                    rows = [self.agents[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            return FakeResult(rows)

        if "sum" in sql.lower() or "count" in sql.lower():
            return FakeResult([0])

        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is ToolRow:
            return self.tools.get(ident)
        if entity is AgentRow:
            return self.agents.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, ToolRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            if instance.updated_at is None:
                instance.updated_at = NOW
            # Check unique constraint on (workspace_id, name)
            for t in self.tools.values():
                if (
                    t.workspace_id == instance.workspace_id
                    and t.name == instance.name
                    and t.id != instance.id
                ):
                    raise IntegrityError(
                        "duplicate tool name", {}, Exception("unique constraint violation")
                    )
            self.tools[instance.id] = instance
        elif isinstance(instance, AgentRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            if instance.updated_at is None:
                instance.updated_at = NOW
            if instance.status is None:
                instance.status = "active"
            if not hasattr(instance, "tools") or instance.tools is None:
                instance.tools = []
            if not hasattr(instance, "knowledge_bases") or instance.knowledge_bases is None:
                instance.knowledge_bases = []
            if not hasattr(instance, "subagents") or instance.subagents is None:
                instance.subagents = []
            # Check unique constraint on (workspace_id, name)
            for a in self.agents.values():
                if (
                    a.workspace_id == instance.workspace_id
                    and a.name == instance.name
                    and a.id != instance.id
                ):
                    raise IntegrityError(
                        "duplicate agent name", {}, Exception("unique constraint violation")
                    )
            self.agents[instance.id] = instance

    def add_all(self, instances: Any) -> None:
        for inst in instances:
            self.add(inst)

    async def delete(self, instance: Any) -> None:
        if isinstance(instance, ToolRow) and instance.id in self.tools:
            del self.tools[instance.id]
        elif isinstance(instance, AgentRow) and instance.id in self.agents:
            del self.agents[instance.id]

    async def flush(self) -> None:
        pass

    async def refresh(self, instance: Any) -> None:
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

    def scalar_one(self) -> Any:
        return self._rows[0] if self._rows else 0

    def __iter__(self) -> Any:
        return iter(self._rows)


@pytest.fixture
def fake_session() -> FakeMemorySession:
    return FakeMemorySession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeMemorySession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    from enxame.api.routes import agents as agent_routes

    async def reaches(provider: str, model: str) -> None:
        return None

    monkeypatch.setattr(agent_routes, "probe_model", reaches)

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_session
    return app


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


TOOL_PAYLOAD = {
    "kind": "http",
    "name": "lookup_data",
    "description": "Lookup some data",
    "input_schema": {"type": "object", "properties": {"query": {"type": "string"}}},
    "config": {"method": "GET", "url_template": "https://api.example.com/search?q={query}"},
}

AGENT_PAYLOAD = {
    "name": "support_agent",
    "objective": "Help customers with questions",
}


@pytest.mark.asyncio
async def test_tools_isolation_and_same_name_in_different_workspaces(http: AsyncClient) -> None:
    # 1. Create tool 'lookup_data' in Workspace Alpha
    res_alpha = await http.post(
        "/api/v1/tools", json=TOOL_PAYLOAD, headers={"X-Workspace-ID": "alpha"}
    )
    assert res_alpha.status_code == 201
    alpha_tool_id = res_alpha.json()["id"]

    # 2. Create tool with SAME NAME in Workspace Beta -> Should succeed (201)!
    res_beta = await http.post(
        "/api/v1/tools", json=TOOL_PAYLOAD, headers={"X-Workspace-ID": "beta"}
    )
    assert res_beta.status_code == 201
    beta_tool_id = res_beta.json()["id"]
    assert alpha_tool_id != beta_tool_id

    # 3. Create duplicate tool in Workspace Alpha -> Should fail (409)!
    res_dup = await http.post(
        "/api/v1/tools", json=TOOL_PAYLOAD, headers={"X-Workspace-ID": "alpha"}
    )
    assert res_dup.status_code == 409

    # 4. List tools in Alpha -> only sees alpha's tool
    list_alpha = await http.get("/api/v1/tools", headers={"X-Workspace-ID": "alpha"})
    assert list_alpha.status_code == 200
    ids_alpha = [t["id"] for t in list_alpha.json()["items"]]
    assert alpha_tool_id in ids_alpha
    assert beta_tool_id not in ids_alpha

    # 5. Access Alpha's tool from Beta -> 404 Not Found
    cross_patch = await http.patch(
        f"/api/v1/tools/{alpha_tool_id}",
        json={"enabled": False},
        headers={"X-Workspace-ID": "beta"},
    )
    assert cross_patch.status_code == 404

    cross_delete = await http.delete(
        f"/api/v1/tools/{alpha_tool_id}", headers={"X-Workspace-ID": "beta"}
    )
    assert cross_delete.status_code == 404


@pytest.mark.asyncio
async def test_agents_isolation_and_same_name_in_different_workspaces(http: AsyncClient) -> None:
    # 1. Create agent 'support_agent' in Workspace Alpha
    res_alpha = await http.post(
        "/api/v1/agents", json=AGENT_PAYLOAD, headers={"X-Workspace-ID": "alpha"}
    )
    assert res_alpha.status_code == 201, res_alpha.json()
    alpha_agent_id = res_alpha.json()["id"]

    # 2. Create agent with SAME NAME in Workspace Beta -> 201!
    res_beta = await http.post(
        "/api/v1/agents", json=AGENT_PAYLOAD, headers={"X-Workspace-ID": "beta"}
    )
    assert res_beta.status_code == 201
    beta_agent_id = res_beta.json()["id"]
    assert alpha_agent_id != beta_agent_id

    # 3. Duplicate in Alpha -> 409!
    res_dup = await http.post(
        "/api/v1/agents", json=AGENT_PAYLOAD, headers={"X-Workspace-ID": "alpha"}
    )
    assert res_dup.status_code == 409

    # 4. List agents in Beta -> only sees beta's agent
    list_beta = await http.get("/api/v1/agents", headers={"X-Workspace-ID": "beta"})
    assert list_beta.status_code == 200
    ids_beta = [a["id"] for a in list_beta.json()["items"]]
    assert beta_agent_id in ids_beta
    assert alpha_agent_id not in ids_beta

    # 5. Access Alpha's agent from Beta -> 404 Not Found
    cross_get = await http.get(
        f"/api/v1/agents/{alpha_agent_id}", headers={"X-Workspace-ID": "beta"}
    )
    assert cross_get.status_code == 404


@pytest.mark.asyncio
async def test_agent_cannot_attach_tool_from_another_workspace(http: AsyncClient) -> None:
    # Create tool in Beta
    tool_res = await http.post(
        "/api/v1/tools", json=TOOL_PAYLOAD, headers={"X-Workspace-ID": "beta"}
    )
    beta_tool_id = tool_res.json()["id"]

    # Try to create agent in Alpha referencing tool from Beta
    payload_with_foreign_tool = dict(AGENT_PAYLOAD)
    payload_with_foreign_tool["tool_ids"] = [beta_tool_id]

    res = await http.post(
        "/api/v1/agents", json=payload_with_foreign_tool, headers={"X-Workspace-ID": "alpha"}
    )
    assert res.status_code in (404, 422)


@pytest.mark.asyncio
async def test_agent_cannot_delegate_to_subagent_from_another_workspace(http: AsyncClient) -> None:
    # 1. Create subagent in Beta
    beta_agent = (
        await http.post(
            "/api/v1/agents",
            json={"name": "specialist", "objective": "Specialist task"},
            headers={"X-Workspace-ID": "beta"},
        )
    ).json()
    beta_agent_id = beta_agent["id"]

    # 2. Try to delegate to it from Alpha
    coordinator_payload = {
        "name": "coordinator",
        "objective": "Coordinate tasks",
        "subagents": [
            {
                "subagent_id": beta_agent_id,
                "alias": "specialist",
                "task_hint": "Handle specialist tasks",
            }
        ],
    }
    res = await http.post(
        "/api/v1/agents", json=coordinator_payload, headers={"X-Workspace-ID": "alpha"}
    )
    assert res.status_code == 422
    assert "no agent is registered under" in res.json()["detail"]


@pytest.mark.asyncio
async def test_workspace_cannot_access_default_workspace_resources(http: AsyncClient) -> None:
    # 1. Create tool and agent in default workspace (without X-Workspace-ID header)
    default_tool = (
        await http.post("/api/v1/tools", json={**TOOL_PAYLOAD, "name": "default_tool"})
    ).json()
    default_agent = (
        await http.post("/api/v1/agents", json={**AGENT_PAYLOAD, "name": "default_agent"})
    ).json()

    # 2. Attempt access from workspace Beta -> MUST return 404
    tool_cross_patch = await http.patch(
        f"/api/v1/tools/{default_tool['id']}",
        json={"enabled": False},
        headers={"X-Workspace-ID": "beta"},
    )
    assert tool_cross_patch.status_code == 404

    tool_cross_delete = await http.delete(
        f"/api/v1/tools/{default_tool['id']}",
        headers={"X-Workspace-ID": "beta"},
    )
    assert tool_cross_delete.status_code == 404

    agent_cross_get = await http.get(
        f"/api/v1/agents/{default_agent['id']}",
        headers={"X-Workspace-ID": "beta"},
    )
    assert agent_cross_get.status_code == 404

    agent_cross_delete = await http.delete(
        f"/api/v1/agents/{default_agent['id']}",
        headers={"X-Workspace-ID": "beta"},
    )
    assert agent_cross_delete.status_code == 404

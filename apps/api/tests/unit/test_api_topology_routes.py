"""`GET /topology` — the graph assembled from a session double rather than a database.

The same seam `test_api_stats` uses: what this route owns is the assembly of nodes and edges
out of rows the repositories already load, and none of that needs Postgres. What only the
real thing can confirm — that the eager loads really come back populated, that a cycle of
chaining edges really round-trips — belongs to `tests/integration/test_api_topology.py`.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select

from enxame.api import main
from enxame.api.deps import get_session
from enxame.config import get_settings
from enxame.db.models import AgentRow, AgentSubagentRow, TriggerRow

AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
SUBAGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a2")
OTHER_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a3")
TRIGGER_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c1")

CREATED_AT = datetime(2026, 8, 29, tzinfo=UTC)


def make_agent_row(agent_id: uuid.UUID, **overrides: Any) -> AgentRow:
    fields: dict[str, Any] = {
        "id": agent_id,
        "name": f"agent-{agent_id.hex[-4:]}",
        "objective": "Do something useful.",
        "provider": "anthropic",
        "model": "claude-opus-5",
        "provider_params": {},
        "max_iterations": 15,
        "status": "active",
        "tools": [],
        "knowledge_bases": [],
        "subagents": [],
    }
    fields.update(overrides)
    row = AgentRow(**fields)
    row.created_at = CREATED_AT
    return row


def make_link(coordinator_id: uuid.UUID, subagent_id: uuid.UUID) -> AgentSubagentRow:
    return AgentSubagentRow(
        coordinator_id=coordinator_id,
        subagent_id=subagent_id,
        alias="helper",
        task_hint="Help with the task.",
    )


def make_trigger_row(**overrides: Any) -> TriggerRow:
    fields: dict[str, Any] = {
        "id": TRIGGER_ID,
        "name": "daily report",
        "type": "cron",
        "agent_id": AGENT_ID,
        "input_template": "Summarise yesterday.",
        "cron_expression": "0 8 * * *",
        "timezone": "America/Sao_Paulo",
        "enabled": True,
        "next_run_at": None,
        "last_run_at": None,
        "webhook_token": None,
        "source_agent_id": None,
        "on_status": None,
    }
    fields.update(overrides)
    row = TriggerRow(**fields)
    row.created_at = CREATED_AT
    return row


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> list[Any]:
        return self._rows


class FakeSession:
    """Answers the two reads the route makes: the agents, and the triggers."""

    def __init__(
        self,
        *,
        agents: list[AgentRow] | None = None,
        triggers: list[TriggerRow] | None = None,
        workspaces: list[Any] | None = None,
    ) -> None:
        self._agents = agents or []
        self._triggers = triggers or []
        self._workspaces = {getattr(w, "id", None): w for w in (workspaces or [])}

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any | None:
        return self._workspaces.get(identity)

    async def execute(self, statement: Any) -> FakeResult:
        assert isinstance(statement, Select)
        entity = statement.column_descriptions[0]["entity"]
        if entity is AgentRow:
            return FakeResult(list(self._agents))
        assert entity is TriggerRow
        return FakeResult(list(self._triggers))


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client(api: ModuleType, session: FakeSession) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def get_topology(
    api: ModuleType, session: FakeSession, headers: dict[str, str] | None = None
) -> dict[str, Any]:
    async with client(api, session) as http:
        response = await http.get("/api/v1/topology", headers=headers)
    assert response.status_code == 200
    return response.json()


async def test_an_agent_node_carries_its_counts(api: ModuleType) -> None:
    from enxame.db.models import KnowledgeBaseRow, ToolRow

    tool = ToolRow(
        id=uuid.uuid4(),
        kind="http",
        name="get_order",
        description="Looks up an order.",
        input_schema={"type": "object", "properties": {}},
        config={"method": "GET", "url_template": "https://api.example.com/o"},
        enabled=True,
    )
    base = KnowledgeBaseRow(
        id=uuid.uuid4(),
        name="runbooks",
        description="Operational runbooks.",
        embedding_provider="fastembed",
        embedding_model="a-model",
        embedding_dim=384,
    )
    agent = make_agent_row(
        AGENT_ID,
        status="paused",
        tools=[tool],
        knowledge_bases=[base],
        subagents=[make_link(AGENT_ID, SUBAGENT_ID)],
    )
    body = await get_topology(api, FakeSession(agents=[agent]))

    (node,) = body["nodes"]
    assert node["kind"] == "agent"
    assert node["id"] == str(AGENT_ID)
    assert node["status"] == "paused"
    assert node["provider"] == "anthropic"
    assert node["model"] == "claude-opus-5"
    assert node["tool_count"] == 1
    assert node["knowledge_base_count"] == 1
    assert node["subagent_count"] == 1


async def test_an_agent_with_no_edges_still_appears(api: ModuleType) -> None:
    """User Story 7: an orphan agent is a fact worth showing, not a reason to drop the node."""
    lonely = make_agent_row(AGENT_ID)
    body = await get_topology(api, FakeSession(agents=[lonely]))

    assert [node["id"] for node in body["nodes"]] == [str(AGENT_ID)]
    assert body["edges"] == []


async def test_a_delegation_becomes_an_edge_from_coordinator_to_subagent(
    api: ModuleType,
) -> None:
    coordinator = make_agent_row(AGENT_ID, subagents=[make_link(AGENT_ID, SUBAGENT_ID)])
    subagent = make_agent_row(SUBAGENT_ID)
    body = await get_topology(api, FakeSession(agents=[coordinator, subagent]))

    (edge,) = body["edges"]
    assert edge == {
        "from_id": str(AGENT_ID),
        "to_id": str(SUBAGENT_ID),
        "kind": "delegation",
        "enabled": True,
    }


async def test_a_cron_trigger_becomes_a_node_and_an_edge_to_its_agent(api: ModuleType) -> None:
    agent = make_agent_row(AGENT_ID)
    trigger = make_trigger_row(type="cron", agent_id=AGENT_ID, cron_expression="0 8 * * *")
    body = await get_topology(api, FakeSession(agents=[agent], triggers=[trigger]))

    trigger_nodes = [node for node in body["nodes"] if node["kind"] == "trigger"]
    (node,) = trigger_nodes
    assert node["id"] == str(TRIGGER_ID)
    assert node["type"] == "cron"
    assert node["enabled"] is True
    assert node["cron_expression"] == "0 8 * * *"

    (edge,) = body["edges"]
    assert edge == {
        "from_id": str(TRIGGER_ID),
        "to_id": str(AGENT_ID),
        "kind": "trigger",
        "enabled": True,
    }


async def test_a_webhook_trigger_node_carries_no_cron_expression(api: ModuleType) -> None:
    agent = make_agent_row(AGENT_ID)
    trigger = make_trigger_row(
        id=TRIGGER_ID,
        type="webhook",
        agent_id=AGENT_ID,
        cron_expression=None,
        timezone=None,
        webhook_token="secret-token",
    )
    body = await get_topology(api, FakeSession(agents=[agent], triggers=[trigger]))

    (node,) = [node for node in body["nodes"] if node["kind"] == "trigger"]
    assert node["type"] == "webhook"
    assert node["cron_expression"] is None
    # The token never reaches this model at all, unlike ``TriggerOut``'s ``has_webhook_token``.
    assert "webhook_token" not in node


async def test_an_agent_completion_trigger_becomes_a_chaining_edge_with_no_node(
    api: ModuleType,
) -> None:
    """§ ticket 01: the row exists, but the operator sees the relation, not the trigger."""
    source = make_agent_row(AGENT_ID)
    target = make_agent_row(SUBAGENT_ID)
    trigger = make_trigger_row(
        type="agent_completion",
        agent_id=SUBAGENT_ID,
        source_agent_id=AGENT_ID,
        cron_expression=None,
        timezone=None,
        on_status=["succeeded"],
    )
    body = await get_topology(api, FakeSession(agents=[source, target], triggers=[trigger]))

    assert [node["kind"] for node in body["nodes"]] == ["agent", "agent"]
    (edge,) = body["edges"]
    assert edge == {
        "from_id": str(AGENT_ID),
        "to_id": str(SUBAGENT_ID),
        "kind": "chaining",
        "enabled": True,
    }


async def test_a_disabled_chaining_trigger_produces_a_disabled_edge(api: ModuleType) -> None:
    """User Story 14: the graph shows a disabled trigger as disabled — and a chaining edge,
    which has no node of its own to carry that state, has to carry it itself."""
    source = make_agent_row(AGENT_ID)
    target = make_agent_row(SUBAGENT_ID)
    trigger = make_trigger_row(
        type="agent_completion",
        agent_id=SUBAGENT_ID,
        source_agent_id=AGENT_ID,
        cron_expression=None,
        timezone=None,
        on_status=["succeeded"],
        enabled=False,
    )
    body = await get_topology(api, FakeSession(agents=[source, target], triggers=[trigger]))

    (edge,) = body["edges"]
    assert edge["enabled"] is False


async def test_a_chaining_cycle_does_not_break_the_response(api: ModuleType) -> None:
    """A -> B -> A is a loop the system permits by design (up to MAX_CHAIN_DEPTH)."""
    a = make_agent_row(AGENT_ID)
    b = make_agent_row(SUBAGENT_ID)
    there = make_trigger_row(
        id=uuid.uuid4(),
        type="agent_completion",
        agent_id=SUBAGENT_ID,
        source_agent_id=AGENT_ID,
        cron_expression=None,
        timezone=None,
        on_status=["succeeded"],
    )
    back = make_trigger_row(
        id=uuid.uuid4(),
        type="agent_completion",
        agent_id=AGENT_ID,
        source_agent_id=SUBAGENT_ID,
        cron_expression=None,
        timezone=None,
        on_status=["succeeded"],
    )
    body = await get_topology(api, FakeSession(agents=[a, b], triggers=[there, back]))

    assert len(body["nodes"]) == 2
    assert {(edge["from_id"], edge["to_id"]) for edge in body["edges"]} == {
        (str(AGENT_ID), str(SUBAGENT_ID)),
        (str(SUBAGENT_ID), str(AGENT_ID)),
    }


async def test_a_manual_trigger_is_a_node_too(api: ModuleType) -> None:
    agent = make_agent_row(AGENT_ID)
    trigger = make_trigger_row(
        type="manual", agent_id=AGENT_ID, cron_expression=None, timezone=None
    )
    body = await get_topology(api, FakeSession(agents=[agent], triggers=[trigger]))

    (node,) = [node for node in body["nodes"] if node["kind"] == "trigger"]
    assert node["type"] == "manual"


async def test_archived_agents_are_included(api: ModuleType) -> None:
    """Unlike ``GET /agents``'s default: an archived agent's wiring is still a fact."""
    archived = make_agent_row(AGENT_ID, status="archived")
    body = await get_topology(api, FakeSession(agents=[archived]))

    assert body["nodes"][0]["status"] == "archived"


async def test_topology_is_isolated_to_active_workspace(api: ModuleType) -> None:
    """Agents from other workspaces must not leak into the active workspace topology."""
    from enxame.db.models import WorkspaceRow

    ws1_id = uuid.UUID("0192f0c0-0000-7000-8000-000000000001")
    ws2_id = uuid.UUID("0192f0c0-0000-7000-8000-000000000002")

    ws1 = WorkspaceRow(
        id=ws1_id,
        slug="ws1",
        name="Workspace 1",
        status="active",
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )
    ws2 = WorkspaceRow(
        id=ws2_id,
        slug="ws2",
        name="Workspace 2",
        status="active",
        created_at=CREATED_AT,
        updated_at=CREATED_AT,
    )

    agent_ws1 = make_agent_row(AGENT_ID, workspace_id=ws1_id, name="ws1-agent")
    agent_ws2 = make_agent_row(OTHER_ID, workspace_id=ws2_id, name="ws2-agent")

    body_ws1 = await get_topology(
        api,
        FakeSession(agents=[agent_ws1, agent_ws2], workspaces=[ws1, ws2]),
        headers={"X-Workspace-ID": str(ws1_id)},
    )
    node_names = [n["name"] for n in body_ws1["nodes"] if n["kind"] == "agent"]
    assert "ws1-agent" in node_names
    assert "ws2-agent" not in node_names

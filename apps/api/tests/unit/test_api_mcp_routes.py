"""Test registering and executing an MCP tool via API routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
import respx
from httpx import ASGITransport, AsyncClient, Response

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import ToolRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

PUBLIC_IP = "93.184.216.34"
MCP_SERVER_URL = f"https://{PUBLIC_IP}/sse"
MCP_MESSAGE_URL = f"https://{PUBLIC_IP}/messages?sessionId=session-mcp"


class FakeToolSession:
    def __init__(self) -> None:
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {
            DEFAULT_WORKSPACE_ID: WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default",
                status="active",
            )
        }
        self.tools: dict[uuid.UUID, ToolRow] = {}

    async def execute(self, statement: Any, params: Any = None) -> Any:
        sql = str(statement.compile())
        if "FROM tools" in sql:
            return FakeResult(list(self.tools.values()))
        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is ToolRow:
            return self.tools.get(ident)
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, ToolRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = datetime.now(UTC)
            self.tools[instance.id] = instance

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> list[Any]:
        return self._rows


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    session = FakeToolSession()
    app.dependency_overrides[get_session] = lambda: session
    return app


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_register_and_test_mcp_tool_via_api(http: AsyncClient) -> None:
    async with respx.mock(assert_all_called=False) as respx_mock:
        respx_mock.get(MCP_SERVER_URL).mock(
            return_value=Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text="event: endpoint\ndata: /messages?sessionId=session-mcp\n\n",
            )
        )
        respx_mock.post(MCP_MESSAGE_URL).mock(
            return_value=Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {
                        "content": [{"type": "text", "text": "Pong"}],
                        "isError": False,
                    },
                },
            )
        )

        # 1. Register MCP tool
        mcp_payload = {
            "kind": "mcp",
            "name": "ping_service",
            "description": "Ping external service via MCP",
            "input_schema": {"type": "object", "properties": {}},
            "config": {
                "server_url": MCP_SERVER_URL,
                "tool_name": "ping",
                "transport": "sse",
            },
        }
        res = await http.post("/api/v1/tools", json=mcp_payload)
        assert res.status_code == 201
        tool_id = res.json()["id"]

        # 2. Test MCP tool
        test_res = await http.post(f"/api/v1/tools/{tool_id}/test", json={"input": {}})
        assert test_res.status_code == 200
        assert "Pong" in test_res.json()["content"]

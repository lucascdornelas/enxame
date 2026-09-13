"""Unit tests for MCP (Model Context Protocol) tool execution and discovery."""

from __future__ import annotations

import json

import pytest
import respx
from httpx import Response

from enxame.adapters.mcp_tool import McpClient, McpToolExecutor
from enxame.domain.models import Tool, ToolKind
from enxame.domain.protocols import ToolContext

PUBLIC_IP = "93.184.216.34"
MCP_SERVER_URL = f"https://{PUBLIC_IP}/sse"
MCP_MESSAGE_URL = f"https://{PUBLIC_IP}/messages?sessionId=session-123"

SAMPLE_TOOL = Tool(
    id="11111111-1111-1111-1111-111111111111",
    kind=ToolKind.MCP,
    name="postgres_query",
    description="Query postgres database",
    input_schema={
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    },
    config={
        "server_url": MCP_SERVER_URL,
        "tool_name": "query_db",
        "transport": "sse",
        "auth_header": "Bearer secret-token",
    },
    enabled=True,
)


@pytest.mark.asyncio
async def test_mcp_client_tools_list_discovery() -> None:
    async with respx.mock(assert_all_called=False) as respx_mock:
        # Mock SSE connection handshake returning endpoint event
        respx_mock.get(MCP_SERVER_URL).mock(
            return_value=Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text="event: endpoint\ndata: /messages?sessionId=session-123\n\n",
            )
        )
        # Mock tools/list JSON-RPC call
        respx_mock.post(MCP_MESSAGE_URL).mock(
            return_value=Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {
                        "tools": [
                            {
                                "name": "query_db",
                                "description": "Run read-only SQL query",
                                "inputSchema": {
                                    "type": "object",
                                    "properties": {"query": {"type": "string"}},
                                    "required": ["query"],
                                },
                            }
                        ]
                    },
                },
            )
        )

        client = McpClient(
            server_url=MCP_SERVER_URL,
            auth_header="Bearer secret-token",
            resolver=lambda _: [PUBLIC_IP],
        )
        tools = await client.list_tools()
        assert len(tools) == 1
        assert tools[0]["name"] == "query_db"
        assert tools[0]["description"] == "Run read-only SQL query"


@pytest.mark.asyncio
async def test_mcp_tool_executor_call_success() -> None:
    async with respx.mock(assert_all_called=False) as respx_mock:
        respx_mock.get(MCP_SERVER_URL).mock(
            return_value=Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text="event: endpoint\ndata: /messages?sessionId=session-123\n\n",
            )
        )
        respx_mock.post(MCP_MESSAGE_URL).mock(
            return_value=Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "result": {
                        "content": [
                            {"type": "text", "text": json.dumps([{"id": 1, "name": "Alice"}])}
                        ],
                        "isError": False,
                    },
                },
            )
        )

        executor = McpToolExecutor(resolver=lambda _: [PUBLIC_IP])
        result = await executor.execute(
            SAMPLE_TOOL,
            payload={"query": "SELECT * FROM users"},
            context=ToolContext(run_id="run-1", workspace_id="ws-1"),
        )
        assert result.is_error is False
        assert "Alice" in result.content


@pytest.mark.asyncio
async def test_mcp_tool_executor_handles_server_error() -> None:
    async with respx.mock(assert_all_called=False) as respx_mock:
        respx_mock.get(MCP_SERVER_URL).mock(
            return_value=Response(
                200,
                headers={"Content-Type": "text/event-stream"},
                text="event: endpoint\ndata: /messages?sessionId=session-123\n\n",
            )
        )
        respx_mock.post(MCP_MESSAGE_URL).mock(
            return_value=Response(
                200,
                json={
                    "jsonrpc": "2.0",
                    "id": 1,
                    "error": {"code": -32603, "message": "Table not found"},
                },
            )
        )

        executor = McpToolExecutor(resolver=lambda _: [PUBLIC_IP])
        result = await executor.execute(
            SAMPLE_TOOL,
            payload={"query": "SELECT * FROM invalid_table"},
            context=ToolContext(run_id="run-1", workspace_id="ws-1"),
        )
        assert result.is_error is True
        assert "Table not found" in result.content


@pytest.mark.asyncio
async def test_mcp_tool_executor_blocks_ssrf_and_private_addresses() -> None:
    local_tool = Tool(
        id="22222222-2222-2222-2222-222222222222",
        kind=ToolKind.MCP,
        name="internal_mcp",
        description="Internal MCP",
        input_schema={"type": "object", "properties": {}},
        config={
            "server_url": "https://internal.example.com/sse",
            "tool_name": "dump",
            "transport": "sse",
        },
        enabled=True,
    )
    executor = McpToolExecutor(resolver=lambda _: ["127.0.0.1"], allow_private=False)
    result = await executor.execute(
        local_tool,
        payload={},
        context=ToolContext(run_id="run-1", workspace_id="ws-1"),
    )
    assert result.is_error is True
    assert "blocked" in result.content.lower() or "not allowed" in result.content.lower()

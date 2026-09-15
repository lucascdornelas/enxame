"""Integration tests for GET /api/v1/workspaces/export-blueprint against a real database."""

from __future__ import annotations

import uuid

import pytest
import yaml
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.domain.blueprints import Blueprint

pytestmark = pytest.mark.integration


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


@pytest.mark.asyncio
async def test_export_blueprint_integration() -> None:
    async with await client() as http:
        # Create a workspace
        ws_slug = unique("ws")
        ws_resp = await http.post(
            "/api/v1/workspaces",
            json={"slug": ws_slug, "name": f"Workspace {ws_slug}"},
        )
        assert ws_resp.status_code == 201
        ws_id = ws_resp.json()["id"]

        headers = {"X-Workspace-ID": ws_id}

        # Create a tool with sensitive headers in this workspace
        tool_name = unique("http_tool")
        tool_resp = await http.post(
            "/api/v1/tools",
            headers=headers,
            json={
                "name": tool_name,
                "kind": "http",
                "description": "Integration test tool",
                "input_schema": {
                    "type": "object",
                    "properties": {"query": {"type": "string"}},
                },
                "config": {
                    "method": "GET",
                    "url_template": "https://httpbin.org/get?q={query}",
                    "headers": {
                        "Authorization": "Bearer super-secret-live-token",
                    },
                },
            },
        )
        assert tool_resp.status_code == 201

        # Create an agent in this workspace
        agent_name = unique("agent")
        agent_resp = await http.post(
            "/api/v1/agents",
            headers=headers,
            json={
                "name": agent_name,
                "objective": "Integration test agent objective",
                "tools": [tool_resp.json()["id"]],
            },
        )
        assert agent_resp.status_code == 201

        # Create a trigger in this workspace
        trigger_name = unique("cron_trig")
        trig_resp = await http.post(
            "/api/v1/triggers",
            headers=headers,
            json={
                "name": trigger_name,
                "type": "cron",
                "agent_id": agent_resp.json()["id"],
                "input_template": "Hello trigger",
                "cron_expression": "0 0 * * *",
                "timezone": "UTC",
            },
        )
        assert trig_resp.status_code == 201

        # Export blueprint for this workspace
        export_resp = await http.get(
            "/api/v1/workspaces/export-blueprint",
            headers=headers,
        )
        assert export_resp.status_code == 200
        assert "application/x-yaml" in export_resp.headers.get("content-type", "")
        content_disp = export_resp.headers.get("content-disposition", "")
        assert "attachment" in content_disp
        assert f"blueprint-{ws_slug}.yaml" in content_disp

        # Verify no clear secrets leaked
        assert "super-secret-live-token" not in export_resp.text

        # Parse YAML and validate into Blueprint
        parsed = yaml.safe_load(export_resp.text)
        blueprint = Blueprint.model_validate(parsed)
        assert blueprint.version == "3.0"
        assert blueprint.metadata.name == f"Workspace {ws_slug}"

        # Check tool, agent, trigger are in blueprint
        assert any(t.name == tool_name for t in blueprint.tools)
        assert any(a.name == agent_name for a in blueprint.agents)
        assert any(tr.name == trigger_name for tr in blueprint.triggers)

        # Check that the sanitized variable was captured
        assert any(
            v.secret and f"TOOL_{tool_name.upper()}_BEARER_TOKEN" in v.name
            for v in blueprint.variables
        )

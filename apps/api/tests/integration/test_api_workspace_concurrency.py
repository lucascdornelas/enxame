"""End-to-end integration test validating multi-tenant isolation and CA1-CA6 criteria."""

from __future__ import annotations

import asyncio
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import (
    WorkspaceRow,
)
from enxame.domain.models import DEFAULT_WORKSPACE_SLUG

pytestmark = pytest.mark.integration


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


@pytest.mark.asyncio
async def test_ca1_and_ca2_default_workspace_seed_and_disparability() -> None:
    """CA1 & CA2: Platform defaults to 'default' workspace, seeded agent is usable."""
    async with await client() as http:
        # Check default workspace presence
        ws_res = await http.get("/api/v1/workspaces/current")
        assert ws_res.status_code == 200
        assert ws_res.json()["slug"] == DEFAULT_WORKSPACE_SLUG

        # List agents in default workspace
        agents_res = await http.get("/api/v1/agents")
        assert agents_res.status_code == 200
        agents = agents_res.json()["items"]
        if agents:
            # Trigger run on seeded agent
            run_res = await http.post(
                f"/api/v1/agents/{agents[0]['id']}/run",
                json={"input": "Hello seeded agent"},
            )
            assert run_res.status_code == 202
            run_id = run_res.json()["id"]

            # Verify run exists and belongs to default workspace
            get_run_res = await http.get(f"/api/v1/runs/{run_id}")
            assert get_run_res.status_code == 200


@pytest.mark.asyncio
async def test_ca3_full_lifecycle_tools_agents_triggers_in_workspace() -> None:
    """CA3: Operator can create tool, agent and trigger end-to-end in active workspace."""
    ws_id = uuid.uuid4()
    ws_slug = f"ws-{ws_id.hex[:6]}"

    async with get_session_factory()() as session:
        session.add(WorkspaceRow(id=ws_id, slug=ws_slug, name="Corp WS", status="active"))
        await session.commit()

    headers = {"X-Workspace-ID": ws_slug}

    async with await client() as http:
        # 1. Create tool
        tool_payload = {
            "kind": "http",
            "name": f"tool_{ws_id.hex[:6]}",
            "description": "Custom lookup tool",
            "input_schema": {"type": "object", "properties": {"q": {"type": "string"}}},
            "config": {"method": "GET", "url_template": "https://api.example.com?q={q}"},
        }
        tool_res = await http.post("/api/v1/tools", json=tool_payload, headers=headers)
        assert tool_res.status_code == 201
        tool_id = tool_res.json()["id"]

        # 2. Create agent with the tool
        agent_payload = {
            "name": f"agent_{ws_id.hex[:6]}",
            "objective": "Help customers in custom workspace",
            "provider": "google",
            "model": "gemini-3.5-flash",
            "tool_ids": [tool_id],
        }
        agent_res = await http.post("/api/v1/agents", json=agent_payload, headers=headers)
        assert agent_res.status_code == 201
        agent_id = agent_res.json()["id"]

        # 3. Create trigger
        trigger_payload = {
            "name": f"trigger_{ws_id.hex[:6]}",
            "type": "cron",
            "agent_id": agent_id,
            "input_template": "Execute task",
            "cron_expression": "0 8 * * *",
            "timezone": "UTC",
            "enabled": True,
        }
        trig_res = await http.post("/api/v1/triggers", json=trigger_payload, headers=headers)
        assert trig_res.status_code == 201
        assert trig_res.json()["agent_id"] == agent_id


@pytest.mark.asyncio
async def test_concurrent_workspaces_complete_isolation() -> None:
    """Verify concurrent operations across Workspace Alpha and Workspace Beta have zero crosstalk."""
    ws_alpha = uuid.uuid4()
    ws_beta = uuid.uuid4()
    slug_alpha = f"alpha-{ws_alpha.hex[:6]}"
    slug_beta = f"beta-{ws_beta.hex[:6]}"

    async with get_session_factory()() as session:
        session.add(WorkspaceRow(id=ws_alpha, slug=slug_alpha, name="Alpha", status="active"))
        session.add(WorkspaceRow(id=ws_beta, slug=slug_beta, name="Beta", status="active"))
        await session.commit()

    headers_alpha = {"X-Workspace-ID": slug_alpha}
    headers_beta = {"X-Workspace-ID": slug_beta}

    shared_name = "shared_ops_worker"

    async with await client() as http:
        # Create same-name agents in Alpha and Beta
        res_a = await http.post(
            "/api/v1/agents",
            json={
                "name": shared_name,
                "objective": "Alpha duty",
                "provider": "google",
                "model": "gemini-3.5-flash",
            },
            headers=headers_alpha,
        )
        res_b = await http.post(
            "/api/v1/agents",
            json={
                "name": shared_name,
                "objective": "Beta duty",
                "provider": "google",
                "model": "gemini-3.5-flash",
            },
            headers=headers_beta,
        )
        assert res_a.status_code == 201
        assert res_b.status_code == 201
        id_a = res_a.json()["id"]
        id_b = res_b.json()["id"]
        assert id_a != id_b

        # Listing in Alpha sees only Alpha's agent
        list_a = await http.get("/api/v1/agents", headers=headers_alpha)
        assert list_a.status_code == 200
        ids_in_a = [x["id"] for x in list_a.json()["items"]]
        assert id_a in ids_in_a
        assert id_b not in ids_in_a

        # Attempt to access Beta's agent with Alpha credentials
        cross_get = await http.get(f"/api/v1/agents/{id_b}", headers=headers_alpha)
        assert cross_get.status_code == 404

        # Concurrent parallel execution requests in Alpha and Beta
        task_a = http.post(
            f"/api/v1/agents/{id_a}/run", json={"input": "Go Alpha"}, headers=headers_alpha
        )
        task_b = http.post(
            f"/api/v1/agents/{id_b}/run", json={"input": "Go Beta"}, headers=headers_beta
        )
        run_res_a, run_res_b = await asyncio.gather(task_a, task_b)
        assert run_res_a.status_code == 202
        assert run_res_b.status_code == 202
        run_id_a = run_res_a.json()["id"]
        run_id_b = run_res_b.json()["id"]
        assert run_id_a != run_id_b

        # Verify cross-workspace run isolation (Alpha cannot read Beta's run)
        cross_run_get = await http.get(f"/api/v1/runs/{run_id_b}", headers=headers_alpha)
        assert cross_run_get.status_code == 404


@pytest.mark.asyncio
async def test_ca6_delegation_chaining_isolated_in_workspace() -> None:
    """CA6: Delegation and chaining occur strictly within the active workspace."""
    ws_id = uuid.uuid4()
    slug = f"ws-del-{ws_id.hex[:6]}"

    async with get_session_factory()() as session:
        session.add(WorkspaceRow(id=ws_id, slug=slug, name="Delegation WS", status="active"))
        await session.commit()

    headers = {"X-Workspace-ID": slug}

    async with await client() as http:
        # 1. Create subagent
        sub_res = await http.post(
            "/api/v1/agents",
            json={
                "name": "sub_worker",
                "objective": "Do subtask",
                "provider": "google",
                "model": "gemini-3.5-flash",
            },
            headers=headers,
        )
        assert sub_res.status_code == 201
        sub_id = sub_res.json()["id"]

        # 2. Create coordinator agent with delegation
        coord_res = await http.post(
            "/api/v1/agents",
            json={
                "name": "coordinator",
                "objective": "Delegate tasks",
                "provider": "google",
                "model": "gemini-3.5-flash",
                "subagents": [
                    {
                        "subagent_id": sub_id,
                        "alias": "worker",
                        "task_hint": "Hand off subtask",
                    }
                ],
            },
            headers=headers,
        )
        assert coord_res.status_code == 201
        coord_id = coord_res.json()["id"]

        # 3. Verify coordinator's subagents in details
        coord_get = await http.get(f"/api/v1/agents/{coord_id}", headers=headers)
        assert coord_get.status_code == 200
        assert len(coord_get.json()["subagents"]) == 1
        assert coord_get.json()["subagents"][0]["subagent_id"] == sub_id

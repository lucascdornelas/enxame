"""Integration tests for trigger and run isolation across workspaces."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow, TriggerRow, WorkspaceRow

pytestmark = pytest.mark.integration


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


@pytest.mark.asyncio
async def test_runs_and_triggers_isolated_in_db() -> None:
    ws_alpha = uuid.uuid4()
    ws_beta = uuid.uuid4()

    async with get_session_factory()() as session:
        # Create workspaces
        session.add(
            WorkspaceRow(
                id=ws_alpha, slug=f"alpha-{ws_alpha.hex[:6]}", name="Alpha", status="active"
            )
        )
        session.add(
            WorkspaceRow(id=ws_beta, slug=f"beta-{ws_beta.hex[:6]}", name="Beta", status="active")
        )
        await session.flush()

        # Create agents
        agent_alpha = AgentRow(
            id=uuid.uuid4(),
            workspace_id=ws_alpha,
            name=f"agent_alpha_{uuid.uuid4().hex[:6]}",
            objective="Help",
            provider="google",
            model="gemini-3.5-flash",
            status="active",
        )
        agent_beta = AgentRow(
            id=uuid.uuid4(),
            workspace_id=ws_beta,
            name=f"agent_beta_{uuid.uuid4().hex[:6]}",
            objective="Help",
            provider="google",
            model="gemini-3.5-flash",
            status="active",
        )
        session.add_all([agent_alpha, agent_beta])
        await session.flush()

        # Create triggers
        trig_alpha = TriggerRow(
            id=uuid.uuid4(),
            workspace_id=ws_alpha,
            agent_id=agent_alpha.id,
            name="trig_alpha",
            type="cron",
            cron_expression="0 10 * * *",
            timezone="UTC",
            input_template="Run Alpha",
            enabled=True,
        )
        trig_beta = TriggerRow(
            id=uuid.uuid4(),
            workspace_id=ws_beta,
            agent_id=agent_beta.id,
            name="trig_beta",
            type="cron",
            cron_expression="0 10 * * *",
            timezone="UTC",
            input_template="Run Beta",
            enabled=True,
        )
        session.add_all([trig_alpha, trig_beta])
        await session.flush()

        # Create runs
        run_alpha = RunRow(
            id=uuid.uuid4(),
            workspace_id=ws_alpha,
            agent_id=agent_alpha.id,
            input="Alpha Input",
            status="succeeded",
            iterations=1,
            input_tokens=10,
            output_tokens=20,
            cost_cents=0,
        )
        run_beta = RunRow(
            id=uuid.uuid4(),
            workspace_id=ws_beta,
            agent_id=agent_beta.id,
            input="Beta Input",
            status="succeeded",
            iterations=1,
            input_tokens=10,
            output_tokens=20,
            cost_cents=0,
        )
        session.add_all([run_alpha, run_beta])
        await session.commit()

    async with await client() as http:
        # Check runs list from Alpha
        runs_alpha = await http.get("/api/v1/runs", headers={"X-Workspace-ID": str(ws_alpha)})
        assert runs_alpha.status_code == 200
        alpha_run_ids = [r["id"] for r in runs_alpha.json()["items"]]
        assert str(run_alpha.id) in alpha_run_ids
        assert str(run_beta.id) not in alpha_run_ids

        # Access Alpha's run from Beta -> 404
        cross_run = await http.get(
            f"/api/v1/runs/{run_alpha.id}", headers={"X-Workspace-ID": str(ws_beta)}
        )
        assert cross_run.status_code == 404

        # Check triggers list from Alpha
        trig_res = await http.get("/api/v1/triggers", headers={"X-Workspace-ID": str(ws_alpha)})
        assert trig_res.status_code == 200
        alpha_trig_ids = [t["id"] for t in trig_res.json()["items"]]
        assert str(trig_alpha.id) in alpha_trig_ids
        assert str(trig_beta.id) not in alpha_trig_ids

        # Access Alpha's trigger from Beta -> 404
        cross_trig = await http.get(
            f"/api/v1/triggers/{trig_alpha.id}", headers={"X-Workspace-ID": str(ws_beta)}
        )
        assert cross_trig.status_code == 404

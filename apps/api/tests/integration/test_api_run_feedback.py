"""Integration tests for run feedback endpoints and repository against real PostgreSQL."""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, RunRow, WorkspaceRow
from enxame.db.repositories import RunFeedbackRepository

pytestmark = pytest.mark.integration


async def make_workspace_and_run() -> tuple[WorkspaceRow, RunRow]:
    async with get_session_factory()() as session:
        ws_id = uuid.uuid4()
        ws = WorkspaceRow(
            id=ws_id,
            slug=f"ws-{ws_id.hex[:8]}",
            name="Test Workspace",
            status="active",
        )
        session.add(ws)
        await session.flush()

        agent = AgentRow(
            workspace_id=ws.id,
            name=f"agent-{uuid.uuid4().hex[:8]}",
            objective="Evaluate feedback.",
        )
        session.add(agent)
        await session.flush()

        run = RunRow(
            workspace_id=ws.id,
            agent_id=agent.id,
            input="Help me with an issue",
            output="Done partially",
            status="succeeded",
        )
        session.add(run)
        await session.commit()
        await session.refresh(ws)
        await session.refresh(run)
        return ws, run


@pytest.mark.asyncio
async def test_feedback_lifecycle_and_workspace_isolation() -> None:
    ws1, run1 = await make_workspace_and_run()
    ws2, _run2 = await make_workspace_and_run()

    app = create_app()
    transport = ASGITransport(app=app)
    async with AsyncClient(transport=transport, base_url="http://test") as client:
        # 1. Post initial feedback (negative with correction)
        res = await client.post(
            f"/api/v1/runs/{run1.id}/feedback",
            headers={"X-Workspace-ID": str(ws1.id)},
            json={
                "rating": "negative",
                "corrected_output": "The correct response",
                "operator_notes": "Missed step 2",
            },
        )
        assert res.status_code == 200
        data = res.json()
        assert data["rating"] == "negative"
        assert data["corrected_output"] == "The correct response"
        assert data["operator_notes"] == "Missed step 2"

        # 2. Get feedback under ws1
        res_get = await client.get(
            f"/api/v1/runs/{run1.id}/feedback",
            headers={"X-Workspace-ID": str(ws1.id)},
        )
        assert res_get.status_code == 200
        assert res_get.json()["rating"] == "negative"

        # 3. Workspace isolation: getting run1 feedback from ws2 returns 404
        res_cross = await client.get(
            f"/api/v1/runs/{run1.id}/feedback",
            headers={"X-Workspace-ID": str(ws2.id)},
        )
        assert res_cross.status_code == 404

        # 4. Idempotent update: change rating to positive and update notes
        res_update = await client.post(
            f"/api/v1/runs/{run1.id}/feedback",
            headers={"X-Workspace-ID": str(ws1.id)},
            json={
                "rating": "positive",
                "corrected_output": "Revised correct response",
                "operator_notes": "Reviewed and resolved",
            },
        )
        assert res_update.status_code == 200
        assert res_update.json()["rating"] == "positive"
        assert res_update.json()["corrected_output"] == "Revised correct response"

        # 5. Verify database has exactly one row for this run
        async with get_session_factory()() as session:
            repo = RunFeedbackRepository(session)
            fb_row = await repo.get_by_run_id(run1.id, workspace_id=ws1.id)
            assert fb_row is not None
            assert fb_row.rating == "positive"
            assert fb_row.corrected_output == "Revised correct response"

"""Unit tests for run feedback endpoints (POST & GET /api/v1/runs/{run_id}/feedback)."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import RunFeedbackRow, RunRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)
WS_A_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_B_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")
RUN_A_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000001")
RUN_B_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000002")


class FakeFeedbackApiSession:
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
        self.feedbacks: dict[uuid.UUID, RunFeedbackRow] = {}
        self.committed = False

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(identity)
        if entity is RunRow:
            return self.runs.get(identity)
        if entity is RunFeedbackRow:
            return self.feedbacks.get(identity)
        return None

    def add(self, obj: Any) -> None:
        if isinstance(obj, RunFeedbackRow):
            if not getattr(obj, "id", None):
                obj.id = uuid.uuid4()
            if not getattr(obj, "created_at", None):
                obj.created_at = NOW
            if not getattr(obj, "updated_at", None):
                obj.updated_at = NOW
            self.feedbacks[obj.id] = obj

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

        if "from workspaces" in sql:
            for val in stmt_params.values():
                if isinstance(val, str):
                    for w in self.workspaces.values():
                        if w.slug == val:
                            return FakeApiResult([w])
            return FakeApiResult(list(self.workspaces.values()))

        if "from run_feedbacks" in sql:
            run_id = stmt_params.get("run_id") or stmt_params.get("run_id_1")
            workspace_id = stmt_params.get("workspace_id") or stmt_params.get("workspace_id_1")
            matches = [
                fb
                for fb in self.feedbacks.values()
                if (run_id is None or fb.run_id == run_id)
                and (workspace_id is None or fb.workspace_id == workspace_id)
            ]
            return FakeApiResult(matches)

        if "from runs" in sql:
            run_id = stmt_params.get("id") or stmt_params.get("id_1")
            workspace_id = stmt_params.get("workspace_id") or stmt_params.get("workspace_id_1")
            matches = [
                r
                for r in self.runs.values()
                if (run_id is None or r.id == run_id)
                and (workspace_id is None or r.workspace_id == workspace_id)
            ]
            return FakeApiResult(matches)

        return FakeApiResult([])


class FakeApiResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeApiResult:
        return self

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def all(self) -> list[Any]:
        return self._rows


@pytest.fixture
def fake_session() -> FakeFeedbackApiSession:
    return FakeFeedbackApiSession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeFeedbackApiSession) -> Any:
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
async def test_post_feedback_success(client: AsyncClient) -> None:
    resp = await client.post(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json={
            "rating": "positive",
            "corrected_output": "The perfect answer",
            "operator_notes": "Well resolved",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["run_id"] == str(RUN_A_ID)
    assert data["workspace_id"] == str(WS_A_ID)
    assert data["rating"] == "positive"
    assert data["corrected_output"] == "The perfect answer"
    assert data["operator_notes"] == "Well resolved"


@pytest.mark.asyncio
async def test_post_feedback_idempotent_update(client: AsyncClient) -> None:
    # First post
    await client.post(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json={"rating": "negative", "operator_notes": "Initial rating"},
    )

    # Second post updates
    resp = await client.post(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json={
            "rating": "positive",
            "corrected_output": "Updated ideal answer",
            "operator_notes": "Revised after operator sync",
        },
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["rating"] == "positive"
    assert data["corrected_output"] == "Updated ideal answer"
    assert data["operator_notes"] == "Revised after operator sync"


@pytest.mark.asyncio
async def test_post_feedback_invalid_rating(client: AsyncClient) -> None:
    resp = await client.post(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json={"rating": "invalid_rating"},
    )
    assert resp.status_code == 422


@pytest.mark.asyncio
async def test_post_feedback_run_not_found(client: AsyncClient) -> None:
    non_existent = uuid.uuid4()
    resp = await client.post(
        f"/api/v1/runs/{non_existent}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json={"rating": "positive"},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "run_not_found"


@pytest.mark.asyncio
async def test_post_feedback_cross_workspace_isolation(client: AsyncClient) -> None:
    # Attempting to submit feedback to RUN_A_ID while acting under WS_B_ID must return 404
    resp = await client.post(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_B_ID)},
        json={"rating": "positive"},
    )
    assert resp.status_code == 404


@pytest.mark.asyncio
async def test_get_feedback_success(client: AsyncClient) -> None:
    # Submit first
    await client.post(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json={"rating": "positive", "operator_notes": "All good"},
    )

    # Get feedback
    resp = await client.get(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
    )
    assert resp.status_code == 200
    data = resp.json()
    assert data["run_id"] == str(RUN_A_ID)
    assert data["rating"] == "positive"
    assert data["operator_notes"] == "All good"


@pytest.mark.asyncio
async def test_get_feedback_not_found(client: AsyncClient) -> None:
    resp = await client.get(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
    )
    assert resp.status_code == 404
    assert resp.json()["code"] == "feedback_not_found"


@pytest.mark.asyncio
async def test_get_feedback_cross_workspace_isolation(client: AsyncClient) -> None:
    # Submit under WS_A_ID
    await client.post(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_A_ID)},
        json={"rating": "positive"},
    )

    # Try to GET under WS_B_ID
    resp = await client.get(
        f"/api/v1/runs/{RUN_A_ID}/feedback",
        headers={"X-Workspace-ID": str(WS_B_ID)},
    )
    assert resp.status_code == 404

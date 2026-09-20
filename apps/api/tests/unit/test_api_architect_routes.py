"""Tests for the architect session routes, against a session that is a double.

Same seam as ``test_api_tool_routes`` and ``test_api_knowledge_routes``: what a handler
owns here is narrow — turning a row into a body, a missing row into a 404, and an RBAC
refusal into a 403 — and none of it needs Postgres. What is deliberately absent is the
chat endpoint: this router is CRUD only (Ticket 01), and the reasoning engine that writes
new turns is a later ticket.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import CurrentMember, get_current_member, get_session
from enxame.config import get_settings
from enxame.db.models import ArchitectSessionRow
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    User,
    Workspace,
    WorkspaceRole,
    WorkspaceStatus,
)

SESSION_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000e1")
USER_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000f1")
NOW = datetime(2026, 9, 19, 12, 0, tzinfo=UTC)


def make_row(**overrides: Any) -> ArchitectSessionRow:
    row = ArchitectSessionRow(
        id=SESSION_ID,
        workspace_id=DEFAULT_WORKSPACE_ID,
        user_id=USER_ID,
        title="Support triage design",
        messages=[{"role": "user", "content": "I need a triage flow"}],
        draft_yaml=None,
    )
    row.created_at = NOW
    row.updated_at = NOW
    for field, value in overrides.items():
        setattr(row, field, value)
    return row


class FakeResult:
    def __init__(self, rows: list[ArchitectSessionRow]) -> None:
        self._rows = rows

    def scalars(self) -> list[ArchitectSessionRow]:
        return self._rows


class FakeSession:
    """The calls ``ArchitectSessionRepository`` makes, and a record of what was asked."""

    def __init__(
        self,
        *,
        rows: list[ArchitectSessionRow] | None = None,
        found: ArchitectSessionRow | None = None,
    ) -> None:
        self._rows = rows or []
        self.found = found
        self.added: list[ArchitectSessionRow] = []
        self.deleted: list[ArchitectSessionRow] = []
        self.calls: list[str] = []

    async def execute(self, statement: Any) -> FakeResult:
        return FakeResult(self._rows)

    async def get(self, entity: Any, identity: Any, **_: Any) -> ArchitectSessionRow | None:
        return self.found

    def add(self, row: ArchitectSessionRow) -> None:
        self.added.append(row)

    async def delete(self, row: ArchitectSessionRow) -> None:
        self.deleted.append(row)

    async def flush(self) -> None:
        self.calls.append("flush")
        for row in self.added:
            if row.id is None:
                row.id = uuid.uuid4()
            row.created_at = NOW
            row.updated_at = NOW

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")


def make_member(role: WorkspaceRole) -> CurrentMember:
    return CurrentMember(
        user=User(id=USER_ID, email=f"{role.value}@example.com", created_at=NOW),
        workspace=Workspace(
            id=DEFAULT_WORKSPACE_ID,
            slug=DEFAULT_WORKSPACE_SLUG,
            name="Default Workspace",
            status=WorkspaceStatus.ACTIVE,
            created_at=NOW,
            updated_at=NOW,
        ),
        role=role,
        membership_id=uuid.uuid4(),
    )


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client(
    api: ModuleType, session: FakeSession, role: WorkspaceRole = WorkspaceRole.BUILDER
) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_member] = lambda: make_member(role)
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_listing_returns_every_session_in_the_workspace(api: ModuleType) -> None:
    async with client(api, FakeSession(rows=[make_row()])) as http:
        response = await http.get("/api/v1/architect/sessions")

    assert response.status_code == 200
    items = response.json()["items"]
    assert [item["title"] for item in items] == ["Support triage design"]
    # The list body carries no messages — only the detail route does.
    assert "messages" not in items[0]


async def test_creating_a_session_defaults_the_title(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/architect/sessions", json={})

    assert response.status_code == 201
    assert response.json()["title"] == "Untitled design"
    assert session.added[0].workspace_id == DEFAULT_WORKSPACE_ID
    assert session.added[0].user_id == USER_ID
    assert session.calls == ["flush", "commit"]


async def test_creating_a_session_honours_a_given_title(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/architect/sessions", json={"title": "Payments escalation flow"}
        )

    assert response.status_code == 201
    assert response.json()["title"] == "Payments escalation flow"


async def test_getting_a_session_returns_its_full_history(api: ModuleType) -> None:
    async with client(api, FakeSession(found=make_row())) as http:
        response = await http.get(f"/api/v1/architect/sessions/{SESSION_ID}")

    assert response.status_code == 200
    body = response.json()
    assert body["id"] == str(SESSION_ID)
    assert body["messages"] == [{"role": "user", "content": "I need a triage flow"}]


async def test_getting_an_unknown_session_is_a_404(api: ModuleType) -> None:
    async with client(api, FakeSession(found=None)) as http:
        response = await http.get(f"/api/v1/architect/sessions/{SESSION_ID}")

    assert response.status_code == 404
    assert response.json()["code"] == "architect_session_not_found"


async def test_a_session_from_another_workspace_is_not_found(api: ModuleType) -> None:
    """Workspace isolation: a session id is only readable through its own workspace.

    ``_require`` filters on ``workspace.id`` after the fetch, the same guard every other
    workspace-scoped route in this codebase applies — see ``knowledge.py._require``.
    """
    other_workspace_row = make_row(workspace_id=uuid.uuid4())

    async with client(api, FakeSession(found=other_workspace_row)) as http:
        response = await http.get(f"/api/v1/architect/sessions/{SESSION_ID}")

    assert response.status_code == 404
    assert response.json()["code"] == "architect_session_not_found"


async def test_patching_a_session_updates_the_title(api: ModuleType) -> None:
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/architect/sessions/{SESSION_ID}", json={"title": "Renamed design"}
        )

    assert response.status_code == 200
    assert response.json()["title"] == "Renamed design"
    assert row.title == "Renamed design"


async def test_patching_a_session_can_overwrite_the_draft_yaml(api: ModuleType) -> None:
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/architect/sessions/{SESSION_ID}",
            json={"draft_yaml": "agents: []"},
        )

    assert response.status_code == 200
    assert response.json()["draft_yaml"] == "agents: []"
    assert row.draft_yaml == "agents: []"


async def test_patching_a_session_refuses_to_touch_messages(api: ModuleType) -> None:
    """The turn history is the chat endpoint's alone to write — see the module docstring."""
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/architect/sessions/{SESSION_ID}",
            json={"messages": [{"role": "user", "content": "sneaky"}]},
        )

    assert response.status_code == 422


async def test_deleting_a_session_removes_it(api: ModuleType) -> None:
    row = make_row()
    session = FakeSession(found=row)

    async with client(api, session) as http:
        response = await http.delete(f"/api/v1/architect/sessions/{SESSION_ID}")

    assert response.status_code == 204
    assert session.deleted == [row]
    assert session.calls[-1] == "commit"


async def test_deleting_an_unknown_session_is_a_404(api: ModuleType) -> None:
    async with client(api, FakeSession(found=None)) as http:
        response = await http.delete(f"/api/v1/architect/sessions/{SESSION_ID}")

    assert response.status_code == 404


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 200),
        (WorkspaceRole.BUILDER, 200),
        (WorkspaceRole.OPERATOR, 403),
        (WorkspaceRole.VIEWER, 403),
    ],
)
async def test_listing_is_governed_by_the_builder_role(
    api: ModuleType, role: WorkspaceRole, expected_status: int
) -> None:
    async with client(api, FakeSession(rows=[make_row()]), role=role) as http:
        response = await http.get("/api/v1/architect/sessions")

    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["code"] == "insufficient_permissions"


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 201),
        (WorkspaceRole.BUILDER, 201),
        (WorkspaceRole.OPERATOR, 403),
        (WorkspaceRole.VIEWER, 403),
    ],
)
async def test_creating_is_governed_by_the_builder_role(
    api: ModuleType, role: WorkspaceRole, expected_status: int
) -> None:
    async with client(api, FakeSession(), role=role) as http:
        response = await http.post("/api/v1/architect/sessions", json={}, headers={})

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 204),
        (WorkspaceRole.BUILDER, 204),
        (WorkspaceRole.OPERATOR, 403),
        (WorkspaceRole.VIEWER, 403),
    ],
)
async def test_deleting_is_governed_by_the_builder_role(
    api: ModuleType, role: WorkspaceRole, expected_status: int
) -> None:
    async with client(api, FakeSession(found=make_row()), role=role) as http:
        response = await http.delete(f"/api/v1/architect/sessions/{SESSION_ID}")

    assert response.status_code == expected_status


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 200),
        (WorkspaceRole.BUILDER, 200),
        (WorkspaceRole.OPERATOR, 403),
        (WorkspaceRole.VIEWER, 403),
    ],
)
async def test_chat_is_governed_by_the_builder_role(
    api: ModuleType, role: WorkspaceRole, expected_status: int
) -> None:
    from unittest.mock import AsyncMock

    from enxame.api.routes.architect import get_architect_service
    from enxame.services.architect import ArchitectChatResult

    session = FakeSession(found=make_row())
    mock_service = AsyncMock()
    mock_service.chat.return_value = ArchitectChatResult(
        reply="Proposta criada.", draft_yaml=None, blueprint=None
    )

    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_member] = lambda: make_member(role)
    app.dependency_overrides[get_architect_service] = lambda: mock_service

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response = await http.post(
            f"/api/v1/architect/sessions/{SESSION_ID}/chat",
            json={"message": "Quero um agente de suporte"},
        )

    assert response.status_code == expected_status
    if expected_status == 403:
        assert response.json()["code"] == "insufficient_permissions"


async def test_chat_returns_reply_and_structured_blueprint(api: ModuleType) -> None:
    from unittest.mock import AsyncMock

    from enxame.api.routes.architect import get_architect_service
    from enxame.domain.blueprints import Blueprint, BlueprintMetadata
    from enxame.services.architect import ArchitectChatResult

    session = FakeSession(found=make_row())
    bp = Blueprint(
        metadata=BlueprintMetadata(name="Support Swarm", description="Customer support"),
        agents=[],
    )
    mock_service = AsyncMock()
    mock_service.chat.return_value = ArchitectChatResult(
        reply="Proposta de arquitetura:",
        draft_yaml="version: '3.0'\nmetadata:\n  name: Support Swarm\n  description: Customer support\n",
        blueprint=bp,
    )

    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    app.dependency_overrides[get_current_member] = lambda: make_member(WorkspaceRole.BUILDER)
    app.dependency_overrides[get_architect_service] = lambda: mock_service

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as http:
        response = await http.post(
            f"/api/v1/architect/sessions/{SESSION_ID}/chat",
            json={"message": "Preciso de um time de atendimento"},
        )

    assert response.status_code == 200
    data = response.json()
    assert data["reply"] == "Proposta de arquitetura:"
    assert "Support Swarm" in data["draft_yaml"]
    assert data["blueprint"]["metadata"]["name"] == "Support Swarm"


async def test_chat_missing_session_returns_404(api: ModuleType) -> None:
    session = FakeSession(found=None)

    async with client(api, session) as http:
        response = await http.post(
            f"/api/v1/architect/sessions/{SESSION_ID}/chat",
            json={"message": "Olá"},
        )

    assert response.status_code == 404
    assert response.json()["code"] == "architect_session_not_found"


async def test_chat_empty_message_returns_422(api: ModuleType) -> None:
    session = FakeSession(found=make_row())

    async with client(api, session) as http:
        response = await http.post(
            f"/api/v1/architect/sessions/{SESSION_ID}/chat",
            json={"message": ""},
        )

    assert response.status_code == 422

"""Unit tests for role-based access control (RBAC) and RequireRole dependencies."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Annotated

import pytest
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient

from enxame.api.deps import (
    CurrentMember,
    RequireAdminDep,
    RequireBuilderDep,
    RequireOperatorDep,
    RequireRole,
    RequireViewerDep,
    get_current_member,
)
from enxame.api.errors import ApiError, ErrorCode, handle_api_error
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    User,
    Workspace,
    WorkspaceRole,
    WorkspaceStatus,
)

NOW = datetime(2026, 9, 19, 12, 0, 0, tzinfo=UTC)
_CustomRoleDep = Annotated[
    CurrentMember,
    Depends(RequireRole(WorkspaceRole.ADMIN, WorkspaceRole.OPERATOR)),
]


def make_member(role: WorkspaceRole) -> CurrentMember:
    user = User(
        id=uuid.uuid4(),
        email=f"{role.value}@example.com",
        name=f"User {role.value}",
        created_at=NOW,
    )
    workspace = Workspace(
        id=DEFAULT_WORKSPACE_ID,
        slug=DEFAULT_WORKSPACE_SLUG,
        name="Default Workspace",
        status=WorkspaceStatus.ACTIVE,
        created_at=NOW,
        updated_at=NOW,
    )
    return CurrentMember(
        user=user,
        workspace=workspace,
        role=role,
        membership_id=uuid.uuid4(),
    )


def create_rbac_test_app() -> FastAPI:
    app = FastAPI()
    app.add_exception_handler(ApiError, handle_api_error)

    router = APIRouter()

    @router.get("/admin-only")
    async def admin_only(_: RequireAdminDep) -> dict[str, str]:
        return {"status": "ok", "access": "admin"}

    @router.get("/builder-level")
    async def builder_level(_: RequireBuilderDep) -> dict[str, str]:
        return {"status": "ok", "access": "builder"}

    @router.get("/operator-level")
    async def operator_level(_: RequireOperatorDep) -> dict[str, str]:
        return {"status": "ok", "access": "operator"}

    @router.get("/viewer-level")
    async def viewer_level(_: RequireViewerDep) -> dict[str, str]:
        return {"status": "ok", "access": "viewer"}

    @router.get("/custom-roles")
    async def custom_roles(_: _CustomRoleDep) -> dict[str, str]:
        return {"status": "ok", "access": "admin_or_operator"}

    app.include_router(router)
    return app


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 200),
        (WorkspaceRole.BUILDER, 403),
        (WorkspaceRole.OPERATOR, 403),
        (WorkspaceRole.VIEWER, 403),
    ],
)
@pytest.mark.asyncio
async def test_require_admin_endpoint(role: WorkspaceRole, expected_status: int) -> None:
    app = create_rbac_test_app()
    app.dependency_overrides[get_current_member] = lambda: make_member(role)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/admin-only")
        assert res.status_code == expected_status
        if expected_status == 403:
            body = res.json()
            assert body["code"] == ErrorCode.INSUFFICIENT_PERMISSIONS


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 200),
        (WorkspaceRole.BUILDER, 200),
        (WorkspaceRole.OPERATOR, 403),
        (WorkspaceRole.VIEWER, 403),
    ],
)
@pytest.mark.asyncio
async def test_require_builder_endpoint(role: WorkspaceRole, expected_status: int) -> None:
    app = create_rbac_test_app()
    app.dependency_overrides[get_current_member] = lambda: make_member(role)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/builder-level")
        assert res.status_code == expected_status
        if expected_status == 403:
            assert res.json()["code"] == ErrorCode.INSUFFICIENT_PERMISSIONS


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 200),
        (WorkspaceRole.BUILDER, 200),
        (WorkspaceRole.OPERATOR, 200),
        (WorkspaceRole.VIEWER, 403),
    ],
)
@pytest.mark.asyncio
async def test_require_operator_endpoint(role: WorkspaceRole, expected_status: int) -> None:
    app = create_rbac_test_app()
    app.dependency_overrides[get_current_member] = lambda: make_member(role)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/operator-level")
        assert res.status_code == expected_status
        if expected_status == 403:
            assert res.json()["code"] == ErrorCode.INSUFFICIENT_PERMISSIONS


@pytest.mark.parametrize(
    ("role", "expected_status"),
    [
        (WorkspaceRole.ADMIN, 200),
        (WorkspaceRole.BUILDER, 200),
        (WorkspaceRole.OPERATOR, 200),
        (WorkspaceRole.VIEWER, 200),
    ],
)
@pytest.mark.asyncio
async def test_require_viewer_endpoint(role: WorkspaceRole, expected_status: int) -> None:
    app = create_rbac_test_app()
    app.dependency_overrides[get_current_member] = lambda: make_member(role)

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/viewer-level")
        assert res.status_code == expected_status


@pytest.mark.asyncio
async def test_require_role_custom() -> None:
    app = create_rbac_test_app()

    # Operator is allowed
    app.dependency_overrides[get_current_member] = lambda: make_member(WorkspaceRole.OPERATOR)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/custom-roles")
        assert res.status_code == 200

    # Builder is forbidden on this custom endpoint
    app.dependency_overrides[get_current_member] = lambda: make_member(WorkspaceRole.BUILDER)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.get("/custom-roles")
        assert res.status_code == 403
        assert res.json()["code"] == ErrorCode.INSUFFICIENT_PERMISSIONS


@pytest.mark.asyncio
async def test_full_app_role_matrix_enforcement(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")
    monkeypatch.setenv("AUTH_DISABLED", "false")

    from enxame.api import main

    app = main.create_app()

    # Test viewer trying to create an agent -> 403
    app.dependency_overrides[get_current_member] = lambda: make_member(WorkspaceRole.VIEWER)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/api/v1/agents",
            json={"name": "test", "objective": "test"},
            headers={"Authorization": "Bearer dummy"},
        )
        assert res.status_code == 403
        assert res.json()["code"] == ErrorCode.INSUFFICIENT_PERMISSIONS

    # Test operator trying to create a tool -> 403
    app.dependency_overrides[get_current_member] = lambda: make_member(WorkspaceRole.OPERATOR)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/api/v1/tools",
            json={
                "kind": "transform",
                "name": "tool1",
                "description": "desc",
                "config": {"expression": "x"},
            },
            headers={"Authorization": "Bearer dummy"},
        )
        assert res.status_code == 403
        assert res.json()["code"] == ErrorCode.INSUFFICIENT_PERMISSIONS

    # Test builder trying to create a channel (admin only) -> 403
    app.dependency_overrides[get_current_member] = lambda: make_member(WorkspaceRole.BUILDER)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        res = await client.post(
            "/api/v1/channels",
            json={"name": "WA", "type": "whatsapp", "credentials": {}},
            headers={"Authorization": "Bearer dummy"},
        )
        assert res.status_code == 403
        assert res.json()["code"] == ErrorCode.INSUFFICIENT_PERMISSIONS

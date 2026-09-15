from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.domain.models import DEFAULT_WORKSPACE_ID
from enxame.services.blueprint_importer import (
    BlueprintImportResult,
    BlueprintValidationError,
)


class FakeSession:
    def __init__(self) -> None:
        pass

    async def get(self, *args, **kwargs):
        return None

    async def execute(self, *args, **kwargs):
        class _EmptyResult:
            def scalars(self):
                return self

            def first(self):
                return None

            def all(self):
                return []

            def __iter__(self):
                return iter([])

        return _EmptyResult()

    async def commit(self):
        pass

    async def rollback(self):
        pass


@pytest.mark.asyncio
async def test_import_blueprint_endpoint_success(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    fake_session = FakeSession()
    app.dependency_overrides[get_session] = lambda: fake_session

    fake_result = BlueprintImportResult(
        workspace_id=DEFAULT_WORKSPACE_ID,
        tools_created=2,
        knowledge_bases_created=1,
        agents_created=3,
        delegations_created=1,
        triggers_created=1,
        channels_created=0,
        agent_ids={"coordinator": uuid.uuid4()},
    )

    with patch(
        "enxame.api.routes.workspaces.import_blueprint",
        new=AsyncMock(return_value=fake_result),
    ) as mock_import:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/workspaces/import-blueprint",
                json={
                    "yaml": "version: '3.0'\nmetadata:\n  name: Test\n  description: Test\n",
                    "variable_values": {"API_KEY": "xyz"},
                },
            )

        assert response.status_code == 201
        data = response.json()
        assert data["tools_created"] == 2
        assert data["agents_created"] == 3
        assert data["workspace_id"] == str(DEFAULT_WORKSPACE_ID)
        mock_import.assert_called_once()


@pytest.mark.asyncio
async def test_import_blueprint_endpoint_validation_error(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    fake_session = FakeSession()
    app.dependency_overrides[get_session] = lambda: fake_session

    with patch(
        "enxame.api.routes.workspaces.import_blueprint",
        new=AsyncMock(
            side_effect=BlueprintValidationError(
                ["Required variable 'API_KEY' was not provided"]
            )
        ),
    ):
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.post(
                "/api/v1/workspaces/import-blueprint",
                json={"yaml": "version: '3.0'\n"},
            )

        assert response.status_code == 422
        data = response.json()
        assert data["code"] == "blueprint_validation_failed"
        assert "Required variable 'API_KEY'" in data["detail"]


@pytest.mark.asyncio
async def test_import_blueprint_endpoint_requires_yaml_or_template(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    fake_session = FakeSession()
    app.dependency_overrides[get_session] = lambda: fake_session

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://test"
    ) as client:
        response = await client.post(
            "/api/v1/workspaces/import-blueprint",
            json={"variable_values": {}},
        )

    assert response.status_code == 422

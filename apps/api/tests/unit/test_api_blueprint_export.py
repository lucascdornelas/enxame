from __future__ import annotations

from unittest.mock import AsyncMock, patch

import pytest
import yaml
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.domain.blueprints import Blueprint, BlueprintMetadata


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


@pytest.mark.asyncio
async def test_export_blueprint_endpoint_returns_yaml_attachment(
    monkeypatch: pytest.MonkeyPatch,
):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    fake_session = FakeSession()

    app.dependency_overrides[get_session] = lambda: fake_session

    fake_blueprint = Blueprint(
        version="3.0",
        metadata=BlueprintMetadata(
            name="Default Workspace",
            description="Exported topology for default workspace",
        ),
        variables=[],
        tools=[],
        knowledge_bases=[],
        agents=[],
        triggers=[],
        channels=[],
    )

    with patch(
        "enxame.api.routes.workspaces.export_workspace_to_blueprint",
        new=AsyncMock(return_value=fake_blueprint),
    ) as mock_export:
        async with AsyncClient(
            transport=ASGITransport(app=app), base_url="http://test"
        ) as client:
            response = await client.get("/api/v1/workspaces/export-blueprint")

        assert response.status_code == 200
        assert "application/x-yaml" in response.headers.get("content-type", "")
        content_disp = response.headers.get("content-disposition", "")
        assert "attachment" in content_disp
        assert "blueprint-default.yaml" in content_disp

        data = yaml.safe_load(response.text)
        assert data["version"] == "3.0"
        assert data["metadata"]["name"] == "Default Workspace"
        mock_export.assert_called_once()

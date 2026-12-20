from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, patch

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.domain.models import DEFAULT_WORKSPACE_ID
from enxame.services.blueprint_importer import BlueprintImportResult


class FakeSession:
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


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app_instance = main.create_app()
    fake_session = FakeSession()
    app_instance.dependency_overrides[get_session] = lambda: fake_session
    return app_instance


@pytest.mark.asyncio
async def test_list_templates_endpoint(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/blueprints/templates")
    assert response.status_code == 200
    data = response.json()
    assert "items" in data
    assert len(data["items"]) == 8


@pytest.mark.asyncio
async def test_list_templates_endpoint_filtering(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/blueprints/templates?category=Vendas")
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 2
    assert all(item["category"] == "Vendas" for item in data["items"])

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/blueprints/templates?search=conciliacao")
    assert response.status_code == 200
    data = response.json()
    assert len(data["items"]) == 1
    assert data["items"][0]["slug"] == "conciliacao-fiscal-bancaria"


@pytest.mark.asyncio
async def test_get_template_detail_endpoint_success(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/blueprints/templates/sdr-qualificacao-agendamento")
    assert response.status_code == 200
    data = response.json()
    assert data["slug"] == "sdr-qualificacao-agendamento"
    assert data["title"] == "SDR B2B Autônomo com Enriquecimento e Agendamento"
    assert data["category"] == "Vendas"
    assert "raw_yaml" in data
    assert "variables" in data
    assert "blueprint" in data


@pytest.mark.asyncio
async def test_get_template_detail_endpoint_not_found(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/api/v1/blueprints/templates/non-existent-slug")
    assert response.status_code == 404
    data = response.json()
    assert data["code"] == "template_not_found"


@pytest.mark.asyncio
async def test_import_blueprint_using_template_slug(app):
    fake_result = BlueprintImportResult(
        workspace_id=DEFAULT_WORKSPACE_ID,
        tools_created=3,
        knowledge_bases_created=1,
        agents_created=3,
        delegations_created=2,
        triggers_created=1,
        channels_created=0,
        agent_ids={"sdr_coordinator": uuid.uuid4()},
    )

    with patch(
        "enxame.api.routes.workspaces.import_blueprint",
        new=AsyncMock(return_value=fake_result),
    ) as mock_import:
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post(
                "/api/v1/workspaces/import-blueprint",
                json={
                    "template_slug": "sdr-qualificacao-agendamento",
                    "variable_values": {
                        "CRM_API_KEY": "test-key",
                        "CALENDAR_API_KEY": "test-cal",
                        "SLACK_WEBHOOK_URL": "https://hooks.slack.com/services/xxx",
                    },
                },
            )

        assert response.status_code == 201
        data = response.json()
        assert data["tools_created"] == 3
        assert data["agents_created"] == 3
        mock_import.assert_called_once()
        # Verify the YAML passed to import_blueprint was the official template YAML
        call_kwargs = mock_import.call_args.kwargs
        assert "SDR B2B Autônomo" in call_kwargs["blueprint_yaml"]


@pytest.mark.asyncio
async def test_import_blueprint_using_unknown_template_slug(app):
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post(
            "/api/v1/workspaces/import-blueprint",
            json={
                "template_slug": "unknown-slug-xyz",
            },
        )
    assert response.status_code == 404
    data = response.json()
    assert data["code"] == "template_not_found"

"""Unit tests for Channel model, repository, and routes."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import AgentRow, ChannelRow, WorkspaceRow
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
)

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)
WS_ALPHA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_BETA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")


class FakeChannelSession:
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
            WS_ALPHA_ID: WorkspaceRow(
                id=WS_ALPHA_ID,
                slug="alpha",
                name="Alpha",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_BETA_ID: WorkspaceRow(
                id=WS_BETA_ID,
                slug="beta",
                name="Beta",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
        }
        self.agents: dict[uuid.UUID, AgentRow] = {}
        self.channels: dict[uuid.UUID, ChannelRow] = {}

    async def execute(self, statement: Any, params: Any = None) -> Any:
        compiled = statement.compile()
        sql = str(compiled)
        params_dict = compiled.params

        target_ws: uuid.UUID | None = None
        for val in params_dict.values():
            if isinstance(val, uuid.UUID) and val in self.workspaces:
                target_ws = val
                break

        if "FROM workspaces" in sql:
            for val in params_dict.values():
                if isinstance(val, str):
                    for w in self.workspaces.values():
                        if w.slug == val:
                            return FakeResult([w])
            return FakeResult(list(self.workspaces.values()))

        if "FROM agents" in sql:
            rows = list(self.agents.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.agents:
                    rows = [self.agents[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            return FakeResult(rows)

        if "FROM channels" in sql:
            rows = list(self.channels.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.channels:
                    rows = [self.channels[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            return FakeResult(rows)

        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is AgentRow:
            return self.agents.get(ident)
        if entity is ChannelRow:
            return self.channels.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, ChannelRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            if instance.updated_at is None:
                instance.updated_at = NOW
            self.channels[instance.id] = instance
        elif isinstance(instance, AgentRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            self.agents[instance.id] = instance

    async def delete(self, instance: Any) -> None:
        if isinstance(instance, ChannelRow) and instance.id in self.channels:
            del self.channels[instance.id]

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def __iter__(self) -> Any:
        return iter(self._rows)


@pytest.fixture
def fake_session() -> FakeChannelSession:
    return FakeChannelSession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeChannelSession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_session
    return app


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_create_and_list_channels(
    http: AsyncClient, fake_session: FakeChannelSession
) -> None:
    # 1. Create WhatsApp channel in Alpha
    wa_payload = {
        "name": "Suporte WhatsApp",
        "type": "whatsapp",
        "mode": "autonomous",
        "credentials": {
            "phone_number_id": "1234567890",
            "access_token": "EAAXsampletoken",
            "verify_token": "secret-verify",
        },
    }
    res = await http.post("/api/v1/channels", json=wa_payload, headers={"X-Workspace-ID": "alpha"})
    assert res.status_code == 201
    created = res.json()
    assert created["name"] == "Suporte WhatsApp"
    assert created["type"] == "whatsapp"
    assert created["mode"] == "autonomous"
    assert created["status"] == "active"
    # Secrets must be masked in response
    assert created["credentials"]["access_token"] == "********"
    assert created["credentials"]["phone_number_id"] == "1234567890"

    channel_id = created["id"]

    # 2. List channels in Alpha -> sees channel
    list_res = await http.get("/api/v1/channels", headers={"X-Workspace-ID": "alpha"})
    assert list_res.status_code == 200
    ids = [c["id"] for c in list_res.json()["items"]]
    assert channel_id in ids

    # 3. List channels in Beta -> does NOT see Alpha's channel
    list_beta = await http.get("/api/v1/channels", headers={"X-Workspace-ID": "beta"})
    assert list_beta.status_code == 200
    assert channel_id not in [c["id"] for c in list_beta.json()["items"]]

    # 4. Fetch detail by ID from Beta -> 404
    detail_beta = await http.get(
        f"/api/v1/channels/{channel_id}", headers={"X-Workspace-ID": "beta"}
    )
    assert detail_beta.status_code == 404

    # 5. Delete channel
    del_res = await http.delete(
        f"/api/v1/channels/{channel_id}", headers={"X-Workspace-ID": "alpha"}
    )
    assert del_res.status_code == 204


@pytest.mark.asyncio
async def test_channel_creation_validates_credentials(http: AsyncClient) -> None:
    # Missing required field for telegram
    bad_telegram = {
        "name": "Bot",
        "type": "telegram",
        "credentials": {},
    }
    res = await http.post(
        "/api/v1/channels", json=bad_telegram, headers={"X-Workspace-ID": "alpha"}
    )
    assert res.status_code == 422


@pytest.mark.asyncio
async def test_channel_cannot_bind_agent_from_another_workspace(
    http: AsyncClient, fake_session: FakeChannelSession
) -> None:
    agent_beta = AgentRow(
        id=uuid.uuid4(),
        workspace_id=WS_BETA_ID,
        name="beta_agent",
        objective="Help",
        provider="google",
        model="gemini-3.5-flash",
    )
    fake_session.agents[agent_beta.id] = agent_beta

    payload = {
        "name": "WhatsApp Alpha",
        "type": "whatsapp",
        "agent_id": str(agent_beta.id),
        "credentials": {
            "phone_number_id": "123",
            "access_token": "xyz",
            "verify_token": "abc",
        },
    }
    res = await http.post("/api/v1/channels", json=payload, headers={"X-Workspace-ID": "alpha"})
    assert res.status_code == 422
    assert "agent not found" in res.json()["detail"].lower()


@pytest.mark.asyncio
async def test_channel_sandbox_mode(http: AsyncClient) -> None:
    # 1. Create channel with is_sandbox=True without external credentials
    sandbox_payload = {
        "name": "Sandbox WhatsApp",
        "type": "whatsapp",
        "is_sandbox": True,
        "credentials": {},
    }
    res = await http.post(
        "/api/v1/channels", json=sandbox_payload, headers={"X-Workspace-ID": "alpha"}
    )
    assert res.status_code == 201
    data = res.json()
    assert data["is_sandbox"] is True
    channel_id = data["id"]

    # 2. Get channel returns is_sandbox=True
    get_res = await http.get(f"/api/v1/channels/{channel_id}", headers={"X-Workspace-ID": "alpha"})
    assert get_res.status_code == 200
    assert get_res.json()["is_sandbox"] is True

    # 3. Patch channel toggles is_sandbox to False
    patch_res = await http.patch(
        f"/api/v1/channels/{channel_id}",
        json={"is_sandbox": False},
        headers={"X-Workspace-ID": "alpha"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["is_sandbox"] is False


@pytest.mark.asyncio
async def test_channel_credentials_encrypted_at_rest_and_masked_in_api(
    http: AsyncClient, fake_session: FakeChannelSession
) -> None:
    telegram_payload = {
        "name": "Bot Notificacoes",
        "type": "telegram",
        "credentials": {
            "bot_token": "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11",
            "secret_token": "my-secret-webhook-token",
        },
    }
    res = await http.post(
        "/api/v1/channels", json=telegram_payload, headers={"X-Workspace-ID": "alpha"}
    )
    assert res.status_code == 201
    created = res.json()
    channel_id = uuid.UUID(created["id"])

    # 1. Stored row in the database has encrypted credentials
    stored_row = fake_session.channels[channel_id]
    assert stored_row.credentials["bot_token"].startswith("enc:v1:")
    assert stored_row.credentials["secret_token"].startswith("enc:v1:")
    assert "ABC-DEF" not in stored_row.credentials["bot_token"]

    # 2. Response in API returns masked credentials
    assert created["credentials"]["bot_token"] == "********"
    assert created["credentials"]["secret_token"] == "********"

    # 3. Patch with masked token preserves the original secret in DB
    patch_res = await http.patch(
        f"/api/v1/channels/{channel_id}",
        json={"name": "Bot Renomeado", "credentials": {"bot_token": "********"}},
        headers={"X-Workspace-ID": "alpha"},
    )
    assert patch_res.status_code == 200
    assert patch_res.json()["name"] == "Bot Renomeado"

    # Verify underlying secret was preserved
    from enxame.db.repositories import to_channel

    channel_obj = to_channel(stored_row)
    assert channel_obj.credentials["bot_token"] == "123456:ABC-DEF1234ghIkl-zyx57W2v1u123ew11"
    assert channel_obj.credentials["secret_token"] == "my-secret-webhook-token"

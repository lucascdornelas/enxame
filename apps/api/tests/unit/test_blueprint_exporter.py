from __future__ import annotations

import uuid
from typing import Any
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from enxame.domain.blueprints import Blueprint
from enxame.domain.models import Workspace, WorkspaceStatus
from enxame.services.blueprint_exporter import (
    export_workspace_to_blueprint,
    sanitize_tool_config,
    sanitize_trigger,
    serialize_blueprint_to_yaml,
)


def test_sanitize_tool_config_masks_secrets_and_creates_variables():
    raw_config = {
        "method": "POST",
        "url_template": "https://api.example.com/v1/data",
        "headers": {
            "Authorization": "Bearer super-secret-token",
            "X-Api-Key": "my-api-key",
            "Content-Type": "application/json",
        },
        "auth": {
            "type": "bearer",
            "secret_env": "EXISTING_ENV_VAR",
        },
    }
    variables: dict[str, Any] = {}
    sanitized = sanitize_tool_config("fetch_data", raw_config, variables)

    # Secret header values must not appear in the sanitized config
    assert "super-secret-token" not in str(sanitized)
    assert "my-api-key" not in str(sanitized)

    # Placeholders must be present
    assert "${TOOL_FETCH_DATA_BEARER_TOKEN}" in sanitized["headers"]["Authorization"]
    assert "${TOOL_FETCH_DATA_X_API_KEY}" in sanitized["headers"]["X-Api-Key"]
    assert sanitized["headers"]["Content-Type"] == "application/json"

    # Variables must be recorded
    assert "TOOL_FETCH_DATA_BEARER_TOKEN" in variables
    assert variables["TOOL_FETCH_DATA_BEARER_TOKEN"].secret is True
    assert "TOOL_FETCH_DATA_X_API_KEY" in variables
    assert variables["TOOL_FETCH_DATA_X_API_KEY"].secret is True
    assert "EXISTING_ENV_VAR" in variables
    assert variables["EXISTING_ENV_VAR"].secret is True


def test_sanitize_trigger_masks_webhook_token():
    raw_trigger = {
        "name": "lead_inbound",
        "type": "webhook",
        "webhook_token": "live_webhook_secret_token_12345",
        "input_template": "Lead from ${SOURCE_SYSTEM}: {{ payload }}",
    }
    variables: dict[str, Any] = {}
    sanitized = sanitize_trigger(raw_trigger, variables)

    assert "live_webhook_secret_token_12345" not in str(sanitized)
    assert "${TRIGGER_LEAD_INBOUND_WEBHOOK_TOKEN}" in sanitized["webhook_token"]
    assert "TRIGGER_LEAD_INBOUND_WEBHOOK_TOKEN" in variables
    assert variables["TRIGGER_LEAD_INBOUND_WEBHOOK_TOKEN"].secret is True
    assert "SOURCE_SYSTEM" in variables
    assert variables["SOURCE_SYSTEM"].secret is False


@pytest.mark.asyncio
async def test_export_workspace_to_blueprint():
    ws_id = uuid.uuid4()
    workspace = Workspace(
        id=ws_id,
        slug="test-team",
        name="Test Team Workspace",
        status=WorkspaceStatus.ACTIVE,
        created_at=MagicMock(),
        updated_at=MagicMock(),
    )

    # Mock tool
    tool_id = uuid.uuid4()
    tool_mock = MagicMock()
    tool_mock.id = tool_id
    tool_mock.name = "crm_lookup"
    tool_mock.kind = "http"
    tool_mock.description = "Looks up customer in CRM"
    tool_mock.input_schema = {
        "type": "object",
        "properties": {"id": {"type": "string"}},
        "required": ["id"],
    }
    tool_mock.config = {
        "method": "GET",
        "url_template": "https://api.crm.com/users/{id}",
        "headers": {"Authorization": "Bearer live-secret-key"},
    }
    tool_mock.enabled = True

    # Mock knowledge base
    kb_id = uuid.uuid4()
    kb_mock = MagicMock()
    kb_mock.id = kb_id
    kb_mock.name = "docs"
    kb_mock.description = "Technical documentation"
    kb_mock.embedding_provider = "fastembed"
    kb_mock.embedding_model = "BAAI/bge-small-en-v1.5"
    kb_mock.embedding_dim = 384

    # Mock subagent
    subagent_id = uuid.uuid4()
    subagent_mock = MagicMock()
    subagent_mock.id = subagent_id
    subagent_mock.name = "specialist"
    subagent_mock.objective = "Solve specific issues"
    subagent_mock.guidance = None
    subagent_mock.provider = "google"
    subagent_mock.model = "gemini-3.5-flash"
    subagent_mock.provider_params = {}
    subagent_mock.max_iterations = 10
    subagent_mock.monthly_cap_cents = None
    subagent_mock.memory_enabled = True
    subagent_mock.tools = []
    subagent_mock.knowledge_bases = []
    subagent_mock.subagents = []

    # Mock coordinator agent
    agent_id = uuid.uuid4()
    agent_mock = MagicMock()
    agent_mock.id = agent_id
    agent_mock.name = "coordinator"
    agent_mock.objective = "Triage incoming requests"
    agent_mock.guidance = "Route quickly"
    agent_mock.provider = "google"
    agent_mock.model = "gemini-3.5-flash"
    agent_mock.provider_params = {}
    agent_mock.max_iterations = 15
    agent_mock.monthly_cap_cents = 5000
    agent_mock.memory_enabled = True
    agent_mock.tools = [tool_mock]
    agent_mock.knowledge_bases = [kb_mock]

    delegate_link = MagicMock()
    delegate_link.alias = "helper"
    delegate_link.task_hint = "Specialist assistance"
    delegate_link.subagent = subagent_mock
    agent_mock.subagents = [delegate_link]

    # Mock trigger
    trigger_mock = MagicMock()
    trigger_mock.id = uuid.uuid4()
    trigger_mock.name = "daily_trigger"
    trigger_mock.type = "cron"
    trigger_mock.agent_id = agent_id
    trigger_mock.cron_expression = "0 8 * * *"
    trigger_mock.timezone = "UTC"
    trigger_mock.webhook_token = None
    trigger_mock.source_agent_id = None
    trigger_mock.on_status = None
    trigger_mock.input_template = "Start daily audit"
    trigger_mock.enabled = True

    # Chaining trigger
    chain_trigger = MagicMock()
    chain_trigger.id = uuid.uuid4()
    chain_trigger.name = "after_coordinator"
    chain_trigger.type = "agent_completion"
    chain_trigger.agent_id = subagent_id
    chain_trigger.source_agent_id = agent_id
    chain_trigger.cron_expression = None
    chain_trigger.timezone = None
    chain_trigger.webhook_token = None
    chain_trigger.on_status = ["succeeded"]
    chain_trigger.input_template = "Follow up on: {{ previous_run.output }}"
    chain_trigger.enabled = True

    # Mock repositories
    session = AsyncMock()
    mock_agent_repo = MagicMock()
    mock_agent_repo.list = AsyncMock(return_value=[agent_mock, subagent_mock])

    mock_tool_repo = MagicMock()
    mock_tool_repo.list = AsyncMock(return_value=[tool_mock])

    mock_kb_repo = MagicMock()
    mock_kb_repo.list_with_counts = AsyncMock(return_value=[(kb_mock, 5)])

    mock_trigger_repo = MagicMock()
    mock_trigger_repo.list = AsyncMock(return_value=[trigger_mock, chain_trigger])

    # Mock channel
    channel_mock = MagicMock()
    channel_mock.id = uuid.uuid4()
    channel_mock.name = "support_whatsapp"
    channel_mock.type = "whatsapp"
    channel_mock.mode = "autonomous"
    channel_mock.agent_id = agent_id
    channel_mock.credentials = {
        "phone_number_id": "123456",
        "access_token": "live-whatsapp-token",
        "verify_token": "verify-me",
    }
    channel_mock.status = "active"

    mock_channel_repo = MagicMock()
    mock_channel_repo.list = AsyncMock(return_value=[channel_mock])

    blueprint = await export_workspace_to_blueprint(
        session=session,
        workspace=workspace,
        agent_repo=mock_agent_repo,
        tool_repo=mock_tool_repo,
        kb_repo=mock_kb_repo,
        trigger_repo=mock_trigger_repo,
        channel_repo=mock_channel_repo,
    )

    assert isinstance(blueprint, Blueprint)
    assert blueprint.version == "3.0"
    assert blueprint.metadata.name == "Test Team Workspace"
    assert len(blueprint.agents) == 2
    assert len(blueprint.tools) == 1
    assert len(blueprint.knowledge_bases) == 1
    assert len(blueprint.triggers) == 2

    # Verify coordinator has tools and knowledge bases by name
    coord = next(a for a in blueprint.agents if a.name == "coordinator")
    assert coord.tools == ["crm_lookup"]
    assert coord.knowledge_bases == ["docs"]
    assert len(coord.delegates) == 1
    assert coord.delegates[0].alias == "helper"
    assert coord.delegates[0].agent == "specialist"

    # Verify chaining trigger maps agent names instead of UUIDs
    chain = next(t for t in blueprint.triggers if t.type == "agent_completion")
    assert chain.agent == "specialist"
    assert chain.source_agent == "coordinator"

    # Verify YAML serialization roundtrip
    yaml_str = serialize_blueprint_to_yaml(blueprint)
    assert "live-secret-key" not in yaml_str
    assert "live-whatsapp-token" not in yaml_str
    parsed = yaml.safe_load(yaml_str)
    reloaded = Blueprint.model_validate(parsed)
    assert reloaded.version == "3.0"
    assert reloaded.metadata.name == "Test Team Workspace"
    assert len(reloaded.channels) == 1
    assert reloaded.channels[0].name == "support_whatsapp"
    assert (
        "${CHANNEL_SUPPORT_WHATSAPP_ACCESS_TOKEN}"
        in reloaded.channels[0].credentials["access_token"]
    )

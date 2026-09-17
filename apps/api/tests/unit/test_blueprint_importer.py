from __future__ import annotations

import uuid
from unittest.mock import AsyncMock, MagicMock

import pytest
import yaml

from enxame.domain.blueprints import (
    Blueprint,
    BlueprintAgent,
    BlueprintDelegate,
    BlueprintKnowledgeBase,
    BlueprintMetadata,
    BlueprintTool,
    BlueprintTrigger,
    BlueprintVariable,
)
from enxame.domain.models import Workspace, WorkspaceStatus
from enxame.services.blueprint_importer import (
    BlueprintImportResult,
    BlueprintValidationError,
    import_blueprint,
    resolve_blueprint_variables,
    validate_blueprint_integrity,
)


def sample_valid_blueprint() -> Blueprint:
    return Blueprint(
        version="3.0",
        metadata=BlueprintMetadata(
            name="Customer Support Flow",
            description="Triage and escalate support issues",
        ),
        variables=[
            BlueprintVariable(
                name="ZENDESK_URL",
                description="Zendesk endpoint URL",
                default="https://help.example.com",
                required=False,
            ),
            BlueprintVariable(
                name="ZENDESK_API_TOKEN",
                description="API token for Zendesk",
                required=True,
                secret=True,
            ),
        ],
        tools=[
            BlueprintTool(
                name="search_tickets",
                kind="http",
                description="Search existing customer tickets",
                input_schema={"type": "object", "properties": {"query": {"type": "string"}}},
                config={
                    "method": "GET",
                    "url_template": "${ZENDESK_URL}/api/v2/search.json?query={query}",
                    "headers": {"Authorization": "Bearer ${ZENDESK_API_TOKEN}"},
                },
            )
        ],
        knowledge_bases=[
            BlueprintKnowledgeBase(
                name="support_kb",
                description="Product guides and troubleshooting docs",
                embedding_provider="fastembed",
                embedding_model="BAAI/bge-small-en-v1.5",
                embedding_dim=384,
            )
        ],
        agents=[
            BlueprintAgent(
                name="triage_coordinator",
                objective="Triage incoming inquiries and delegate complex cases",
                tools=["search_tickets"],
                knowledge_bases=["support_kb"],
                delegates=[
                    BlueprintDelegate(
                        alias="tech_lead",
                        task_hint="Handle deep technical issues",
                        agent="technical_specialist",
                    )
                ],
            ),
            BlueprintAgent(
                name="technical_specialist",
                objective="Debug complex customer issues",
                tools=["search_tickets"],
            ),
        ],
        triggers=[
            BlueprintTrigger(
                name="inbound_ticket_trigger",
                type="webhook",
                agent="triage_coordinator",
                input_template="Ticket received: {{ payload.body }}",
            )
        ],
    )


def test_validate_blueprint_passes_valid_topology():
    blueprint = sample_valid_blueprint()
    variable_values = {"ZENDESK_API_TOKEN": "secret_token_123"}

    # Should not raise any error
    validate_blueprint_integrity(blueprint, variable_values)


def test_validate_blueprint_detects_undeclared_variables():
    blueprint = sample_valid_blueprint()
    # Add an undeclared ${MISSING_VAR} in tool config
    blueprint.tools[0].config["url_template"] = "${ZENDESK_URL}/api?key=${MISSING_VAR}"

    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, {"ZENDESK_API_TOKEN": "abc"})

    assert any("MISSING_VAR" in err for err in exc_info.value.errors)


def test_validate_blueprint_detects_missing_required_variables():
    blueprint = sample_valid_blueprint()
    # ZENDESK_API_TOKEN is required with no default, omitted from variable_values
    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, variable_values={})

    assert any("ZENDESK_API_TOKEN" in err for err in exc_info.value.errors)


def test_validate_blueprint_detects_missing_tool_reference():
    blueprint = sample_valid_blueprint()
    blueprint.agents[0].tools.append("unregistered_tool")

    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, {"ZENDESK_API_TOKEN": "abc"})

    assert any("unregistered_tool" in err for err in exc_info.value.errors)


def test_validate_blueprint_detects_missing_knowledge_base_reference():
    blueprint = sample_valid_blueprint()
    blueprint.agents[0].knowledge_bases.append("unregistered_kb")

    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, {"ZENDESK_API_TOKEN": "abc"})

    assert any("unregistered_kb" in err for err in exc_info.value.errors)


def test_validate_blueprint_detects_missing_delegate_reference():
    blueprint = sample_valid_blueprint()
    blueprint.agents[0].delegates.append(
        BlueprintDelegate(alias="ghost", task_hint="do it", agent="nonexistent_agent")
    )

    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, {"ZENDESK_API_TOKEN": "abc"})

    assert any("nonexistent_agent" in err for err in exc_info.value.errors)


def test_validate_blueprint_detects_self_delegation():
    blueprint = sample_valid_blueprint()
    blueprint.agents[0].delegates.append(
        BlueprintDelegate(alias="self_loop", task_hint="self", agent="triage_coordinator")
    )

    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, {"ZENDESK_API_TOKEN": "abc"})

    assert any("delegate to itself" in err for err in exc_info.value.errors)


def test_validate_blueprint_detects_delegation_depth_exceeded():
    blueprint = sample_valid_blueprint()
    # Subagent technical_specialist also has delegates -> depth > 1
    blueprint.agents[1].delegates.append(
        BlueprintDelegate(alias="sub_sub", task_hint="hint", agent="triage_coordinator")
    )

    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, {"ZENDESK_API_TOKEN": "abc"})

    assert any("depth" in err for err in exc_info.value.errors)


def test_validate_blueprint_detects_missing_trigger_agent():
    blueprint = sample_valid_blueprint()
    blueprint.triggers[0].agent = "phantom_agent"

    with pytest.raises(BlueprintValidationError) as exc_info:
        validate_blueprint_integrity(blueprint, {"ZENDESK_API_TOKEN": "abc"})

    assert any("phantom_agent" in err for err in exc_info.value.errors)


def test_resolve_blueprint_variables_replaces_placeholders():
    blueprint = sample_valid_blueprint()
    variable_values = {
        "ZENDESK_URL": "https://company.zendesk.com",
        "ZENDESK_API_TOKEN": "real-token-999",
    }

    resolved = resolve_blueprint_variables(blueprint, variable_values)

    # Placeholders must be replaced with real values
    assert (
        resolved.tools[0].config["url_template"]
        == "https://company.zendesk.com/api/v2/search.json?query={query}"
    )
    assert resolved.tools[0].config["headers"]["Authorization"] == "Bearer real-token-999"


@pytest.mark.asyncio
async def test_import_blueprint_creates_all_entities_atomically():
    ws_id = uuid.uuid4()
    workspace = Workspace(
        id=ws_id,
        slug="import-team",
        name="Import Team Workspace",
        status=WorkspaceStatus.ACTIVE,
        created_at=MagicMock(),
        updated_at=MagicMock(),
    )

    blueprint = sample_valid_blueprint()
    blueprint_yaml = yaml.dump(blueprint.model_dump(mode="json"))

    session = AsyncMock()

    class FakeNested:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return False

    session.begin_nested = MagicMock(return_value=FakeNested())
    mock_channel_repo = MagicMock()
    mock_channel_repo.list = AsyncMock(return_value=[])

    # Mock repos
    mock_agent_repo = MagicMock()
    mock_agent_repo.list = AsyncMock(return_value=[])

    agent_id_1 = uuid.uuid4()
    agent_id_2 = uuid.uuid4()
    mock_agent_row_1 = MagicMock(id=agent_id_1, name="triage_coordinator")
    mock_agent_row_2 = MagicMock(id=agent_id_2, name="technical_specialist")
    mock_agent_repo.create = AsyncMock(side_effect=[mock_agent_row_1, mock_agent_row_2])
    mock_agent_repo.replace_links = AsyncMock()

    mock_tool_repo = MagicMock()
    mock_tool_repo.list = AsyncMock(return_value=[])
    mock_tool_repo.get_by_name = AsyncMock(return_value=None)
    mock_tool_row = MagicMock(id=uuid.uuid4(), name="search_tickets")
    mock_tool_repo.create = AsyncMock(return_value=mock_tool_row)

    mock_kb_repo = MagicMock()
    mock_kb_repo.list_with_counts = AsyncMock(return_value=[])
    mock_kb_repo.get_by_name = AsyncMock(return_value=None)
    mock_kb_row = MagicMock(id=uuid.uuid4(), name="support_kb")
    mock_kb_repo.create = AsyncMock(return_value=mock_kb_row)

    mock_trigger_repo = MagicMock()
    mock_trigger_repo.create = AsyncMock()

    result = await import_blueprint(
        session=session,
        workspace=workspace,
        blueprint_yaml=blueprint_yaml,
        variable_values={"ZENDESK_API_TOKEN": "valid_token"},
        agent_repo=mock_agent_repo,
        tool_repo=mock_tool_repo,
        kb_repo=mock_kb_repo,
        trigger_repo=mock_trigger_repo,
    )

    assert isinstance(result, BlueprintImportResult)
    assert result.workspace_id == ws_id
    assert result.tools_created == 1
    assert result.knowledge_bases_created == 1
    assert result.agents_created == 2
    assert result.delegations_created == 1
    assert result.triggers_created == 1

    # Verify atomic transaction / nested begin was used
    session.begin_nested.assert_called()


@pytest.mark.asyncio
async def test_import_blueprint_rolls_back_on_error():
    ws_id = uuid.uuid4()
    workspace = Workspace(
        id=ws_id,
        slug="import-fail",
        name="Import Fail Workspace",
        status=WorkspaceStatus.ACTIVE,
        created_at=MagicMock(),
        updated_at=MagicMock(),
    )

    blueprint = sample_valid_blueprint()
    blueprint_yaml = yaml.dump(blueprint.model_dump(mode="json"))

    session = AsyncMock()

    class FakeNested:
        async def __aenter__(self):
            return self

        async def __aexit__(self, exc_type, exc_val, exc_tb):
            return False

    session.begin_nested = MagicMock(return_value=FakeNested())

    mock_kb_repo = MagicMock()
    mock_kb_repo.list_with_counts = AsyncMock(return_value=[])
    mock_kb_repo.get_by_name = AsyncMock(return_value=None)
    mock_kb_repo.create = AsyncMock(return_value=MagicMock(id=uuid.uuid4()))

    mock_tool_repo = MagicMock()
    mock_tool_repo.list = AsyncMock(return_value=[])
    mock_tool_repo.get_by_name = AsyncMock(return_value=None)
    mock_tool_repo.create = AsyncMock(side_effect=RuntimeError("Database connection lost"))
    mock_agent_repo = MagicMock()
    mock_agent_repo.list = AsyncMock(return_value=[])
    mock_trigger_repo = MagicMock()
    mock_channel_repo = MagicMock()
    mock_channel_repo.list = AsyncMock(return_value=[])

    with pytest.raises(RuntimeError, match="Database connection lost"):
        await import_blueprint(
            session=session,
            workspace=workspace,
            blueprint_yaml=blueprint_yaml,
            variable_values={"ZENDESK_API_TOKEN": "token"},
            agent_repo=mock_agent_repo,
            tool_repo=mock_tool_repo,
            kb_repo=mock_kb_repo,
            trigger_repo=mock_trigger_repo,
            channel_repo=mock_channel_repo,
        )

    # Rollback must have been triggered
    session.rollback.assert_called()

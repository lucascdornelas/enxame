"""Integration tests for blueprint import against a real database."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
import yaml
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, AgentSubagentRow, ToolRow, TriggerRow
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
    BlueprintValidationError,
    import_blueprint,
)

pytestmark = pytest.mark.integration


def unique(prefix: str) -> str:
    return f"{prefix}-{uuid.uuid4().hex[:10]}"


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


@pytest.mark.asyncio
async def test_import_blueprint_integration() -> None:
    async with await client() as http:
        ws_slug = unique("ws-import")
        ws_resp = await http.post(
            "/api/v1/workspaces",
            json={"slug": ws_slug, "name": f"Workspace {ws_slug}"},
        )
        assert ws_resp.status_code == 201
        ws_id = uuid.UUID(ws_resp.json()["id"])

        workspace = Workspace(
            id=ws_id,
            slug=ws_slug,
            name=f"Workspace {ws_slug}",
            status=WorkspaceStatus.ACTIVE,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        tool_name = unique("tool").replace("-", "_")
        kb_name = unique("kb").replace("-", "_")
        agent_coord_name = unique("coord").replace("-", "_")
        agent_sub_name = unique("sub").replace("-", "_")
        trigger_name = unique("trig").replace("-", "_")

        blueprint = Blueprint(
            version="3.0",
            metadata=BlueprintMetadata(name="Integration Blueprint", description="Test"),
            variables=[
                BlueprintVariable(name="API_ENDPOINT", required=True, secret=False),
            ],
            tools=[
                BlueprintTool(
                    name=tool_name,
                    kind="http",
                    description="Test Tool",
                    input_schema={"type": "object", "properties": {"q": {"type": "string"}}},
                    config={
                        "method": "GET",
                        "url_template": "${API_ENDPOINT}/search?q={q}",
                    },
                )
            ],
            knowledge_bases=[
                BlueprintKnowledgeBase(
                    name=kb_name,
                    description="Integration test knowledge base",
                    embedding_provider="fastembed",
                    embedding_model="BAAI/bge-small-en-v1.5",
                    embedding_dim=384,
                )
            ],
            agents=[
                BlueprintAgent(
                    name=agent_coord_name,
                    objective="Coordinate requests",
                    tools=[tool_name],
                    knowledge_bases=[kb_name],
                    delegates=[
                        BlueprintDelegate(
                            alias="sub_worker",
                            task_hint="Do sub work",
                            agent=agent_sub_name,
                        )
                    ],
                ),
                BlueprintAgent(
                    name=agent_sub_name,
                    objective="Perform sub tasks",
                ),
            ],
            triggers=[
                BlueprintTrigger(
                    name=trigger_name,
                    type="webhook",
                    agent=agent_coord_name,
                    input_template="Webhook payload: {{ payload }}",
                )
            ],
        )

        yaml_content = yaml.dump(blueprint.model_dump(mode="json"))

        async with get_session_factory()() as session:
            result = await import_blueprint(
                session=session,
                workspace=workspace,
                blueprint_yaml=yaml_content,
                variable_values={"API_ENDPOINT": "https://api.mycorp.internal"},
            )
            await session.commit()

            assert result.workspace_id == ws_id
            assert result.tools_created == 1
            assert result.knowledge_bases_created == 1
            assert result.agents_created == 2
            assert result.delegations_created == 1
            assert result.triggers_created == 1

            # Verify rows exist in database
            tool_row = await session.get(ToolRow, result.agent_ids.get(tool_name) or uuid.uuid4())
            # Check tool by querying name
            from sqlalchemy import select

            tool_res = await session.execute(
                select(ToolRow).where(ToolRow.workspace_id == ws_id, ToolRow.name == tool_name)
            )
            tool_row = tool_res.scalars().first()
            assert tool_row is not None
            assert tool_row.config["url_template"] == "https://api.mycorp.internal/search?q={q}"

            coord_res = await session.execute(
                select(AgentRow).where(
                    AgentRow.workspace_id == ws_id, AgentRow.name == agent_coord_name
                )
            )
            coord_row = coord_res.scalars().first()
            assert coord_row is not None

            sub_res = await session.execute(
                select(AgentRow).where(
                    AgentRow.workspace_id == ws_id, AgentRow.name == agent_sub_name
                )
            )
            sub_row = sub_res.scalars().first()
            assert sub_row is not None

            # Verify delegation link
            delegation_res = await session.execute(
                select(AgentSubagentRow).where(
                    AgentSubagentRow.coordinator_id == coord_row.id,
                    AgentSubagentRow.subagent_id == sub_row.id,
                )
            )
            link_row = delegation_res.scalars().first()
            assert link_row is not None
            assert link_row.alias == "sub_worker"

            # Verify trigger
            trig_res = await session.execute(
                select(TriggerRow).where(
                    TriggerRow.workspace_id == ws_id, TriggerRow.name == trigger_name
                )
            )
            trig_row = trig_res.scalars().first()
            assert trig_row is not None
            assert trig_row.agent_id == coord_row.id


@pytest.mark.asyncio
async def test_import_blueprint_integration_rollback_on_invalid_blueprint() -> None:
    async with await client() as http:
        ws_slug = unique("ws-rollback")
        ws_resp = await http.post(
            "/api/v1/workspaces",
            json={"slug": ws_slug, "name": f"Workspace {ws_slug}"},
        )
        assert ws_resp.status_code == 201
        ws_id = uuid.UUID(ws_resp.json()["id"])

        workspace = Workspace(
            id=ws_id,
            slug=ws_slug,
            name=f"Workspace {ws_slug}",
            status=WorkspaceStatus.ACTIVE,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )

        tool_name = unique("tool").replace("-", "_")

        # Invalid blueprint: references unknown tool and missing required variable
        bad_blueprint_yaml = f"""
version: "3.0"
metadata:
  name: "Bad Blueprint"
  description: "Will fail"
variables:
  - name: "MANDATORY_SECRET"
    required: true
tools:
  - name: "{tool_name}"
    kind: "http"
    description: "Tool"
    input_schema:
      type: "object"
      properties:
        q:
          type: "string"
    config:
      method: "GET"
      url_template: "https://example.com/search"
agents:
  - name: "broken_agent"
    objective: "Broken"
    tools:
      - "nonexistent_tool_xyz"
"""

        async with get_session_factory()() as session:
            with pytest.raises(BlueprintValidationError):
                await import_blueprint(
                    session=session,
                    workspace=workspace,
                    blueprint_yaml=bad_blueprint_yaml,
                    variable_values={},
                )

            # Check that atomic rollback happened: no tools or agents were created
            from sqlalchemy import select

            tool_res = await session.execute(select(ToolRow).where(ToolRow.workspace_id == ws_id))
            assert len(list(tool_res.scalars())) == 0

            agent_res = await session.execute(
                select(AgentRow).where(AgentRow.workspace_id == ws_id)
            )
            assert len(list(agent_res.scalars())) == 0

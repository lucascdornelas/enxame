from __future__ import annotations

import pytest
from pydantic import ValidationError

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


def test_valid_blueprint_instantiation():
    blueprint = Blueprint(
        version="3.0",
        metadata=BlueprintMetadata(
            name="SDR Inbound Pipeline",
            description="Qualifies inbound leads and schedules demos",
            author="Enxame Team",
            tags=["sales", "sdr", "lead-qualification"],
            category="Sales & Marketing",
            difficulty="intermediate",
            estimated_setup_time="5 min",
            required_integrations=["HubSpot CRM"],
            roi_highlight="Increases inbound lead qualification by 3x",
        ),
        variables=[
            BlueprintVariable(
                name="CRM_API_KEY",
                description="API key for CRM",
                required=True,
                secret=True,
            ),
            BlueprintVariable(
                name="CRM_BASE_URL",
                description="Base URL of CRM",
                default="https://api.crm.example.com",
                required=False,
                secret=False,
            ),
        ],
        tools=[
            BlueprintTool(
                name="check_crm_lead",
                kind="http",
                description="Check if lead exists in CRM",
                input_schema={
                    "type": "object",
                    "properties": {"email": {"type": "string"}},
                    "required": ["email"],
                },
                config={
                    "method": "GET",
                    "url_template": "${CRM_BASE_URL}/leads?email={email}",
                    "headers": {"Authorization": "Bearer ${CRM_API_KEY}"},
                },
            )
        ],
        knowledge_bases=[
            BlueprintKnowledgeBase(
                name="product_faq",
                description="Frequently asked product questions",
                embedding_provider="fastembed",
                embedding_model="BAAI/bge-small-en-v1.5",
                embedding_dim=384,
            )
        ],
        agents=[
            BlueprintAgent(
                name="sdr_coordinator",
                objective="Coordinate lead qualification",
                guidance="Be polite and direct",
                provider="google",
                model="gemini-3.5-flash",
                tools=["check_crm_lead"],
                knowledge_bases=["product_faq"],
                delegates=[
                    BlueprintDelegate(
                        alias="booker",
                        task_hint="Delegate to booker when lead is ready to schedule",
                        agent="calendar_booker",
                    )
                ],
            ),
            BlueprintAgent(
                name="calendar_booker",
                objective="Book a demo slot in the calendar",
                provider="google",
                model="gemini-3.5-flash",
            ),
        ],
        triggers=[
            BlueprintTrigger(
                name="inbound_lead_webhook",
                type="webhook",
                agent="sdr_coordinator",
                input_template="New lead: {{ payload.email }}",
            ),
            BlueprintTrigger(
                name="cron_daily_sweep",
                type="cron",
                agent="sdr_coordinator",
                input_template="Run daily check",
                cron_expression="0 9 * * 1-5",
                timezone="America/Sao_Paulo",
            ),
        ],
    )

    assert blueprint.version == "3.0"
    assert blueprint.metadata.name == "SDR Inbound Pipeline"
    assert blueprint.metadata.category == "Sales & Marketing"
    assert blueprint.metadata.difficulty == "intermediate"
    assert blueprint.metadata.estimated_setup_time == "5 min"
    assert blueprint.metadata.required_integrations == ["HubSpot CRM"]
    assert blueprint.metadata.roi_highlight == "Increases inbound lead qualification by 3x"
    assert len(blueprint.variables) == 2
    assert len(blueprint.tools) == 1
    assert len(blueprint.knowledge_bases) == 1
    assert len(blueprint.agents) == 2
    assert len(blueprint.triggers) == 2
    assert blueprint.agents[0].delegates[0].alias == "booker"


def test_blueprint_requires_version_3_0():
    with pytest.raises(ValidationError):
        Blueprint(
            version="2.0",  # type: ignore[arg-type]
            metadata=BlueprintMetadata(name="test", description="test"),
        )


def test_blueprint_metadata_requires_name_and_description():
    with pytest.raises(ValidationError):
        BlueprintMetadata(name="")  # type: ignore[call-arg]


def test_blueprint_tool_validates_name_format():
    with pytest.raises(ValidationError):
        BlueprintTool(
            name="invalid-tool-name!",
            kind="http",
            description="desc",
            input_schema={"type": "object", "properties": {}},
            config={},
        )

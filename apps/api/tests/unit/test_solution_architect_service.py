"""Tests for SolutionArchitectService: introspection, reasoning, YAML synthesis, and validation."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any
from unittest.mock import AsyncMock

import pytest
from langchain_core.messages import AIMessage

from enxame.config import Settings
from enxame.db.models import ArchitectSessionRow, ChannelRow, ToolRow
from enxame.domain.blueprints import Blueprint
from enxame.domain.models import ChannelType
from enxame.services.architect import (
    ArchitectChatResult,
    SolutionArchitectService,
    extract_blueprint_yaml,
    strip_blueprint_yaml,
    validate_blueprint_draft,
)
from enxame.services.blueprint_importer import BlueprintValidationError


class FakeDbResult:
    def __init__(self, items: list[Any]) -> None:
        self._items = items

    def scalars(self):
        return self._items

    def __iter__(self):
        return iter(self._items)


class FakeDbSession:
    def __init__(self, entities: list[Any] | None = None) -> None:
        self.entities = list(entities or [])
        self.committed = False
        self.flushed = False

    def add(self, entity: Any) -> None:
        self.entities.append(entity)

    async def execute(self, statement: Any) -> FakeDbResult:
        # Match entities by type if possible
        stmt_str = str(statement).lower()
        if "from tools" in stmt_str:
            matched = [e for e in self.entities if isinstance(e, ToolRow)]
            return FakeDbResult(matched)
        if "from channels" in stmt_str:
            matched = [e for e in self.entities if isinstance(e, ChannelRow)]
            return FakeDbResult(matched)
        if "from knowledge_bases" in stmt_str:
            # list_with_counts returns tuple (KnowledgeBaseRow, count)
            return FakeDbResult([])
        return FakeDbResult(self.entities)

    async def flush(self) -> None:
        self.flushed = True

    async def commit(self) -> None:
        self.committed = True


VALID_BLUEPRINT_YAML = """
version: "3.0"
metadata:
  name: "Customer Support Swarm"
  description: "Automated customer support with triage and billing specialist"
agents:
  - name: "triage-agent"
    objective: "Classify user issues and delegate billing questions to billing-agent"
    system_prompt: "You are the frontline triage agent. Be polite and helpful."
    provider: "google"
    model: "gemini-3.5-flash"
    delegates:
      - alias: "billing"
        task_hint: "Handles invoice and payment inquiries"
        agent: "billing-agent"
  - name: "billing-agent"
    objective: "Resolve customer billing and refund queries"
    system_prompt: "You are the billing specialist agent."
    provider: "google"
    model: "gemini-3.5-flash"
triggers:
  - name: "whatsapp-inbound"
    type: "webhook"
    agent: "triage-agent"
    input_template: "{{ payload.message }}"
"""


def _make_session_row(
    workspace_id: uuid.UUID,
    session_id: uuid.UUID | None = None,
    draft_yaml: str | None = None,
    messages: list[dict] | None = None,
) -> ArchitectSessionRow:
    now = datetime.now(UTC)
    return ArchitectSessionRow(
        id=session_id or uuid.uuid4(),
        workspace_id=workspace_id,
        user_id=uuid.uuid4(),
        title="Test Design",
        draft_yaml=draft_yaml,
        messages=messages or [],
        created_at=now,
        updated_at=now,
    )


def test_extract_blueprint_yaml_clean():
    text = f"Here is the topology proposed:\n```yaml\n{VALID_BLUEPRINT_YAML.strip()}\n```\nLet me know what you think!"
    extracted = extract_blueprint_yaml(text)
    assert extracted is not None
    assert 'name: "Customer Support Swarm"' in extracted


def test_extract_blueprint_yaml_without_lang_tag():
    text = f"```\n{VALID_BLUEPRINT_YAML.strip()}\n```"
    extracted = extract_blueprint_yaml(text)
    assert extracted is not None
    assert 'version: "3.0"' in extracted


def test_extract_blueprint_yaml_none_when_no_yaml():
    text = "Could you tell me more about your business domain and expected message volume?"
    assert extract_blueprint_yaml(text) is None


def test_extract_and_strip_blueprint_yaml_with_multiple_code_blocks():
    text = f"""I evaluated your request. First, here is an example JSON config:
```json
{{"enabled": true}}
```
And here is the complete multi-agent blueprint topology:
```yaml
{VALID_BLUEPRINT_YAML.strip()}
```
Feel free to ask for revisions."""

    extracted = extract_blueprint_yaml(text)
    assert extracted is not None
    assert 'name: "Customer Support Swarm"' in extracted

    stripped = strip_blueprint_yaml(text)
    assert '{"enabled": true}' in stripped
    assert "Customer Support Swarm" not in stripped
    assert "Feel free to ask for revisions." in stripped


def test_validate_blueprint_draft_valid():
    bp = validate_blueprint_draft(VALID_BLUEPRINT_YAML)
    assert isinstance(bp, Blueprint)
    assert bp.metadata.name == "Customer Support Swarm"
    assert len(bp.agents) == 2


def test_validate_blueprint_draft_cycle_in_delegation_depth():
    invalid_yaml = """
version: "3.0"
metadata:
  name: "Deep Delegation"
  description: "Delegation exceeds depth 1"
agents:
  - name: "coordinator"
    objective: "Delegates to mid"
    delegates:
      - alias: "mid"
        task_hint: "Mid level"
        agent: "mid-agent"
  - name: "mid-agent"
    objective: "Delegates to leaf"
    delegates:
      - alias: "leaf"
        task_hint: "Leaf level"
        agent: "leaf-agent"
  - name: "leaf-agent"
    objective: "Does work"
"""
    with pytest.raises(BlueprintValidationError, match="delegation depth cannot exceed 1"):
        validate_blueprint_draft(invalid_yaml)


def test_validate_blueprint_draft_self_delegation():
    invalid_yaml = """
version: "3.0"
metadata:
  name: "Self Delegation"
  description: "Agent delegates to itself"
agents:
  - name: "solo-agent"
    objective: "Delegates to itself"
    delegates:
      - alias: "myself"
        task_hint: "Loop"
        agent: "solo-agent"
"""
    with pytest.raises(BlueprintValidationError, match="cannot delegate to itself"):
        validate_blueprint_draft(invalid_yaml)


def test_validate_blueprint_draft_chaining_cycle():
    invalid_yaml = """
version: "3.0"
metadata:
  name: "Chaining Cycle"
  description: "Agents trigger each other in a loop"
agents:
  - name: "agent-a"
    objective: "A"
  - name: "agent-b"
    objective: "B"
triggers:
  - name: "a-to-b"
    type: "agent_completion"
    source_agent: "agent-a"
    agent: "agent-b"
    input_template: "next"
  - name: "b-to-a"
    type: "agent_completion"
    source_agent: "agent-b"
    agent: "agent-a"
    input_template: "loop"
"""
    with pytest.raises(BlueprintValidationError, match="cycle"):
        validate_blueprint_draft(invalid_yaml)


@pytest.mark.asyncio
async def test_build_system_prompt_includes_workspace_introspection():
    session = FakeDbSession()
    workspace_id = uuid.uuid4()

    # Seed an existing tool in the workspace
    now = datetime.now(UTC)
    tool_row = ToolRow(
        id=uuid.uuid4(),
        workspace_id=workspace_id,
        name="crm_search_client",
        kind="http",
        description="Search customer in internal CRM",
        input_schema={"type": "object"},
        config={},
        enabled=True,
        created_at=now,
        updated_at=now,
    )
    session.add(tool_row)

    # Seed an existing channel
    chan_row = ChannelRow(
        id=uuid.uuid4(),
        workspace_id=workspace_id,
        name="WhatsApp Support",
        type=ChannelType.WHATSAPP.value,
        mode="autonomous",
        status="active",
        created_at=now,
        updated_at=now,
    )
    session.add(chan_row)

    service = SolutionArchitectService(session=session)
    prompt = await service.build_system_prompt(workspace_id=workspace_id, current_draft_yaml=None)

    assert "crm_search_client" in prompt
    assert "Search customer in internal CRM" in prompt
    assert "whatsapp" in prompt.lower()
    assert (
        "templates" in prompt.lower() or "catálogo" in prompt.lower() or "catalog" in prompt.lower()
    )


@pytest.mark.asyncio
async def test_chat_turn_generates_blueprint_and_updates_session():
    db_session = FakeDbSession()
    workspace_id = uuid.uuid4()
    session_row = _make_session_row(workspace_id)
    db_session.add(session_row)

    mock_model = AsyncMock()
    mock_model.ainvoke.return_value = AIMessage(
        content=f"Tenho uma proposta de arquitetura pronta:\n```yaml\n{VALID_BLUEPRINT_YAML.strip()}\n```\nO que achou?"
    )

    service = SolutionArchitectService(session=db_session, chat_model=mock_model)
    result = await service.chat(
        session_row=session_row,
        workspace_id=workspace_id,
        user_message="Preciso de um time de atendimento ao cliente com triagem e cobrança.",
    )

    assert isinstance(result, ArchitectChatResult)
    assert "Customer Support Swarm" in result.draft_yaml
    assert result.blueprint is not None
    assert result.blueprint.metadata.name == "Customer Support Swarm"
    assert "Tenho uma proposta" in result.reply
    assert "```yaml" not in result.reply  # Clean conversational reply

    # Verify session row was updated
    assert session_row.draft_yaml is not None
    assert len(session_row.messages) == 2
    assert session_row.messages[0]["role"] == "user"
    assert (
        session_row.messages[0]["content"]
        == "Preciso de um time de atendimento ao cliente com triagem e cobrança."
    )
    assert session_row.messages[1]["role"] == "assistant"
    assert "Tenho uma proposta" in session_row.messages[1]["content"]


@pytest.mark.asyncio
async def test_chat_turn_conversational_without_yaml_preserves_draft():
    db_session = FakeDbSession()
    workspace_id = uuid.uuid4()
    session_row = _make_session_row(workspace_id, draft_yaml=VALID_BLUEPRINT_YAML)
    db_session.add(session_row)

    mock_model = AsyncMock()
    mock_model.ainvoke.return_value = AIMessage(
        content="Qual é o canal de entrada principal que você pretende utilizar?"
    )

    service = SolutionArchitectService(session=db_session, chat_model=mock_model)
    result = await service.chat(
        session_row=session_row,
        workspace_id=workspace_id,
        user_message="Gostaria de tirar uma dúvida sobre a estrutura.",
    )

    assert result.reply == "Qual é o canal de entrada principal que você pretende utilizar?"
    assert result.draft_yaml == VALID_BLUEPRINT_YAML
    assert result.blueprint is not None
    assert result.blueprint.metadata.name == "Customer Support Swarm"
    assert len(session_row.messages) == 2


@pytest.mark.asyncio
async def test_chat_incremental_refinement_updates_existing_draft():
    db_session = FakeDbSession()
    workspace_id = uuid.uuid4()
    session_row = _make_session_row(
        workspace_id,
        draft_yaml=VALID_BLUEPRINT_YAML,
        messages=[
            {"role": "user", "content": "Crie o suporte básico"},
            {"role": "assistant", "content": "Aqui está."},
        ],
    )
    db_session.add(session_row)

    updated_blueprint_yaml = """
version: "3.0"
metadata:
  name: "Customer Support Swarm v2"
  description: "Refined support swarm"
agents:
  - name: "triage-agent"
    objective: "Triage"
triggers: []
"""
    mock_model = AsyncMock()
    mock_model.ainvoke.return_value = AIMessage(
        content=f"Atualizei o blueprint conforme solicitado:\n```yaml\n{updated_blueprint_yaml.strip()}\n```"
    )

    service = SolutionArchitectService(session=db_session, chat_model=mock_model)
    result = await service.chat(
        session_row=session_row,
        workspace_id=workspace_id,
        user_message="Remova o agente de billing e mantenha apenas triage.",
    )

    assert result.blueprint is not None
    assert result.blueprint.metadata.name == "Customer Support Swarm v2"
    assert len(result.blueprint.agents) == 1
    assert "Customer Support Swarm v2" in session_row.draft_yaml
    assert len(session_row.messages) == 4


@pytest.mark.asyncio
async def test_chat_model_returns_invalid_blueprint_preserves_previous():
    db_session = FakeDbSession()
    workspace_id = uuid.uuid4()
    session_row = _make_session_row(workspace_id, draft_yaml=VALID_BLUEPRINT_YAML)
    db_session.add(session_row)

    mock_model = AsyncMock()
    mock_model.ainvoke.return_value = AIMessage(
        content="Aqui está uma alteração: ```yaml\nversion: '3.0'\nmetadata:\n  name: ''\nagents: []\n```"
    )

    service = SolutionArchitectService(session=db_session, chat_model=mock_model)
    result = await service.chat(
        session_row=session_row,
        workspace_id=workspace_id,
        user_message="Mude o nome para vazio.",
    )

    # Previous valid draft is preserved
    assert session_row.draft_yaml == VALID_BLUEPRINT_YAML
    assert result.blueprint is not None
    assert result.blueprint.metadata.name == "Customer Support Swarm"
    assert len(session_row.messages) == 2


def test_resolve_chat_model_uses_architect_settings(monkeypatch):
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-ant-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@db/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://redis:6379/0")
    monkeypatch.setenv("ARCHITECT_PROVIDER", "anthropic")
    monkeypatch.setenv("ARCHITECT_MODEL", "claude-haiku-4-5")

    settings = Settings(_env_file=None)
    service = SolutionArchitectService(session=FakeDbSession(), settings=settings)

    model = service._resolve_chat_model()
    assert model.model == "claude-haiku-4-5"


@pytest.mark.asyncio
async def test_chat_handles_gemini_list_of_blocks_content():
    """Verify that when Google GenAI returns content as a list of dict blocks, it extracts cleanly."""
    db_session = FakeDbSession()
    workspace_id = uuid.uuid4()
    session_row = _make_session_row(workspace_id)
    db_session.add(session_row)

    mock_model = AsyncMock()
    mock_model.ainvoke.return_value = AIMessage(
        content=[
            {
                "type": "text",
                "text": f"Aqui esta o plano proposto:\n\n```yaml\n{VALID_BLUEPRINT_YAML.strip()}\n```\n\nPronto para prosseguir.",
                "extras": {"signature": "abc123xyz"},
            }
        ]
    )

    service = SolutionArchitectService(session=db_session, chat_model=mock_model)
    result = await service.chat(
        session_row=session_row,
        workspace_id=workspace_id,
        user_message="Crie um time de atendimento",
    )

    assert result.blueprint is not None
    assert result.blueprint.metadata.name == "Customer Support Swarm"
    assert "Aqui esta o plano proposto" in result.reply
    assert "Pronto para prosseguir" in result.reply
    assert "```yaml" not in result.reply
    assert not result.reply.startswith("[{")

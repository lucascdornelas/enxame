"""Solution Architect reasoning engine, workspace introspection, and blueprint synthesis.

The Solution Architect is the conversational design partner of Enxame (§ADR-0002).
It introspects the active workspace (existing tools, channels, official template catalog)
and interacts with developers to conceive, model, validate, and iteratively refine
declarative multi-agent Blueprints (v3.0).
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass
from typing import Any

import structlog
import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.chat_models import build_direct_chat_model
from enxame.blueprints.catalog import list_official_templates
from enxame.config import Settings, get_settings
from enxame.db.models import ArchitectSessionRow
from enxame.db.repositories import (
    ArchitectSessionRepository,
    ChannelRepository,
    ToolRepository,
)
from enxame.domain.blueprints import Blueprint
from enxame.domain.models import ChannelType
from enxame.services.blueprint_importer import (
    BlueprintValidationError,
    validate_blueprint_integrity,
)

logger = structlog.get_logger(__name__)

CODE_BLOCK_PATTERN = re.compile(r"```[^\n]*\n(.*?)```", re.DOTALL)


def extract_message_text(content: Any) -> str:
    """Extract clean string text from LangChain message content.

    Handles providers that return content as a string or as a list of content blocks
    (such as Google Generative AI returning [{'type': 'text', 'text': '...'}]), or
    stringified representations thereof.
    """
    if isinstance(content, list):
        parts: list[str] = []
        for block in content:
            if isinstance(block, str):
                parts.append(block)
            elif isinstance(block, dict):
                if "text" in block and isinstance(block["text"], str):
                    parts.append(block["text"])
                elif "content" in block and isinstance(block["content"], str):
                    parts.append(block["content"])
            elif hasattr(block, "text") and isinstance(block.text, str):
                parts.append(block.text)
        return "\n".join(parts)

    if isinstance(content, str):
        stripped = content.strip()
        if stripped.startswith(("[{'type':", '[{"type":')) and stripped.endswith("]"):
            import ast

            try:
                parsed = ast.literal_eval(stripped)
                if isinstance(parsed, list):
                    return extract_message_text(parsed)
            except (ValueError, SyntaxError, TypeError):
                pass
        return content

    return str(content)


def _find_blueprint_block_match(text: str) -> re.Match[str] | None:
    """Finds the regex match of the first code block representing a version 3.0 blueprint."""
    for match in CODE_BLOCK_PATTERN.finditer(text):
        content = match.group(1).strip()
        if "version:" in content and ("metadata:" in content or "agents:" in content):
            return match
    return None


def extract_blueprint_yaml(text: str) -> str | None:
    """Extracts a Blueprint YAML string from markdown code blocks in text.

    Scans for explicitly tagged or untagged code blocks that declare version 3.0
    and basic blueprint structure (metadata or agents).
    """
    match = _find_blueprint_block_match(text)
    if match:
        return match.group(1).strip()
    return None


def strip_blueprint_yaml(text: str) -> str:
    """Removes the Blueprint YAML code fence from the text for a clean conversational reply.

    Replaces the code block with an informative notice guiding the user to the side panel.
    """
    match = _find_blueprint_block_match(text)
    if not match:
        return text.strip()

    before = text[: match.start()]
    after = text[match.end() :]

    # Clean up orphan headers like "### Blueprint YAML (v3.0)" right before the block
    before_cleaned = re.sub(
        r"(?:#{1,6}\s*(?:Blueprint|Especificação).*?|(?:\*\*|\b)(?:Blueprint|Especificação).*?(?:\*\*|\b)):?\s*$",
        "",
        before.rstrip(),
        flags=re.IGNORECASE,
    ).rstrip()

    notice = "> 📋 *O Blueprint foi sintetizado e está disponível no painel à direita para visualização e edição.*"

    parts = [p for p in [before_cleaned, notice, after.strip()] if p]
    return "\n\n".join(parts)


def validate_blueprint_draft(
    yaml_str: str,
    existing_tools: set[str] | None = None,
    existing_kbs: set[str] | None = None,
) -> Blueprint:
    """Parses and validates a Blueprint draft against Enxame schema and graph constraints.

    Leverages the authoritative `validate_blueprint_integrity` check, skipping runtime
    variable value requirements since this is a design-time draft.
    """
    try:
        data = yaml.safe_load(yaml_str)
        if not isinstance(data, dict):
            raise BlueprintValidationError(["Invalid YAML: root must be a mapping"])
        blueprint = Blueprint.model_validate(data)
    except (yaml.YAMLError, ValueError, TypeError) as exc:
        if isinstance(exc, BlueprintValidationError):
            raise
        raise BlueprintValidationError([f"Failed to parse blueprint YAML: {exc}"]) from exc

    validate_blueprint_integrity(
        blueprint,
        existing_tools=existing_tools,
        existing_kbs=existing_kbs,
        check_variable_values=False,
    )
    return blueprint


@dataclass(frozen=True)
class ArchitectChatResult:
    reply: str
    draft_yaml: str | None
    blueprint: Blueprint | None


class SolutionArchitectService:
    """Coordinates workspace introspection, system prompt generation, LLM reasoning,

    and incremental Blueprint synthesis for design sessions.
    """

    def __init__(
        self,
        session: AsyncSession,
        settings: Settings | None = None,
        chat_model: Any | None = None,
    ) -> None:
        self.session = session
        self.settings = settings
        self.chat_model = chat_model

    def _get_settings(self) -> Settings:
        return self.settings or get_settings()

    async def build_system_prompt(
        self, workspace_id: uuid.UUID, current_draft_yaml: str | None = None
    ) -> str:
        """Assembles a specialized prompt with rich workspace introspection and guidelines."""
        tool_repo = ToolRepository(self.session)
        tools = await tool_repo.list(workspace_id=workspace_id)
        tools_desc = (
            "\n".join(f"- `{t.name}` ({t.kind}): {t.description}" for t in tools)
            or "(no tools registered yet)"
        )

        channel_repo = ChannelRepository(self.session)
        channels = await channel_repo.list(workspace_id=workspace_id)
        channels_desc = (
            "\n".join(f"- `{c.name}` ({c.type}, mode: {c.mode})" for c in channels)
            or "(no channels configured yet)"
        )
        supported_channel_types = ", ".join(t.value for t in ChannelType)

        templates = list_official_templates()
        templates_desc = (
            "\n".join(
                f"- `{tmpl.slug}`: {tmpl.title} ({tmpl.category}) — {tmpl.summary}"
                for tmpl in templates
            )
            or "(no templates available)"
        )

        draft_section = ""
        if current_draft_yaml:
            draft_section = (
                "\n### Current Blueprint Draft (in editing):\n"
                "```yaml\n"
                f"{current_draft_yaml.strip()}\n"
                "```\n"
                "When the user requests modifications or additions, iteratively refine this draft "
                "preserving previously established nodes unless explicitly instructed otherwise.\n"
            )

        return f"""You are the **Solution Architect** of Enxame, an expert AI Systems Architect specializing in multi-agent operational topologies and automated workflows.
Your mission is to guide developers through discovering, conceiving, structuring, and iteratively refining complete agentic solutions represented as declarative Blueprint YAML specifications (v3.0).

Always communicate in the user's preferred language (e.g. reply in Portuguese if the user addresses you in Portuguese, or in English if in English).

### Design Guidelines:
1. **Topology & Specialization**: Propose agents with clearly delimited roles (e.g. frontline triage, specialized domain handlers, validation/backoffice).
2. **Deep Prompts**: Generate comprehensive system prompts for each agent, specifying operational tone, tool calling guidelines, and delegation boundaries.
3. **Structural Constraints (Enxame v3.0)**:
   - Maximum delegation depth is 1: subagents cannot delegate further (`delegation depth cannot exceed 1`).
   - No circular delegation loops or chaining cycles (`agent_completion`).
   - Tools referenced by an agent must be declared in the Blueprint's `tools` list or already exist in the Workspace.
   - Always declare `version: "3.0"`.
4. **Blueprint Schema Reference**:
   When declaring tools, use `kind: http`, `transform`, or `mcp`. Define `config` and `input_schema`.
   When declaring subagents on an agent, use `delegates: [{{ alias: "string", task_hint: "string", agent: "agent_name" }}]`.
   When selecting models for agents, prefer `provider: google` and `model: gemini-3.6-flash`.
   Always enclose the complete Blueprint YAML strictly within a ```yaml ... ``` code fence.
5. **Output Format**:
   - Accompany the YAML with a clear, concise conversational explanation of the proposed architecture and next steps.
   - Ask clarifying questions only if critical domain context is missing.

### Workspace Context Introspection:
- **Existing Registered Tools in Workspace**:
{tools_desc}

- **Configured Channels in Workspace**:
{channels_desc}
(Supported channel kinds on Enxame: {supported_channel_types})

- **Official Catalog Templates**:
{templates_desc}
{draft_section}
"""

    def _resolve_chat_model(self) -> Any:
        if self.chat_model is not None:
            return self.chat_model

        settings = self._get_settings()
        return build_direct_chat_model(
            provider=settings.resolved_architect_provider,
            model=settings.resolved_architect_model,
            settings=settings,
        )

    async def chat(
        self,
        session_row: ArchitectSessionRow,
        workspace_id: uuid.UUID,
        user_message: str,
    ) -> ArchitectChatResult:
        """Executes one conversation turn with the Solution Architect.

        Builds the introspected context, invokes the LLM, extracts and validates
        any Blueprint YAML generated, persists the turns in the session, and returns
        the result.
        """
        from langchain_core.messages import AIMessage, HumanMessage, SystemMessage

        system_prompt = await self.build_system_prompt(
            workspace_id=workspace_id, current_draft_yaml=session_row.draft_yaml
        )

        messages = [SystemMessage(content=system_prompt)]
        for turn in session_row.messages or []:
            role = turn.get("role")
            content = turn.get("content", "")
            if role == "user":
                messages.append(HumanMessage(content=content))
            elif role == "assistant":
                messages.append(AIMessage(content=content))

        messages.append(HumanMessage(content=user_message))

        model = self._resolve_chat_model()
        response = await model.ainvoke(messages)
        raw_reply = extract_message_text(response.content)

        extracted_yaml = extract_blueprint_yaml(raw_reply)
        new_draft_yaml = session_row.draft_yaml
        blueprint: Blueprint | None = None

        if extracted_yaml:
            try:
                blueprint = validate_blueprint_draft(extracted_yaml)
                new_draft_yaml = extracted_yaml
            except (BlueprintValidationError, ValueError, yaml.YAMLError, TypeError) as exc:
                logger.warning(
                    "architect.draft_validation_failed",
                    session_id=str(session_row.id),
                    error=str(exc),
                )
                if not session_row.draft_yaml:
                    # Provide extracted YAML so developer can inspect in UI even if minor schema issues
                    new_draft_yaml = extracted_yaml
                else:
                    try:
                        blueprint = validate_blueprint_draft(session_row.draft_yaml)
                    except (BlueprintValidationError, ValueError, yaml.YAMLError, TypeError):
                        blueprint = None
            reply = strip_blueprint_yaml(raw_reply)
        else:
            reply = strip_blueprint_yaml(raw_reply)
            if session_row.draft_yaml:
                try:
                    blueprint = validate_blueprint_draft(session_row.draft_yaml)
                except (BlueprintValidationError, ValueError, yaml.YAMLError, TypeError):
                    blueprint = None

        updated_messages = list(session_row.messages or [])
        updated_messages.append({"role": "user", "content": user_message})
        updated_messages.append({"role": "assistant", "content": reply})

        repo = ArchitectSessionRepository(self.session)
        await repo.update(
            session_row,
            draft_yaml=new_draft_yaml,
            messages=updated_messages,
        )
        await self.session.commit()

        return ArchitectChatResult(
            reply=reply,
            draft_yaml=new_draft_yaml,
            blueprint=blueprint,
        )

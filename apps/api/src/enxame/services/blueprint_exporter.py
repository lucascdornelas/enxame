"""Blueprint export service: topology serialization and secret sanitization."""

from __future__ import annotations

import copy
import re
import uuid
from typing import Any

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.repositories import (
    AgentRepository,
    ChannelRepository,
    KnowledgeBaseRepository,
    ToolRepository,
    TriggerRepository,
)
from enxame.domain.blueprints import (
    Blueprint,
    BlueprintAgent,
    BlueprintChannel,
    BlueprintDelegate,
    BlueprintKnowledgeBase,
    BlueprintMetadata,
    BlueprintTool,
    BlueprintTrigger,
    BlueprintVariable,
)
from enxame.domain.models import Workspace

ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)\}")

SECRET_HEADER_NAMES = frozenset(
    {
        "authorization",
        "x-api-key",
        "api-key",
        "token",
        "x-token",
        "x-access-token",
        "access-token",
        "proxy-authorization",
    }
)
SECRET_CONFIG_KEYS = frozenset(
    {
        "api_key",
        "secret",
        "token",
        "password",
        "client_secret",
        "app_secret",
        "auth_token",
        "bot_token",
        "access_token",
        "verify_token",
        "webhook_signing_secret",
    }
)


def _extract_env_vars(
    text: str | None,
    variables: dict[str, BlueprintVariable],
    *,
    is_secret: bool = False,
    description: str | None = None,
) -> None:
    if not text:
        return
    for match in ENV_VAR_PATTERN.finditer(text):
        var_name = match.group(1)
        if var_name not in variables:
            variables[var_name] = BlueprintVariable(
                name=var_name,
                description=description,
                required=True,
                secret=is_secret,
            )
        elif is_secret:
            variables[var_name].secret = True


def _sanitize_dict_recursively(
    data: dict[str, Any],
    prefix: str,
    variables: dict[str, BlueprintVariable],
) -> dict[str, Any]:
    """Recursively mask secrets and extract environment variables."""
    for config_key, config_val in list(data.items()):
        key_lower = config_key.lower()
        is_secret_key = (
            key_lower in SECRET_CONFIG_KEYS
            or key_lower in SECRET_HEADER_NAMES
            or any(s in key_lower for s in ("token", "secret", "auth", "api_key", "apikey", "password"))
        )
        if isinstance(config_val, str):
            _extract_env_vars(config_val, variables, is_secret=is_secret_key)
            if is_secret_key and "${" not in config_val:
                clean_key = re.sub(r"[^A-Za-z0-9_]", "_", config_key).upper()
                if config_val.startswith("Bearer "):
                    var_name = f"{prefix}_{clean_key}_BEARER_TOKEN"
                    data[config_key] = f"Bearer ${{{var_name}}}"
                else:
                    var_name = f"{prefix}_{clean_key}"
                    data[config_key] = f"${{{var_name}}}"
                variables[var_name] = BlueprintVariable(
                    name=var_name,
                    description=f"Secret {config_key} for {prefix}",
                    required=True,
                    secret=True,
                )
        elif isinstance(config_val, dict):
            _sanitize_dict_recursively(
                config_val, f"{prefix}_{config_key.upper()}", variables
            )
        elif isinstance(config_val, list):
            for idx, item in enumerate(config_val):
                if isinstance(item, dict):
                    _sanitize_dict_recursively(
                        item, f"{prefix}_{config_key.upper()}_{idx}", variables
                    )
                elif isinstance(item, str):
                    _extract_env_vars(item, variables, is_secret=is_secret_key)
    return data


def sanitize_tool_config(
    tool_name: str,
    raw_config: dict[str, Any],
    variables: dict[str, BlueprintVariable],
) -> dict[str, Any]:
    """Replace sensitive credentials with ${VAR} placeholders and record them in variables."""
    config = copy.deepcopy(raw_config)
    clean_tool_name = re.sub(r"[^A-Za-z0-9_]", "_", tool_name).upper()

    # 1. Auth configuration (HttpToolConfig)
    auth = config.get("auth")
    if isinstance(auth, dict) and auth.get("secret_env"):
        secret_var = auth["secret_env"]
        variables[secret_var] = BlueprintVariable(
            name=secret_var,
            description=f"Secret env for tool '{tool_name}' auth",
            required=True,
            secret=True,
        )

    # 2. HTTP headers
    headers = config.get("headers")
    if isinstance(headers, dict):
        for header_key, header_val in list(headers.items()):
            if not isinstance(header_val, str):
                continue
            k_lower = header_key.lower()
            is_secret_header = (
                k_lower in SECRET_HEADER_NAMES
                or any(s in k_lower for s in ("token", "secret", "auth", "key", "password"))
            )

            _extract_env_vars(header_val, variables, is_secret=is_secret_header)

            if is_secret_header and "${" not in header_val:
                clean_header_key = re.sub(r"[^A-Za-z0-9_]", "_", header_key).upper()
                if header_val.startswith("Bearer "):
                    var_name = f"TOOL_{clean_tool_name}_BEARER_TOKEN"
                    headers[header_key] = f"Bearer ${{{var_name}}}"
                else:
                    var_name = f"TOOL_{clean_tool_name}_{clean_header_key}"
                    headers[header_key] = f"${{{var_name}}}"
                variables[var_name] = BlueprintVariable(
                    name=var_name,
                    description=f"Secret header {header_key} for tool '{tool_name}'",
                    required=True,
                    secret=True,
                )

    # 3. MCP auth header
    if "auth_header" in config and isinstance(config["auth_header"], str):
        val = config["auth_header"]
        _extract_env_vars(val, variables, is_secret=True)
        if "${" not in val:
            if val.startswith("Bearer "):
                var_name = f"TOOL_{clean_tool_name}_MCP_BEARER_TOKEN"
                config["auth_header"] = f"Bearer ${{{var_name}}}"
            else:
                var_name = f"TOOL_{clean_tool_name}_MCP_AUTH"
                config["auth_header"] = f"${{{var_name}}}"
            variables[var_name] = BlueprintVariable(
                name=var_name,
                description=f"Auth header for tool '{tool_name}'",
                required=True,
                secret=True,
            )

    # 4. Recursively sanitize rest of config
    _sanitize_dict_recursively(config, f"TOOL_{clean_tool_name}", variables)
    return config


def sanitize_trigger(
    trigger_data: dict[str, Any],
    variables: dict[str, BlueprintVariable],
) -> dict[str, Any]:
    """Sanitize trigger webhook token and extract template variables."""
    data = copy.deepcopy(trigger_data)
    trigger_name = data.get("name", "trigger")
    webhook_token = data.get("webhook_token")

    if webhook_token and isinstance(webhook_token, str):
        _extract_env_vars(webhook_token, variables, is_secret=True)
        if "${" not in webhook_token:
            clean_name = re.sub(r"[^A-Za-z0-9_]", "_", trigger_name).upper()
            var_name = f"TRIGGER_{clean_name}_WEBHOOK_TOKEN"
            data["webhook_token"] = f"${{{var_name}}}"
            variables[var_name] = BlueprintVariable(
                name=var_name,
                description=f"Webhook token for trigger '{trigger_name}'",
                required=True,
                secret=True,
            )

    input_template = data.get("input_template")
    if isinstance(input_template, str):
        _extract_env_vars(input_template, variables)

    return data


def sanitize_channel_credentials(
    channel_name: str,
    raw_credentials: dict[str, Any],
    variables: dict[str, BlueprintVariable],
) -> dict[str, Any]:
    """Sanitize channel tokens and secrets and record them in variables."""
    credentials = copy.deepcopy(raw_credentials)
    clean_channel_name = re.sub(r"[^A-Za-z0-9_]", "_", channel_name).upper()
    return _sanitize_dict_recursively(credentials, f"CHANNEL_{clean_channel_name}", variables)


async def export_workspace_to_blueprint(
    session: AsyncSession,
    workspace: Workspace,
    agent_repo: AgentRepository | None = None,
    tool_repo: ToolRepository | None = None,
    kb_repo: KnowledgeBaseRepository | None = None,
    trigger_repo: TriggerRepository | None = None,
    channel_repo: ChannelRepository | None = None,
) -> Blueprint:
    """Read full workspace topology and build a sanitized, declarative Blueprint."""
    agent_repo = agent_repo or AgentRepository(session)
    tool_repo = tool_repo or ToolRepository(session)
    kb_repo = kb_repo or KnowledgeBaseRepository(session)
    trigger_repo = trigger_repo or TriggerRepository(session)
    channel_repo = channel_repo or ChannelRepository(session)

    agents = await agent_repo.list(workspace_id=workspace.id, include_archived=False)
    tools = await tool_repo.list(workspace_id=workspace.id)
    kb_with_counts = await kb_repo.list_with_counts(workspace_id=workspace.id)
    triggers = await trigger_repo.list(workspace_id=workspace.id)
    channels = await channel_repo.list(workspace_id=workspace.id)

    variables: dict[str, BlueprintVariable] = {}
    agent_name_by_id: dict[uuid.UUID, str] = {
        agent.id: agent.name for agent in agents
    }

    # 1. Tools
    blueprint_tools: list[BlueprintTool] = []
    for tool in tools:
        sanitized_config = sanitize_tool_config(tool.name, tool.config, variables)
        blueprint_tools.append(
            BlueprintTool(
                name=tool.name,
                kind=tool.kind,
                description=tool.description,
                input_schema=tool.input_schema,
                config=sanitized_config,
                enabled=tool.enabled,
            )
        )

    # 2. Knowledge bases
    blueprint_kbs: list[BlueprintKnowledgeBase] = []
    for kb_row, _ in kb_with_counts:
        _extract_env_vars(kb_row.description, variables)
        blueprint_kbs.append(
            BlueprintKnowledgeBase(
                name=kb_row.name,
                description=kb_row.description,
                embedding_provider=kb_row.embedding_provider,
                embedding_model=kb_row.embedding_model,
                embedding_dim=kb_row.embedding_dim,
            )
        )

    # 3. Agents
    blueprint_agents: list[BlueprintAgent] = []
    for agent in agents:
        _extract_env_vars(agent.objective, variables)
        _extract_env_vars(agent.guidance, variables)

        delegates: list[BlueprintDelegate] = []
        for link in getattr(agent, "subagents", []):
            subagent_name = (
                getattr(link.subagent, "name", None)
                or agent_name_by_id.get(link.subagent_id, str(link.subagent_id))
            )
            delegates.append(
                BlueprintDelegate(
                    alias=link.alias,
                    task_hint=link.task_hint,
                    agent=subagent_name,
                )
            )

        agent_tool_names = [t.name for t in getattr(agent, "tools", [])]
        agent_kb_names = [k.name for k in getattr(agent, "knowledge_bases", [])]

        system_prompt = agent.objective
        if agent.guidance:
            system_prompt = f"{agent.objective}\n\n{agent.guidance}"

        blueprint_agents.append(
            BlueprintAgent(
                name=agent.name,
                objective=agent.objective,
                guidance=agent.guidance,
                system_prompt=system_prompt,
                provider=agent.provider,
                model=agent.model,
                provider_params=agent.provider_params or {},
                max_iterations=agent.max_iterations,
                monthly_cap_cents=agent.monthly_cap_cents,
                memory_enabled=agent.memory_enabled,
                tools=agent_tool_names,
                knowledge_bases=agent_kb_names,
                delegates=delegates,
            )
        )

    # 4. Triggers
    blueprint_triggers: list[BlueprintTrigger] = []
    for trigger in triggers:
        trigger_dict = {
            "name": trigger.name,
            "type": trigger.type,
            "agent_id": trigger.agent_id,
            "cron_expression": trigger.cron_expression,
            "timezone": trigger.timezone,
            "webhook_token": trigger.webhook_token,
            "source_agent_id": trigger.source_agent_id,
            "on_status": trigger.on_status,
            "input_template": trigger.input_template,
            "enabled": trigger.enabled,
        }
        sanitized_trigger = sanitize_trigger(trigger_dict, variables)

        target_agent_name = agent_name_by_id.get(
            sanitized_trigger["agent_id"], str(sanitized_trigger["agent_id"])
        )
        source_agent_name = None
        if sanitized_trigger.get("source_agent_id"):
            source_agent_name = agent_name_by_id.get(
                sanitized_trigger["source_agent_id"],
                str(sanitized_trigger["source_agent_id"]),
            )

        blueprint_triggers.append(
            BlueprintTrigger(
                name=sanitized_trigger["name"],
                type=sanitized_trigger["type"],
                agent=target_agent_name,
                input_template=sanitized_trigger["input_template"],
                enabled=sanitized_trigger["enabled"],
                cron_expression=sanitized_trigger.get("cron_expression"),
                timezone=sanitized_trigger.get("timezone"),
                webhook_token=sanitized_trigger.get("webhook_token"),
                source_agent=source_agent_name,
                on_status=sanitized_trigger.get("on_status") or ["succeeded"],
            )
        )

    # 5. Channels
    blueprint_channels: list[BlueprintChannel] = []
    for channel in channels:
        sanitized_creds = sanitize_channel_credentials(
            channel.name, channel.credentials, variables
        )
        target_agent_name = None
        if channel.agent_id:
            target_agent_name = agent_name_by_id.get(
                channel.agent_id, str(channel.agent_id)
            )
        blueprint_channels.append(
            BlueprintChannel(
                name=channel.name,
                type=channel.type,
                mode=getattr(channel, "mode", "autonomous"),
                agent=target_agent_name,
                credentials=sanitized_creds,
                status=getattr(channel, "status", "active"),
            )
        )

    # 6. Metadata
    metadata = BlueprintMetadata(
        name=workspace.name,
        description=f"Exported topology for workspace {workspace.slug}",
        author=None,
        tags=[],
    )

    return Blueprint(
        version="3.0",
        metadata=metadata,
        variables=list(variables.values()),
        tools=blueprint_tools,
        knowledge_bases=blueprint_kbs,
        agents=blueprint_agents,
        triggers=blueprint_triggers,
        channels=blueprint_channels,
    )


def serialize_blueprint_to_yaml(blueprint: Blueprint) -> str:
    """Serialize Blueprint instance to clean, human-readable YAML string."""
    data = blueprint.model_dump(mode="json", exclude_none=True)
    return yaml.dump(
        data,
        sort_keys=False,
        allow_unicode=True,
        default_flow_style=False,
    )

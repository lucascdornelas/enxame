"""Blueprint import and validation service.

Strict referential integrity checking, variable substitution, and atomic
database provisioning for workspaces.
"""

from __future__ import annotations

import re
import uuid
from dataclasses import dataclass, field
from typing import Any

import yaml
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.repositories import (
    AgentRepository,
    ChannelRepository,
    KnowledgeBaseRepository,
    SubagentLink,
    ToolRepository,
    TriggerRepository,
)
from enxame.domain.blueprints import Blueprint
from enxame.domain.models import Workspace, new_webhook_token

ENV_VAR_PATTERN = re.compile(r"\$\{([A-Za-z0-9_]+)\}")


class BlueprintValidationError(ValueError):
    """Raised when a blueprint violates referential integrity or variable constraints."""

    def __init__(self, errors: list[str]) -> None:
        super().__init__("; ".join(errors))
        self.errors = errors


def _find_all_env_vars(data: Any) -> set[str]:
    """Recursively discover all ${VAR} references in nested structures."""
    found: set[str] = set()
    if isinstance(data, str):
        for match in ENV_VAR_PATTERN.finditer(data):
            found.add(match.group(1))
    elif isinstance(data, dict):
        for key, val in data.items():
            found.update(_find_all_env_vars(key))
            found.update(_find_all_env_vars(val))
    elif isinstance(data, (list, tuple, set)):
        for item in data:
            found.update(_find_all_env_vars(item))
    return found


def _replace_env_vars(data: Any, mapping: dict[str, str]) -> Any:
    """Recursively replace all ${VAR} occurrences using the given mapping."""
    if isinstance(data, str):

        def replacer(match: re.Match[str]) -> str:
            var_name = match.group(1)
            return mapping.get(var_name, match.group(0))

        return ENV_VAR_PATTERN.sub(replacer, data)
    elif isinstance(data, dict):
        return {
            _replace_env_vars(k, mapping): _replace_env_vars(v, mapping) for k, v in data.items()
        }
    elif isinstance(data, list):
        return [_replace_env_vars(item, mapping) for item in data]
    return data


def validate_blueprint_integrity(
    blueprint: Blueprint,
    variable_values: dict[str, str] | None = None,
    existing_tools: set[str] | None = None,
    existing_kbs: set[str] | None = None,
    existing_agents: set[str] | None = None,
    check_variable_values: bool = True,
) -> None:
    """Validate referential integrity and completeness of required variables."""
    errors: list[str] = []
    variable_values = variable_values or {}
    declared_vars = {v.name: v for v in blueprint.variables}

    # 1. Variable declaration checks
    referenced_vars: set[str] = set()
    for tool in blueprint.tools:
        referenced_vars.update(_find_all_env_vars(tool.config))
    for kb in blueprint.knowledge_bases:
        referenced_vars.update(_find_all_env_vars(kb.description))
    for agent in blueprint.agents:
        referenced_vars.update(_find_all_env_vars(agent.objective))
        referenced_vars.update(_find_all_env_vars(agent.guidance))
        referenced_vars.update(_find_all_env_vars(agent.system_prompt))
    for trigger in blueprint.triggers:
        referenced_vars.update(_find_all_env_vars(trigger.input_template))
        referenced_vars.update(_find_all_env_vars(trigger.webhook_token))
    for channel in blueprint.channels:
        referenced_vars.update(_find_all_env_vars(channel.credentials))

    for ref_var in sorted(referenced_vars):
        if ref_var not in declared_vars:
            errors.append(
                f"Variable '{ref_var}' is referenced in topology but not declared in blueprint variables"
            )

    # 2. Required variable values checks
    if check_variable_values:
        for var in blueprint.variables:
            if var.required and var.default is None:
                val = variable_values.get(var.name)
                if val is None or val.strip() == "":
                    errors.append(f"Required variable '{var.name}' was not provided")

    # 3. Referential integrity
    available_tools = {t.name for t in blueprint.tools} | (existing_tools or set())
    available_kbs = {k.name for k in blueprint.knowledge_bases} | (existing_kbs or set())
    blueprint_agents = {a.name: a for a in blueprint.agents}
    if len(blueprint_agents) < len(blueprint.agents):
        errors.append("Blueprint contains duplicate agent names")

    available_agents = set(blueprint_agents.keys()) | (existing_agents or set())

    for agent in blueprint.agents:
        if existing_agents and agent.name in existing_agents:
            errors.append(f"Agent name '{agent.name}' already exists in this workspace")

        for tool_name in agent.tools:
            if tool_name not in available_tools:
                errors.append(f"Agent '{agent.name}' references unknown tool '{tool_name}'")

        for kb_name in agent.knowledge_bases:
            if kb_name not in available_kbs:
                errors.append(f"Agent '{agent.name}' references unknown knowledge base '{kb_name}'")

        for delegate in agent.delegates:
            if delegate.agent not in available_agents:
                errors.append(f"Agent '{agent.name}' delegates to unknown agent '{delegate.agent}'")
            elif delegate.agent == agent.name:
                errors.append(f"Agent '{agent.name}' cannot delegate to itself")
            else:
                # Subagents cannot delegate (MAX_DELEGATION_DEPTH = 1)
                subagent_obj = blueprint_agents.get(delegate.agent)
                if subagent_obj and subagent_obj.delegates:
                    errors.append(
                        f"Agent '{agent.name}' delegates to '{delegate.agent}', which also "
                        "has delegates (delegation depth cannot exceed 1)"
                    )

    chaining_edges: list[tuple[str, str]] = []
    for trigger in blueprint.triggers:
        if trigger.agent not in available_agents:
            errors.append(f"Trigger '{trigger.name}' targets unknown agent '{trigger.agent}'")

        if trigger.type == "agent_completion":
            if not trigger.source_agent:
                errors.append(f"Chaining trigger '{trigger.name}' requires a 'source_agent'")
            elif trigger.source_agent == trigger.agent:
                errors.append(
                    f"Chaining trigger '{trigger.name}' cannot chain agent '{trigger.agent}' to itself"
                )
            elif trigger.source_agent not in available_agents:
                errors.append(
                    f"Chaining trigger '{trigger.name}' references unknown source agent "
                    f"'{trigger.source_agent}'"
                )
            else:
                chaining_edges.append((trigger.source_agent, trigger.agent))

    # Cycle detection in chaining graph (DFS)
    if chaining_edges:
        adj: dict[str, list[str]] = {}
        for src, dst in chaining_edges:
            adj.setdefault(src, []).append(dst)

        visited: dict[str, int] = {}

        def has_cycle(node: str, path: list[str]) -> list[str] | None:
            visited[node] = 1
            for neighbor in adj.get(node, []):
                if visited.get(neighbor) == 1:
                    return [*path, neighbor]
                if visited.get(neighbor, 0) == 0:
                    found = has_cycle(neighbor, [*path, neighbor])
                    if found:
                        return found
            visited[node] = 2
            return None

        for node in list(adj.keys()):
            if visited.get(node, 0) == 0:
                cycle = has_cycle(node, [node])
                if cycle:
                    errors.append(f"Chaining cycle detected among agents: {' -> '.join(cycle)}")
                    break

    for channel in blueprint.channels:
        if channel.agent and channel.agent not in available_agents:
            errors.append(f"Channel '{channel.name}' targets unknown agent '{channel.agent}'")

    if errors:
        raise BlueprintValidationError(errors)


def resolve_blueprint_variables(
    blueprint: Blueprint,
    variable_values: dict[str, str],
) -> Blueprint:
    """Build a new Blueprint with all ${VAR} occurrences substituted."""
    mapping: dict[str, str] = {}
    for var in blueprint.variables:
        if var.name in variable_values and variable_values[var.name] is not None:
            mapping[var.name] = str(variable_values[var.name])
        elif var.default is not None:
            mapping[var.name] = str(var.default)

    raw_data = blueprint.model_dump(mode="json")
    resolved_data = _replace_env_vars(raw_data, mapping)
    return Blueprint.model_validate(resolved_data)


@dataclass
class BlueprintImportResult:
    """Outcome of importing a blueprint into a workspace."""

    workspace_id: uuid.UUID
    tools_created: int = 0
    knowledge_bases_created: int = 0
    agents_created: int = 0
    delegations_created: int = 0
    triggers_created: int = 0
    channels_created: int = 0
    agent_ids: dict[str, uuid.UUID] = field(default_factory=dict)


async def import_blueprint(
    session: AsyncSession,
    workspace: Workspace,
    blueprint_yaml: str,
    variable_values: dict[str, str] | None = None,
    agent_repo: AgentRepository | None = None,
    tool_repo: ToolRepository | None = None,
    kb_repo: KnowledgeBaseRepository | None = None,
    trigger_repo: TriggerRepository | None = None,
    channel_repo: ChannelRepository | None = None,
) -> BlueprintImportResult:
    """Validate, resolve, and provision a blueprint into the active workspace atomically."""
    variable_values = variable_values or {}

    try:
        raw_dict = yaml.safe_load(blueprint_yaml)
        if not isinstance(raw_dict, dict):
            raise BlueprintValidationError(["Invalid YAML format: root must be a mapping"])
        blueprint = Blueprint.model_validate(raw_dict)
    except Exception as exc:
        if isinstance(exc, BlueprintValidationError):
            raise
        raise BlueprintValidationError([f"Failed to parse blueprint YAML: {exc}"]) from exc

    agent_repo = agent_repo or AgentRepository(session)
    tool_repo = tool_repo or ToolRepository(session)
    kb_repo = kb_repo or KnowledgeBaseRepository(session)
    trigger_repo = trigger_repo or TriggerRepository(session)
    channel_repo = channel_repo or ChannelRepository(session)

    existing_tools_rows = await tool_repo.list(workspace_id=workspace.id)
    existing_kbs_rows = await kb_repo.list_with_counts(workspace_id=workspace.id)
    existing_agents_rows = await agent_repo.list(workspace_id=workspace.id, include_archived=True)

    existing_tools = {t.name for t in existing_tools_rows}
    existing_kbs = {k[0].name for k in existing_kbs_rows}
    existing_agents = {a.name for a in existing_agents_rows}

    # Validate referential integrity and completeness
    validate_blueprint_integrity(
        blueprint,
        variable_values=variable_values,
        existing_tools=existing_tools,
        existing_kbs=existing_kbs,
        existing_agents=existing_agents,
    )

    # Resolve variables
    resolved = resolve_blueprint_variables(blueprint, variable_values)

    try:
        async with session.begin_nested():
            # 1. Knowledge Bases
            kb_id_by_name: dict[str, uuid.UUID] = {k[0].name: k[0].id for k in existing_kbs_rows}
            kbs_created = 0
            for kb in resolved.knowledge_bases:
                if kb.name in kb_id_by_name:
                    continue
                existing_kb = await kb_repo.get_by_name(kb.name, workspace_id=workspace.id)
                if existing_kb:
                    kb_id_by_name[kb.name] = existing_kb.id
                else:
                    kb_row = await kb_repo.create(
                        workspace_id=workspace.id,
                        name=kb.name,
                        description=kb.description,
                        embedding_provider=kb.embedding_provider,
                        embedding_model=kb.embedding_model,
                        embedding_dim=kb.embedding_dim,
                    )
                    kb_id_by_name[kb.name] = kb_row.id
                    kbs_created += 1

            # 2. Tools
            tool_id_by_name: dict[str, uuid.UUID] = {t.name: t.id for t in existing_tools_rows}
            tools_created = 0
            for tool in resolved.tools:
                if tool.name in tool_id_by_name:
                    continue
                existing_tool = await tool_repo.get_by_name(tool.name, workspace_id=workspace.id)
                if existing_tool:
                    tool_id_by_name[tool.name] = existing_tool.id
                else:
                    tool_row = await tool_repo.create(
                        workspace_id=workspace.id,
                        name=tool.name,
                        kind=tool.kind,
                        description=tool.description,
                        input_schema=tool.input_schema,
                        config=tool.config,
                        enabled=tool.enabled,
                    )
                    tool_id_by_name[tool.name] = tool_row.id
                    tools_created += 1

            # 3. Agents (First pass without subagents)
            agent_id_by_name: dict[str, uuid.UUID] = {a.name: a.id for a in existing_agents_rows}
            agent_row_by_name: dict[str, Any] = {}
            agents_created = 0
            for agent in resolved.agents:
                tool_ids = [
                    tool_id_by_name[t_name] for t_name in agent.tools if t_name in tool_id_by_name
                ]
                kb_ids = [
                    kb_id_by_name[k_name]
                    for k_name in agent.knowledge_bases
                    if k_name in kb_id_by_name
                ]

                agent_row = await agent_repo.create(
                    workspace_id=workspace.id,
                    name=agent.name,
                    objective=agent.objective,
                    guidance=agent.guidance,
                    provider=agent.provider,
                    model=agent.model,
                    provider_params=agent.provider_params or {},
                    max_iterations=agent.max_iterations,
                    monthly_cap_cents=agent.monthly_cap_cents,
                    memory_enabled=agent.memory_enabled,
                    tool_ids=tool_ids,
                    knowledge_base_ids=kb_ids,
                    subagents=[],
                )
                agent_id_by_name[agent.name] = agent_row.id
                agent_row_by_name[agent.name] = agent_row
                agents_created += 1

            # 4. Delegations (Second pass)
            delegations_created = 0
            for agent in resolved.agents:
                if not agent.delegates:
                    continue
                agent_row = agent_row_by_name.get(agent.name)
                if not agent_row:
                    continue
                subagent_links = [
                    SubagentLink(
                        subagent_id=agent_id_by_name[del_entry.agent],
                        alias=del_entry.alias,
                        task_hint=del_entry.task_hint,
                    )
                    for del_entry in agent.delegates
                    if del_entry.agent in agent_id_by_name
                ]
                await agent_repo.replace_links(agent_row, subagents=subagent_links)
                delegations_created += len(subagent_links)

            # 5. Triggers
            triggers_created = 0
            for trigger in resolved.triggers:
                target_id = agent_id_by_name.get(trigger.agent)
                if not target_id:
                    continue
                source_id = (
                    agent_id_by_name.get(trigger.source_agent) if trigger.source_agent else None
                )
                token = trigger.webhook_token
                if trigger.type == "webhook" and (not token or "${" in token):
                    token = new_webhook_token()

                await trigger_repo.create(
                    workspace_id=workspace.id,
                    name=trigger.name,
                    type=trigger.type,
                    agent_id=target_id,
                    input_template=trigger.input_template,
                    cron_expression=trigger.cron_expression,
                    timezone=trigger.timezone,
                    webhook_token=token,
                    source_agent_id=source_id,
                    on_status=trigger.on_status,
                    enabled=trigger.enabled,
                )
                triggers_created += 1

            # 6. Channels
            channels_created = 0
            for channel in resolved.channels:
                target_id = agent_id_by_name.get(channel.agent) if channel.agent else None
                await channel_repo.create(
                    workspace_id=workspace.id,
                    name=channel.name,
                    type=channel.type,
                    mode=channel.mode,
                    agent_id=target_id,
                    credentials=channel.credentials,
                    status=channel.status,
                )
                channels_created += 1

        await session.flush()
    except Exception:
        await session.rollback()
        raise

    return BlueprintImportResult(
        workspace_id=workspace.id,
        tools_created=tools_created,
        knowledge_bases_created=kbs_created,
        agents_created=agents_created,
        delegations_created=delegations_created,
        triggers_created=triggers_created,
        channels_created=channels_created,
        agent_ids=agent_id_by_name,
    )

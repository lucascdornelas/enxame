"""Declarative Blueprint schema (v3.0).

A Blueprint specifies a complete, portable topology: agents, their associated tools,
knowledge bases, triggers, delegation edges and required variables/secrets.
"""

from __future__ import annotations

from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field, model_validator


class BlueprintMetadata(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    slug: str | None = None
    title: str | None = None
    summary: str | None = None
    author: str | None = None
    tags: list[str] = Field(default_factory=list)
    category: str | None = None
    difficulty: str | None = None
    estimated_setup_time: str | None = None
    required_integrations: list[str] = Field(default_factory=list)
    roi_highlight: str | None = None
    architecture_preview: dict[str, Any] | None = None

    @model_validator(mode="before")
    @classmethod
    def _normalize_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Synchronize title <-> name
            if not data.get("name") and data.get("title"):
                data["name"] = data["title"]
            elif not data.get("title") and data.get("name"):
                data["title"] = data["name"]

            # Synchronize summary <-> description
            if not data.get("description") and data.get("summary"):
                data["description"] = data["summary"]
            elif not data.get("summary") and data.get("description"):
                data["summary"] = data["description"]
        return data


class BlueprintVariable(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(pattern=r"^[A-Za-z0-9_]{1,128}$")
    description: str | None = None
    default: str | None = None
    required: bool = True
    secret: bool = False


class BlueprintTool(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    kind: str = Field(pattern=r"^(http|transform|mcp)$")
    description: str
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool = True

    @model_validator(mode="before")
    @classmethod
    def _normalize_tool(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("name") and data.get("id"):
                data["name"] = data["id"]
            if data.get("name"):
                data["name"] = str(data["name"]).lower().replace("-", "_")
            if not data.get("config") and data.get("configuration"):
                data["config"] = data["configuration"]
            elif "config" not in data or not isinstance(data.get("config"), dict):
                data["config"] = {}

            # Map top-level url or config url/endpoint to url_template
            cfg = data["config"]
            if not cfg.get("url_template"):
                found_url = (
                    cfg.get("url") or cfg.get("endpoint") or data.get("url") or data.get("endpoint")
                )
                if found_url:
                    cfg["url_template"] = found_url
            if "method" in cfg and isinstance(cfg["method"], str):
                cfg["method"] = cfg["method"].upper()
            elif "method" not in cfg:
                cfg["method"] = "POST" if cfg.get("body_template") or cfg.get("body") else "GET"

            if not data.get("input_schema") and data.get("parameters"):
                data["input_schema"] = data["parameters"]
            elif "input_schema" not in data:
                data["input_schema"] = {"type": "object", "properties": {}}
            kind = str(data.get("kind", "")).lower()
            if kind in ("http_request", "http-request", "rest", "api"):
                data["kind"] = "http"
            elif kind in ("python", "code", "script"):
                data["kind"] = "transform"
            elif kind:
                data["kind"] = kind
        return data


class BlueprintKnowledgeBase(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)
    description: str = Field(min_length=1)
    embedding_provider: str
    embedding_model: str
    embedding_dim: int = Field(gt=0)


class BlueprintDelegate(BaseModel):
    model_config = ConfigDict(extra="ignore")

    alias: str = Field(pattern=r"^[a-z0-9_]{1,32}$")
    task_hint: str = Field(min_length=1)
    agent: str = Field(min_length=1)


class BlueprintAgent(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1, max_length=128)
    objective: str = Field(min_length=1)
    guidance: str | None = None
    system_prompt: str | None = None
    provider: str = "google"
    model: str = "gemini-3.6-flash"
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = 15
    monthly_cap_cents: Decimal | int | None = None
    memory_enabled: bool = True
    tools: list[str] = Field(default_factory=list)
    knowledge_bases: list[str] = Field(default_factory=list)
    delegates: list[BlueprintDelegate] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_agent(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("name") and data.get("id"):
                data["name"] = data["id"]
            if isinstance(data.get("model"), dict):
                model_dict = data["model"]
                if model_dict.get("provider") and not data.get("provider"):
                    data["provider"] = model_dict["provider"]
                if model_dict.get("temperature") and not data.get("provider_params"):
                    data["provider_params"] = {"temperature": model_dict["temperature"]}
                data["model"] = model_dict.get("model") or "gemini-3.6-flash"
            if data.get("model") == "gemini-3.5-flash":
                data["model"] = "gemini-3.6-flash"
            if not data.get("objective"):
                data["objective"] = (
                    data.get("role")
                    or data.get("description")
                    or data.get("goal")
                    or data.get("summary")
                    or f"Atuar como {data.get('name', 'agente')} operacional"
                )
            if not data.get("guidance") and data.get("prompt"):
                data["guidance"] = data["prompt"]
            if not data.get("system_prompt") and data.get("prompt"):
                data["system_prompt"] = data["prompt"]

            raw_delegates = (
                data.get("delegates") or data.get("delegates_to") or data.get("subagents")
            )
            if raw_delegates and isinstance(raw_delegates, list):
                normalized_delegates: list[Any] = []
                for item in raw_delegates:
                    if isinstance(item, BlueprintDelegate):
                        normalized_delegates.append(item)
                    elif isinstance(item, str):
                        clean_alias = item.lower().replace("-", "_")[:32]
                        normalized_delegates.append(
                            {
                                "alias": clean_alias,
                                "task_hint": f"Delegar tarefas especializadas para {item}",
                                "agent": item,
                            }
                        )
                    elif isinstance(item, dict):
                        agent_name = (
                            item.get("agent")
                            or item.get("subagent")
                            or item.get("id")
                            or item.get("name")
                        )
                        alias = item.get("alias") or (
                            str(agent_name).lower().replace("-", "_")[:32]
                            if agent_name
                            else "subagent"
                        )
                        hint = (
                            item.get("task_hint")
                            or item.get("hint")
                            or f"Delegar para {agent_name}"
                        )
                        normalized_delegates.append(
                            {
                                "alias": alias,
                                "task_hint": hint,
                                "agent": str(agent_name),
                            }
                        )
                    else:
                        normalized_delegates.append(item)
                data["delegates"] = normalized_delegates
        return data


class BlueprintTrigger(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)
    type: str = Field(pattern=r"^(cron|webhook|manual|agent_completion|channel)$")
    agent: str = Field(min_length=1)
    input_template: str = Field(min_length=1)
    enabled: bool = True
    cron_expression: str | None = None
    timezone: str | None = None
    webhook_token: str | None = None
    source_agent: str | None = None
    on_status: list[str] = Field(default_factory=lambda: ["succeeded"])


class BlueprintChannel(BaseModel):
    model_config = ConfigDict(extra="ignore")

    name: str = Field(min_length=1)
    type: str
    mode: str = "autonomous"
    agent: str | None = None
    credentials: dict[str, Any] = Field(default_factory=dict)
    status: str = "active"


class Blueprint(BaseModel):
    model_config = ConfigDict(extra="ignore")

    version: Literal["3.0"] = "3.0"
    metadata: BlueprintMetadata
    variables: list[BlueprintVariable] = Field(default_factory=list)
    tools: list[BlueprintTool] = Field(default_factory=list)
    knowledge_bases: list[BlueprintKnowledgeBase] = Field(default_factory=list)
    agents: list[BlueprintAgent] = Field(default_factory=list)
    triggers: list[BlueprintTrigger] = Field(default_factory=list)
    channels: list[BlueprintChannel] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def _normalize_blueprint(cls, data: Any) -> Any:
        if isinstance(data, dict):
            # Normalize version if given as number or unquoted
            if "version" in data:
                ver_str = str(data["version"]).strip().strip("'\"")
                if ver_str in ("3", "3.0"):
                    data["version"] = "3.0"
            else:
                data["version"] = "3.0"

            # Normalize metadata if missing or placed at root level
            if not data.get("metadata"):
                data["metadata"] = {
                    "name": data.get("name") or data.get("title") or "Solucao Proposta",
                    "description": (
                        data.get("description")
                        or data.get("summary")
                        or "Arquitetura multi-agentes gerada pelo Solution Architect"
                    ),
                    "tags": data.get("tags") or [],
                    "category": data.get("category"),
                }
            elif isinstance(data["metadata"], dict):
                if not data["metadata"].get("name") and (data.get("name") or data.get("title")):
                    data["metadata"]["name"] = data.get("name") or data.get("title")
                if not data["metadata"].get("description") and (
                    data.get("description") or data.get("summary")
                ):
                    data["metadata"]["description"] = data.get("description") or data.get("summary")
        return data

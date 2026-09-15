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
    model: str = "gemini-3.5-flash"
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = 15
    monthly_cap_cents: Decimal | int | None = None
    memory_enabled: bool = True
    tools: list[str] = Field(default_factory=list)
    knowledge_bases: list[str] = Field(default_factory=list)
    delegates: list[BlueprintDelegate] = Field(default_factory=list)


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

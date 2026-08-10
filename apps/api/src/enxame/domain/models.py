from __future__ import annotations

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


class ToolKind(StrEnum):
    HTTP = "http"
    TRANSFORM = "transform"  # implemented in Phase 3


class AuthType(StrEnum):
    NONE = "none"
    BEARER = "bearer"
    HEADER = "header"
    QUERY = "query"


class ToolAuth(BaseModel):
    type: AuthType = AuthType.NONE
    secret_env: str | None = None
    param: str | None = None

    @model_validator(mode="after")
    def check_required_fields(self) -> ToolAuth:
        if self.type is AuthType.NONE:
            return self
        if not self.secret_env:
            raise ValueError(f"auth.secret_env is required for type={self.type}")
        if self.type in (AuthType.HEADER, AuthType.QUERY) and not self.param:
            raise ValueError(f"auth.param is required for type={self.type}")
        return self


class HttpToolConfig(BaseModel):
    method: Literal["GET", "POST", "PUT", "PATCH", "DELETE"]
    url_template: str
    headers: dict[str, str] = Field(default_factory=dict)
    body_template: dict[str, Any] | None = None
    auth: ToolAuth = Field(default_factory=ToolAuth)
    response_path: str | None = None
    timeout_seconds: int = 30

    @field_validator("url_template")
    @classmethod
    def must_be_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("url_template must use https")
        return value


CONFIG_BY_KIND: dict[ToolKind, type[BaseModel]] = {
    ToolKind.HTTP: HttpToolConfig,
}


class Tool(BaseModel):
    id: str
    kind: ToolKind
    name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    description: str
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool = True

    @field_validator("input_schema")
    @classmethod
    def schema_must_be_object(cls, value: dict[str, Any]) -> dict[str, Any]:
        if value.get("type") != "object":
            raise ValueError("input_schema must be type: object")
        if "properties" not in value:
            raise ValueError("input_schema must declare properties")
        return value

    @model_validator(mode="after")
    def config_must_match_kind(self) -> Tool:
        self.parsed_config()
        return self

    def parsed_config(self) -> BaseModel:
        model = CONFIG_BY_KIND.get(self.kind)
        if model is None:
            raise ValueError(f"kind has no supported configuration in this phase: {self.kind}")
        return model.model_validate(self.config)


class Agent(BaseModel):
    id: str
    name: str
    objective: str
    guidance: str | None = None
    provider: str = "anthropic"
    model: str = "claude-opus-5"
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = 15
    status: Literal["active", "paused"] = "active"
    paused_reason: str | None = None
    tools: list[Tool] = Field(default_factory=list)

    def system_prompt(self) -> str:
        blocks = [self.objective]
        if self.guidance:
            blocks.append(self.guidance)
        return "\n\n".join(blocks)


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXHAUSTED = "exhausted"
    CANCELLED = "cancelled"

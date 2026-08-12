"""The request and response bodies of the HTTP API.

Two things live here that could have lived in a route handler, and both are here for the
same reason. ``ToolCreate`` validates the input schema and the kind-specific config as
part of *being* a ``ToolCreate``, rather than as steps a handler remembers to run: a rule
enforced by the model applies on every path that parses one, produces FastAPI's ordinary
422 body with the offending field in ``loc``, and shows up in the generated OpenAPI
document instead of only in the source of one endpoint.

The output models are deliberately not the ORM rows with ``from_attributes`` turned on.
Every field a client sees is named here, so adding a column — a stored credential, an
internal cost figure — does not publish it by default.
"""

from __future__ import annotations

from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError, ValidationInfo, field_validator

from enxame.domain.models import CONFIG_BY_KIND, ToolKind, validate_input_schema


def _config_error_summary(exc: ValidationError) -> str:
    """One line naming each rejected field, from a nested ``ValidationError``.

    ``str(exc)`` is a multi-line report ending in a link to the Pydantic documentation and
    echoing the value that was rejected. That is written for whoever is reading a
    traceback, not for the operator's browser — and once this message is embedded in the
    outer model's error it arrives as a JSON string with newlines in it, which no client
    renders usefully. The location and the reason are the parts that survive the trip.
    """
    return "; ".join(
        f"config.{'.'.join(str(part) for part in error['loc'])}: "
        f"{error['msg'].removeprefix('Value error, ')}"
        for error in exc.errors()
    )


class ToolCreate(BaseModel):
    kind: ToolKind
    name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    description: str = Field(min_length=1)
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool = True

    @field_validator("input_schema")
    @classmethod
    def schema_must_describe_an_object(cls, value: dict[str, Any]) -> dict[str, Any]:
        return validate_input_schema(value)

    @field_validator("config")
    @classmethod
    def config_must_match_kind(cls, value: dict[str, Any], info: ValidationInfo) -> dict[str, Any]:
        """Parse ``config`` with the model its ``kind`` names, and store what came back.

        A field validator rather than a model validator so the error lands on ``config``
        instead of on the body as a whole — the client is told which field to fix. It can
        see ``kind`` because field validators run in declaration order and ``kind`` is
        declared first; when ``kind`` itself failed, it is absent from ``info.data`` and
        this check stands aside rather than reporting a second, derived complaint.

        The parsed form is what is returned, so what reaches the database is the config
        with its defaults filled in — an HTTP tool stored without ``timeout_seconds``
        would otherwise depend on every later reader applying the same default.
        """
        kind = info.data.get("kind")
        if kind is None:
            return value
        model = CONFIG_BY_KIND.get(kind)
        if model is None:
            raise ValueError(f"kind has no supported configuration in this phase: {kind}")
        try:
            return model.model_validate(value).model_dump(mode="json")
        except ValidationError as exc:
            raise ValueError(_config_error_summary(exc)) from exc


class ToolOut(BaseModel):
    id: str
    kind: str
    name: str
    description: str
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool
    created_at: datetime


class ToolList(BaseModel):
    items: list[ToolOut]


class ToolTestRequest(BaseModel):
    input: dict[str, Any] = Field(default_factory=dict)


class ToolTestResponse(BaseModel):
    content: str
    is_error: bool
    status_code: int | None = None


class AgentCreate(BaseModel):
    name: str = Field(min_length=1)
    objective: str = Field(min_length=1)
    guidance: str | None = None
    provider: str = "anthropic"
    model: str = "claude-opus-5"
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = Field(default=15, ge=1, le=50)
    tool_ids: list[str] = Field(default_factory=list)


class AgentOut(BaseModel):
    id: str
    name: str
    objective: str
    guidance: str | None
    provider: str
    model: str
    max_iterations: int
    status: str
    tool_ids: list[str]
    created_at: datetime


class AgentList(BaseModel):
    items: list[AgentOut]


class RunCreate(BaseModel):
    input: str = Field(min_length=1)


class RunStepOut(BaseModel):
    ordinal: int
    iteration: int
    type: str
    payload: dict[str, Any]
    duration_ms: int | None


class RunOut(BaseModel):
    id: str
    agent_id: str
    status: str
    input: str
    output: str | None
    error: str | None
    iterations: int
    input_tokens: int
    output_tokens: int
    created_at: datetime
    steps: list[RunStepOut] = Field(default_factory=list)


class RunList(BaseModel):
    items: list[RunOut]

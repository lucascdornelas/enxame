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

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel, Field, ValidationError, ValidationInfo, field_validator

from enxame.adapters.chat_models import ALLOWED_PROVIDER_PARAMS, SUPPORTED_PROVIDERS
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
    # ``uuid.UUID`` rather than ``str``: the handler has to hand the repository real UUIDs
    # for the link rows, and converting them there puts the conversion inside a ``try``
    # that only knows about database errors — so ``tool_ids: ["nonsense"]`` arrives as a
    # 500 instead of a 422 naming the element that is wrong.
    tool_ids: list[uuid.UUID] = Field(default_factory=list)

    @field_validator("provider")
    @classmethod
    def provider_must_be_one_this_version_can_build(cls, value: str) -> str:
        """Refuse a provider at the form rather than at the run.

        ``build_chat_model`` raises ``UnsupportedProviderError`` for anything it has no
        branch for — but it runs in the worker, so without this the agent is saved, the
        201 says it was accepted, and the refusal surfaces as a failed run whenever
        somebody next triggers it.
        """
        if value not in SUPPORTED_PROVIDERS:
            raise ValueError(f"provider not supported in this version: {value}")
        return value

    @field_validator("provider_params")
    @classmethod
    def provider_params_must_be_tuning_knobs(cls, value: dict[str, Any]) -> dict[str, Any]:
        """The adapter's allow-list, applied where the operator can still read the answer.

        The names are imported rather than restated. A second copy would be a second thing
        to keep current, and the list is a security boundary — it is what stops
        ``base_url`` pointing the deployment's own key at another host — so a copy that
        fell behind would either refuse a legitimate parameter or advertise a rejection
        the adapter no longer makes. ``api`` importing ``adapters`` is the direction the
        routes already take (``routes.tools`` builds an ``HttpToolExecutor``), and it is
        the cheaper of the two: the alternative is lifting the list into ``domain``, where
        nothing else needs it until the Phase 4 capability registry gives it neighbours —
        and where a comment about ``ChatAnthropic``'s field aliases, which is what the list
        is really about, would have no business being. It costs nothing at import: the
        adapter keeps its own client import behind ``TYPE_CHECKING``.

        Applied without regard to ``provider`` because there is exactly one provider to
        regard. When there is a second, this reads the list for ``info.data["provider"]``
        and ``build_chat_model`` keeps its own check either way — the executor loads
        agents straight from the database, so this validator is never the last line.
        """
        rejected = sorted(set(value) - ALLOWED_PROVIDER_PARAMS)
        if rejected:
            raise ValueError("provider_params not accepted: " + ", ".join(rejected))
        return value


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


class RunStatusOut(BaseModel):
    """The body of the ``status`` and ``done`` frames of the SSE stream (spec §6.2).

    A model for what could have been one f-string of JSON, and deliberately: the value
    interpolated into that string is a status read straight off a database column, and the
    day something puts a quote or a brace in it the stream stops being parseable rather
    than merely wrong. Serialising it the same way as every other body means the escaping
    is done by the library that owns it, in a module that already had one to hand.
    """

    status: str
    iterations: int

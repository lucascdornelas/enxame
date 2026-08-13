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


def validate_input_schema(value: dict[str, Any]) -> dict[str, Any]:
    """Reject an input schema ``graph.tools._build_model`` could not turn into a model.

    Written against what the consumer actually does rather than against JSON Schema:
    ``_build_model`` iterates ``properties`` as a mapping, reads ``type`` off each
    definition as a mapping, and looks names up in ``required``. A payload that satisfies
    only "type is object and properties is present" — ``properties`` as a list, say —
    passes that shallower check and then raises ``AttributeError`` deep inside a run,
    minutes after the registration that caused it and with no route back to the operator.

    Unknown property *types* are deliberately not rejected: ``_build_model`` falls back to
    ``str`` for them, which lets the call reach an executor that can say what really went
    wrong. What is rejected is structure the fallback cannot rescue.
    """
    if value.get("type") != "object":
        raise ValueError("input_schema must be type: object")
    if "properties" not in value:
        raise ValueError("input_schema must declare properties")

    properties = value["properties"]
    # ``ValueError`` throughout, including for the type checks, and not the ``TypeError``
    # the linter suggests: the caller is Pydantic, which converts a ``ValueError`` from a
    # validator into a 422 naming the field and lets a ``TypeError`` out as a 500. The
    # shape of the value is the client's mistake, not the program's.
    if not isinstance(properties, dict):
        raise ValueError("input_schema.properties must be an object")  # noqa: TRY004
    for name, definition in properties.items():
        if not isinstance(definition, dict):
            raise ValueError(f"input_schema.properties.{name} must be an object")  # noqa: TRY004

    required = value.get("required", [])
    if not isinstance(required, list) or not all(isinstance(name, str) for name in required):
        raise ValueError("input_schema.required must be a list of property names")
    # A required name with no definition is not a validation the generated model can
    # enforce — ``_build_model`` only ever consults ``required`` for properties it is
    # already building — so it would leave the tool's author believing an argument is
    # mandatory while the model is free to omit it.
    for name in required:
        if name not in properties:
            raise ValueError(f"input_schema.required names an undeclared property: {name}")

    return value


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
        return validate_input_schema(value)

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
    # Literals, and not ``get_settings().default_provider``. The domain layer describes what
    # an agent *is*; reading the deployment's configuration here would make constructing one
    # depend on ``DATABASE_URL`` and ``REDIS_URL`` being set, which is how a pure model
    # becomes untestable without an environment — and it would import ``config``, the one
    # direction this package does not take. These are the fallback for an ``Agent`` built
    # without them, and ``tests/unit/test_domain_models.py`` pins them to the shipped
    # ``Settings`` defaults so the two cannot drift apart in silence.
    provider: str = "google"
    model: str = "gemini-2.5-pro"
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

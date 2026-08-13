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
from typing import Any, Literal

from pydantic import (
    BaseModel,
    Field,
    ValidationError,
    ValidationInfo,
    field_validator,
    model_validator,
)

from enxame.adapters.chat_models import (
    PROVIDERS,
    SUPPORTED_PROVIDERS,
    allowed_params_for,
    configured_providers,
)
from enxame.config import get_settings
from enxame.domain.models import (
    CONFIG_BY_KIND,
    RunStatus,
    ToolKind,
    TriggerType,
    validate_cron_expression,
    validate_input_schema,
    validate_timezone,
)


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
    # ``None`` means "the client did not choose", not a value. A literal default here would
    # be published in the OpenAPI document — a request model's schema is built once at
    # import — and would then freeze whichever value the first process to import this module
    # happened to see, which is why it is not read from ``Settings`` at this line. It is
    # read one validator down instead, per request, so that ``DEFAULT_MODEL`` in a
    # deployment's `.env` is actually what an omitted field resolves to. An earlier version
    # carried the literals here and silently ignored that setting.
    provider: str | None = None
    model: str | None = None
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = Field(default=15, ge=1, le=50)
    # ``uuid.UUID`` rather than ``str``: the handler has to hand the repository real UUIDs
    # for the link rows, and converting them there puts the conversion inside a ``try``
    # that only knows about database errors — so ``tool_ids: ["nonsense"]`` arrives as a
    # 500 instead of a 422 naming the element that is wrong.
    tool_ids: list[uuid.UUID] = Field(default_factory=list)

    @model_validator(mode="before")
    @classmethod
    def fall_back_to_this_deployments_defaults(cls, data: Any) -> Any:
        """Fill ``provider`` and ``model`` from ``Settings`` when the client named neither.

        ``mode="before"`` so the field validators below still see real strings and the
        resolved provider goes through the same two refusals a named one does — a
        ``DEFAULT_PROVIDER`` whose key was never set has to be caught here rather than at the
        first run.

        Read per request rather than at import, which is the whole point: these are the only
        values in this model that belong to the deployment rather than to the request, and
        an operator who sets ``DEFAULT_MODEL`` and watches agents come out on another model
        has no way to tell where the substitution happened.
        """
        if not isinstance(data, dict):
            return data
        settings = get_settings()
        # ``or`` rather than a key check: an explicit ``null`` and an omitted field mean the
        # same thing here, and a client that sends one should not get a different answer.
        return {
            **data,
            "provider": data.get("provider") or settings.default_provider,
            "model": data.get("model") or settings.default_model,
        }

    @field_validator("provider")
    @classmethod
    def provider_must_be_one_this_deployment_can_call(cls, value: str) -> str:
        """Refuse a provider at the form rather than at the run, for either of two reasons.

        ``build_chat_model`` raises ``UnsupportedProviderError`` for anything the registry
        has no entry for and ``ProviderNotConfiguredError`` for an entry whose key this
        deployment never set — but it runs in the worker, so without this the agent is
        saved, the 201 says it was accepted, and the refusal surfaces as a failed run
        whenever somebody next triggers it.

        The two refusals are worded apart because the repairs are. An unsupported provider
        is a typo in this form. An unconfigured one is a line missing from ``.env``, which
        only whoever runs the deployment can add — so the message names the variable rather
        than leaving them to find it, and lists what *is* usable so they can pick instead.
        """
        if value not in SUPPORTED_PROVIDERS:
            raise ValueError(f"provider not supported in this version: {value}")
        available = configured_providers()
        if value not in available:
            raise ValueError(
                f"provider not configured in this deployment: {value} "
                f"(set {PROVIDERS[value].key_env_var}); configured: "
                + (", ".join(sorted(available)) or "none")
            )
        return value

    @field_validator("provider_params")
    @classmethod
    def provider_params_must_be_tuning_knobs(
        cls, value: dict[str, Any], info: ValidationInfo
    ) -> dict[str, Any]:
        """The adapter's allow-list for *this* provider, where the operator can still read it.

        The names are imported rather than restated. A second copy would be a second thing
        to keep current, and the list is a security boundary — it is what stops
        ``base_url`` pointing the deployment's own key at another host — so a copy that
        fell behind would either refuse a legitimate parameter or advertise a rejection
        the adapter no longer makes. ``api`` importing ``adapters`` is the direction the
        routes already take (``routes.tools`` builds an ``HttpToolExecutor``), and it is
        the cheaper of the two: the alternative is lifting the registry into ``domain``,
        where nothing else needs it — and where comments about two clients' field aliases,
        which is what the lists are really about, would have no business being. It costs
        nothing at import: the adapter keeps its client imports inside its builders.

        Which list applies is read from ``info.data``, which carries ``provider`` because
        field validators run in declaration order and ``provider`` is declared first. When
        ``provider`` itself failed, it is absent from ``info.data`` and this check stands
        aside rather than guessing a list or reporting a second, derived complaint — the
        same shape as ``ToolCreate.config_must_match_kind``, and safe for the same reason:
        the request is already refused, so nothing is stored either way.

        ``build_chat_model`` keeps its own check regardless — the executor loads agents
        straight from the database, so this validator is never the last line.
        """
        provider = info.data.get("provider")
        if provider is None:
            return value
        rejected = sorted(set(value) - allowed_params_for(provider))
        if rejected:
            raise ValueError(f"provider_params not accepted for {provider}: " + ", ".join(rejected))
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


class ProviderOut(BaseModel):
    """One provider, as a client is allowed to see it.

    ``configured`` is a boolean and there is no field that could ever hold the key. That is
    the whole discipline of this model: the interface needs to know *whether* a key is set,
    never what it is, and a response model that names every field it publishes — the reason
    these are not ORM rows with ``from_attributes`` — is what keeps a later refactor from
    adding one.

    ``key_env_var`` is not key material: it is a constant in this source, the same string
    ``.env.example`` documents, and it is here so an operator reading "anthropic is not
    available" is told what to set instead of being sent to the source to find out.
    """

    name: str
    configured: bool
    key_env_var: str
    default_model: str


class ProviderList(BaseModel):
    """The catalogue, plus what a fresh agent form should start on.

    Unconfigured providers are listed rather than filtered out, which is the one decision
    in this shape. Filtering gives a form with a shorter select and no explanation, and the
    question an operator actually has — "why can I not pick Anthropic?" — has no answer
    anywhere in the interface. Listing them with ``configured: false`` lets the form show
    the option, refuse it, and name the variable that would enable it.
    """

    default_provider: str
    default_model: str
    items: list[ProviderOut]


class AgentPatch(BaseModel):
    """The two columns of an agent an operator has to be able to reach.

    Narrow on purpose. Phase 1 shipped no ``PATCH`` at all, which left ``status`` and
    ``paused_reason`` changeable only by SQL — so the pause gate was tested, worked, and was
    unreachable from the interface that is supposed to use it. Editing an agent's objective,
    guidance or tools is a different thing and brings the versioning question with it (a run
    from yesterday would otherwise be read under today's configuration), so it is not here.

    Every field is optional and "absent" is distinguished from ``null`` by
    ``model_fields_set``: a client clearing ``paused_reason`` sends ``null``, and one that
    only flips ``status`` must not have its reason wiped as a side effect.
    """

    status: Literal["active", "paused"] | None = None
    paused_reason: str | None = None


class ToolPatch(BaseModel):
    """The operator's kill switch, finally reachable.

    ``enabled`` is described throughout Phase 1 as what stops a tool being bound to any
    agent's model on the next run — and until this model there was no way to turn it off
    after registration. The only lever on a live tool was ``DELETE``, which answers 409
    precisely when the tool is in use, which is exactly when one wants to disable it.
    """

    enabled: bool | None = None


class TriggerCreate(BaseModel):
    """A trigger as a client may propose one.

    There is no ``webhook_token`` field, and that is the point rather than an omission: the
    token is the authentication on a public endpoint, so it is generated by the system and
    never chosen (§4.4). A model that accepted one would let a client set a guessable
    password on a URL.

    The conditional rules are the same ones ``domain.models.Trigger`` states and the
    migration enforces. Repeated here so the client is told which field to fix, in a 422 that
    names it, instead of receiving a constraint violation from the database.
    """

    name: str = Field(min_length=1)
    type: TriggerType
    agent_id: uuid.UUID
    input_template: str = Field(min_length=1)
    cron_expression: str | None = None
    timezone: str | None = None
    source_agent_id: uuid.UUID | None = None
    on_status: list[RunStatus] | None = None
    enabled: bool = True

    @field_validator("cron_expression")
    @classmethod
    def expression_must_parse(cls, value: str | None) -> str | None:
        return validate_cron_expression(value) if value else value

    @field_validator("timezone")
    @classmethod
    def zone_must_exist(cls, value: str | None) -> str | None:
        return validate_timezone(value) if value else value

    @field_validator("on_status")
    @classmethod
    def must_fire_on_something(cls, value: list[RunStatus] | None) -> list[RunStatus] | None:
        if value is not None and not value:
            raise ValueError("on_status must name at least one status")
        return value

    @model_validator(mode="after")
    def check_fields_required_by_type(self) -> TriggerCreate:
        if self.type is TriggerType.CRON:
            if not self.cron_expression:
                raise ValueError("cron_expression is required for type=cron")
            if not self.timezone:
                raise ValueError("timezone is required for type=cron")
        elif self.type is TriggerType.AGENT_COMPLETION and not self.source_agent_id:
            raise ValueError("source_agent_id is required for type=agent_completion")
        return self


class TriggerPatch(BaseModel):
    """What may be changed after registration.

    ``type`` and ``agent_id`` are absent deliberately: changing either turns a trigger into a
    different trigger while keeping the runs it already produced attached to it, and the
    history would then describe something that never happened. Delete and re-register is the
    honest way to do that.
    """

    name: str | None = Field(default=None, min_length=1)
    input_template: str | None = Field(default=None, min_length=1)
    cron_expression: str | None = None
    timezone: str | None = None
    on_status: list[RunStatus] | None = None
    enabled: bool | None = None

    @field_validator("cron_expression")
    @classmethod
    def expression_must_parse(cls, value: str | None) -> str | None:
        return validate_cron_expression(value) if value else value

    @field_validator("timezone")
    @classmethod
    def zone_must_exist(cls, value: str | None) -> str | None:
        return validate_timezone(value) if value else value

    @field_validator("on_status")
    @classmethod
    def must_fire_on_something(cls, value: list[RunStatus] | None) -> list[RunStatus] | None:
        if value is not None and not value:
            raise ValueError("on_status must name at least one status")
        return value


class TriggerOut(BaseModel):
    """A trigger as any client may read it — with no field able to hold the token.

    The same discipline as ``ProviderOut``: ``has_webhook_token`` is a boolean, and there is
    nowhere here for the secret itself to appear. The token is shown once, by
    ``TriggerCreated`` and ``TriggerTokenOut``, and after that the only way to obtain one is
    to regenerate it — which invalidates the old one, and is therefore an act the operator
    takes knowingly rather than a read they can do by accident.
    """

    id: str
    name: str
    type: str
    agent_id: str
    input_template: str
    cron_expression: str | None
    timezone: str | None
    source_agent_id: str | None
    on_status: list[str] | None
    enabled: bool
    has_webhook_token: bool
    next_run_at: datetime | None
    last_run_at: datetime | None
    created_at: datetime


class TriggerCreated(TriggerOut):
    """The 201 body: the trigger, plus the two things said exactly once.

    ``webhook_token`` is here and nowhere else, because this is the only moment it can be
    handed over — the interface shows the full URL and tells the operator it will not be
    shown again.

    ``cycle_warning`` is a warning and not a refusal (§5.2.1). An agent that reprocesses
    until a validation passes is a deliberate loop and a legitimate one; what the design
    requires is that no loop is unbounded, which ``MAX_CHAIN_DEPTH`` provides. Saying so at
    registration is what turns "unbounded" into something the operator chose.
    """

    webhook_token: str | None = None
    cycle_warning: str | None = None


class TriggerTokenOut(BaseModel):
    """The answer to a regeneration: the new token, once.

    A token in a URL passes through access logs, proxies and browser history (§4.4), so a
    leak is a question of when. This route is the answer to it, and the old token stops
    working the moment this is returned.
    """

    webhook_token: str


class TriggerList(BaseModel):
    items: list[TriggerOut]


class TriggerFire(BaseModel):
    """The body of a manual fire. The payload is whatever the operator wants to test with."""

    payload: dict[str, Any] = Field(default_factory=dict)


class CronPreview(BaseModel):
    """A cron expression and a zone, asked about before anything is stored.

    The count is capped because this is an unauthenticated-by-nature convenience on a form:
    the arithmetic is cheap, but an unbounded one is a request that computes for as long as
    the caller likes.
    """

    cron_expression: str
    timezone: str
    count: int = Field(default=5, ge=1, le=20)

    @field_validator("cron_expression")
    @classmethod
    def expression_must_parse(cls, value: str) -> str:
        return validate_cron_expression(value)

    @field_validator("timezone")
    @classmethod
    def zone_must_exist(cls, value: str) -> str:
        return validate_timezone(value)


class CronPreviewOut(BaseModel):
    """The next occurrences, in UTC, computed by the same code the tick uses.

    A preview from a second implementation would be worse than none: it would agree with the
    operator's expectation and disagree with the scheduler, which is the one combination that
    cannot be discovered until the schedule misfires.
    """

    occurrences: list[datetime]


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
    # What started this run and what it came from. Published because a chain that cannot be
    # read back is not auditable: without ``parent_run_id`` a pipeline of five links is five
    # loose runs in a list, which is exactly the state somebody is in when they need to work
    # out what a pipeline did wrong. ``idempotency_key`` is deliberately *not* here — it can
    # be a value the sender chose, and this model publishes only what a reader needs.
    trigger_id: str | None = None
    parent_run_id: str | None = None
    chain_depth: int = 0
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

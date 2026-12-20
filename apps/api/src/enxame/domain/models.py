from __future__ import annotations

import secrets
import uuid
from collections.abc import Sequence
from datetime import datetime
from enum import StrEnum
from typing import Any, Literal
from zoneinfo import ZoneInfo

import jmespath
from croniter import croniter
from pydantic import BaseModel, Field, field_validator, model_validator

DEFAULT_WORKSPACE_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
DEFAULT_WORKSPACE_SLUG = "default"


class WorkspaceStatus(StrEnum):
    ACTIVE = "active"
    SUSPENDED = "suspended"


class WorkspaceRole(StrEnum):
    ADMIN = "admin"
    BUILDER = "builder"
    OPERATOR = "operator"
    VIEWER = "viewer"


class User(BaseModel):
    id: uuid.UUID
    email: str
    hashed_password: str | None = None
    name: str | None = None
    avatar_url: str | None = None
    created_at: datetime
    updated_at: datetime | None = None


class WorkspaceMembership(BaseModel):
    id: uuid.UUID
    user_id: uuid.UUID
    workspace_id: uuid.UUID
    role: WorkspaceRole
    created_at: datetime
    updated_at: datetime | None = None


class Workspace(BaseModel):
    id: uuid.UUID
    slug: str
    name: str
    status: WorkspaceStatus = WorkspaceStatus.ACTIVE
    created_at: datetime
    updated_at: datetime


class ChannelType(StrEnum):
    WHATSAPP = "whatsapp"
    TELEGRAM = "telegram"
    ZENDESK = "zendesk"
    INTERCOM = "intercom"


class ChannelMode(StrEnum):
    AUTONOMOUS = "autonomous"
    DRAFT_INTERNAL_NOTE = "draft_internal_note"


class ChannelStatus(StrEnum):
    ACTIVE = "active"
    PAUSED = "paused"


class WhatsAppCredentials(BaseModel):
    phone_number_id: str
    access_token: str
    verify_token: str
    # The Meta app secret, which signs ``X-Hub-Signature-256``. Optional only because a
    # channel can be registered before the secret is to hand; a channel without it accepts
    # deliveries it cannot authenticate, and ``verify_token`` guards nothing but the
    # handshake.
    app_secret: str | None = None


class TelegramCredentials(BaseModel):
    bot_token: str
    secret_token: str | None = None


class ZendeskCredentials(BaseModel):
    subdomain: str
    email: str
    api_token: str
    webhook_signing_secret: str | None = None


class IntercomCredentials(BaseModel):
    access_token: str
    client_secret: str | None = None
    admin_id: str | None = None


CHANNEL_CREDENTIALS_MAP: dict[ChannelType, type[BaseModel]] = {
    ChannelType.WHATSAPP: WhatsAppCredentials,
    ChannelType.TELEGRAM: TelegramCredentials,
    ChannelType.ZENDESK: ZendeskCredentials,
    ChannelType.INTERCOM: IntercomCredentials,
}


class Channel(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    name: str
    type: ChannelType
    mode: ChannelMode = ChannelMode.AUTONOMOUS
    agent_id: uuid.UUID | None = None
    credentials: dict[str, Any]
    status: ChannelStatus = ChannelStatus.ACTIVE
    is_sandbox: bool = False
    created_at: datetime
    updated_at: datetime


class ThreadStatus(StrEnum):
    OPEN = "open"
    CLOSED = "closed"


class ThreadAssignedTo(StrEnum):
    AGENT = "agent"
    HUMAN = "human"


class MessageDirection(StrEnum):
    INBOUND = "inbound"
    OUTBOUND = "outbound"


class MessageRole(StrEnum):
    """Who spoke. Distinct from ``MessageDirection``, which is only which way it travelled.

    The two agree today and will not always: an outbound message is ``assistant`` when the
    agent wrote it and ``system`` when the platform did — a handover notice, a rate-limit
    apology — and both leave by the same door.
    """

    USER = "user"
    ASSISTANT = "assistant"
    OPERATOR = "operator"
    SYSTEM = "system"


class Thread(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    channel_id: uuid.UUID
    external_contact_id: str
    contact_metadata: dict[str, Any] = Field(default_factory=dict)
    status: ThreadStatus = ThreadStatus.OPEN
    assigned_to: ThreadAssignedTo | str = ThreadAssignedTo.AGENT
    last_message_at: datetime
    created_at: datetime
    updated_at: datetime


class ThreadMessage(BaseModel):
    id: uuid.UUID
    thread_id: uuid.UUID
    workspace_id: uuid.UUID
    channel_id: uuid.UUID
    direction: MessageDirection
    external_message_id: str
    role: MessageRole
    content: str
    media_urls: list[str] = Field(default_factory=list)
    run_id: uuid.UUID | None = None
    created_at: datetime


class ContactMemoryCategory(StrEnum):
    PREFERENCE = "preference"
    CONTEXT = "context"
    CONSTRAINT = "constraint"


class ContactMemory(BaseModel):
    id: uuid.UUID
    workspace_id: uuid.UUID
    external_contact_id: str
    channel_id: uuid.UUID | None = None
    fact: str
    category: ContactMemoryCategory
    source_run_id: uuid.UUID | None = None
    created_at: datetime
    updated_at: datetime


class ToolKind(StrEnum):
    HTTP = "http"
    TRANSFORM = "transform"
    MCP = "mcp"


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

    @model_validator(mode="before")
    @classmethod
    def _normalize_http_fields(cls, data: Any) -> Any:
        if isinstance(data, dict):
            if not data.get("url_template") and (data.get("url") or data.get("endpoint")):
                data["url_template"] = data.get("url") or data.get("endpoint")
            if "method" in data and isinstance(data["method"], str):
                data["method"] = data["method"].upper()
        return data

    @field_validator("url_template")
    @classmethod
    def must_be_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("url_template must use https")
        return value


class TransformToolConfig(BaseModel):
    """A deterministic reshape of data, stated as an expression (spec §4.2.3).

    No I/O, no code: JMESPath is not Turing-complete, does not import modules and cannot
    reach the host process, which is what lets this kind exist without a sandbox and what
    keeps §1.3.2's exclusion of arbitrary code intact.

    The expression is *fixed per tool*. JMESPath has no variable binding, so it cannot be
    parameterised by the call — the agent chooses which data to apply the transform to,
    never how. A registration that wants two shapes is two tools.

    **The expression is evaluated against ``{"data": …}``**, so it starts at ``data``:
    ``max(data.hourly.temperature_2m)``, never ``max(hourly.temperature_2m)``. Written
    without the prefix it compiles — every name is legal in JMESPath — and then answers
    ``null`` against real data, which an aggregate turns into a type error naming a function
    rather than the mistake. Stated here because this is the docstring behind the field a
    registrant is filling in; the interface's own example carries the prefix too.
    """

    expression: str = Field(
        min_length=1,
        description=(
            "A JMESPath expression over {\"data\": …} — start it at 'data', as in "
            "'max(data.hourly.temperature_2m)'."
        ),
    )
    max_output_bytes: int = Field(default=262_144, gt=0)

    @field_validator("expression")
    @classmethod
    def must_compile(cls, value: str) -> str:
        """Compiled at registration, and that timing is the point (§7.3.3).

        Left to the first execution, a typo in an expression surfaces as a tool error in
        the middle of an agent run — minutes after the form that caused it, and with no
        route back to the person who typed it. ``ValueError`` because the caller is
        Pydantic, which turns it into a 422 naming the field.
        """
        try:
            jmespath.compile(value)
        # Blind on purpose: ``jmespath`` raises several unrelated types for a bad
        # expression — ``LexerError``, ``ParseError``, ``IncompleteExpressionError`` — and
        # they all mean the same thing to whoever typed it.
        except Exception as exc:
            raise ValueError(f"expression is not a valid JMESPath expression: {exc}") from exc
        return value


class McpToolConfig(BaseModel):
    server_url: str
    tool_name: str
    transport: Literal["sse"] = "sse"
    auth_header: str | None = None
    enabled_tools: list[str] = Field(default_factory=list)
    timeout_seconds: int = 30

    @field_validator("server_url")
    @classmethod
    def must_be_https(cls, value: str) -> str:
        if not value.startswith("https://"):
            raise ValueError("server_url must use https")
        return value


CONFIG_BY_KIND: dict[ToolKind, type[BaseModel]] = {
    ToolKind.HTTP: HttpToolConfig,
    ToolKind.TRANSFORM: TransformToolConfig,
    ToolKind.MCP: McpToolConfig,
}


# What the platform generates for a ``transform`` tool instead of accepting one (§4.2.3).
# The registration form has no say: the two arguments are the tool's whole calling
# convention, and a schema chosen by the registrant could only disagree with the executor.
#
# ``data`` declares no type on purpose — it carries whatever the previous step returned,
# which is as often a list as an object — and ``graph.tools._build_model`` reads a missing
# type as "anything" rather than falling back to ``str``. The fallback is for types it does
# not recognise, which is a different situation and stays as it was.
TRANSFORM_INPUT_SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {
        "source_step": {
            "type": "integer",
            "description": (
                # "the step where I called it" is the reading that produced three failed
                # calls in one live run — a call and its result are two steps, and the
                # ordinal that works is the result's. Said here because this is the text the
                # model reads while choosing the number.
                "Ordinal of the tool_result step holding the data to transform — the step "
                "*after* the call that produced it, not the call itself. Prefer this over "
                "'data': the step's contents are read directly and never pass through the "
                "conversation."
            ),
        },
        "data": {
            "description": (
                "Inline data to transform, as an alternative to 'source_step'. "
                "Exactly one of the two must be given."
            )
        },
    },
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


# Names the platform builds a tool under, and which a registered tool may therefore not take.
#
# ``search_knowledge_base`` is assembled per run from the agent's bases and never stored
# (§4.2). A stored tool under the same name would be bound alongside it — two tools, one name,
# and a call that resolves to whichever the library reached first. Refused here, at
# registration, where the operator can still rename it.
RESERVED_TOOL_NAMES = frozenset({"search_knowledge_base", "record_contact_memory"})

# The other synthetic name, and a family rather than one entry: every subagent a coordinator
# holds becomes ``delegate_to_<alias>`` (§3.5.4). A stored tool taking one of those names would
# be bound alongside the synthetic one — two tools, one name, and the call resolves to whichever
# the library reached first.
DELEGATE_TOOL_PREFIX = "delegate_to_"

#: The ceiling on subagents per coordinator (§7).
#:
#: Not configurable, and next to ``MEMORY_MAX_CHARS`` rather than in ``Settings`` for the same
#: reason: above five, the delegation descriptions dominate the prompt and the quality of the
#: model's choice degrades. That is a failure with no symptom in a log, so a knob to raise it
#: would be an invitation to raise it without reading why it is here.
MAX_SUBAGENTS = 5

#: How deep delegation goes (§4.3). One: subagents do not delegate.
#:
#: Without the limit the expansion of context and cost is combinatorial and unpredictable (P4),
#: and a coordinator two levels deep is a bill nobody modelled.
MAX_DELEGATION_DEPTH = 1


class Tool(BaseModel):
    id: str
    kind: ToolKind
    name: str = Field(pattern=r"^[a-z0-9_]{1,64}$")
    description: str
    input_schema: dict[str, Any]
    config: dict[str, Any]
    enabled: bool = True

    @field_validator("name")
    @classmethod
    def name_must_not_be_reserved(cls, value: str) -> str:
        if value in RESERVED_TOOL_NAMES:
            raise ValueError(f"the name {value} is reserved by the platform")
        # A prefix as well as a word, because delegation names are a family: every subagent a
        # coordinator holds becomes ``delegate_to_<alias>`` and is bound beside the registered
        # tools (§3.5.4). ``startswith`` rather than ``in``, so ``delegate`` and
        # ``run_delegate_to_x`` stay legal — they collide with nothing.
        if value.startswith(DELEGATE_TOOL_PREFIX):
            raise ValueError(
                f"names beginning with {DELEGATE_TOOL_PREFIX} are reserved by the platform: "
                "they are how a coordinator's subagents are offered to a model"
            )
        return value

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


# The ceiling on a stored memory summary, in characters (§5.3).
#
# Instructed in the summariser's prompt *and* enforced on the write, because a model asked for
# 2000 characters is asked, not bound. It is the one block of an agent's prompt that grows on
# its own: unbounded, a summary that crept upward would be paid for on every call of every run
# for ever, and the only symptom is a bill.
MEMORY_MAX_CHARS = 2000


class KnowledgeBaseRef(BaseModel):
    """A base as an agent holds it: enough to search it and to describe it to the model.

    ``description`` carries the same weight as a tool's — the platform puts it in front of the
    model verbatim, and it is the text that decides whether the agent searches at all.

    The three embedding fields travel together because they are one fact. The model decides
    the vector space, and the dimension decides the *table*; carrying only the dimension would
    let two bases on different models look interchangeable because they are both 384 wide.
    """

    id: str
    name: str
    description: str
    embedding_provider: str
    embedding_model: str
    embedding_dim: int


class Hit(BaseModel):
    """One passage a search returned, in the shape §4.6 stores it in.

    ``document`` is the filename rather than an id, because the point of carrying it is that
    the agent can cite its source — an id cites nothing a reader can open.

    ``excerpt`` is the whole chunk, not a window around the match. A chunk is already sized to
    what the embedding model could read (§5.4.1), and trimming it further would hand the model
    a fragment of the passage its own score was computed from.

    ``source_run_id`` is the identifier of the execution that originated this document, if it
    was promoted by an operator from a run.
    """

    document: str
    score: float
    excerpt: str
    source_run_id: str | None = None


class MixedEmbeddingModelsError(ValueError):
    """Bases on more than one embedding model were asked to be searched together."""


def one_embedding(bases: Sequence[KnowledgeBaseRef]) -> tuple[str, str, int] | None:
    """The provider, model and dimension shared by every base — or a refusal.

    §4.5's constraint, in the one place both the association and the search consult. Nothing
    fails when it is broken: each base answers, every score is between 0 and 1, and the list
    comes back confidently ordered. But cosine distances from two different models are not
    comparable quantities, so the order across the two bases means nothing, and what the
    operator sees is an agent quoting the wrong document for no visible reason.

    ``None`` for an agent with no base — not an error, just nothing to resolve.

    Compared by provider *and* model: a hosted model and a local one may share a name, and
    will not share a vector space.
    """
    if not bases:
        return None

    spaces = {(base.embedding_provider, base.embedding_model) for base in bases}
    if len(spaces) > 1:
        described = ", ".join(
            f"{base.name} ({base.embedding_provider}/{base.embedding_model})" for base in bases
        )
        raise MixedEmbeddingModelsError(
            "every knowledge base attached to an agent must use the same embedding model, "
            f"because scores from different models are not comparable: {described}"
        )

    first = bases[0]
    return first.embedding_provider, first.embedding_model, first.embedding_dim


class Agent(BaseModel):
    id: str
    workspace_id: uuid.UUID = Field(default_factory=lambda: DEFAULT_WORKSPACE_ID)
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
    model: str = "gemini-3.5-flash"
    provider_params: dict[str, Any] = Field(default_factory=dict)
    max_iterations: int = 15
    # ``archived`` belongs here for the same reason the two before it do: this is what the
    # executor reads to decide whether a run happens. Phase 4 added the status to the column,
    # to the API schema and to every refusal gate, but not to this line — and ``to_agent``
    # passes the column straight in, so an archived row could not be translated at all. A run
    # already queued when somebody archived the agent then failed with a Pydantic error
    # instead of ``agent_archived``, and ``refusal_for`` — written precisely to tell the two
    # refusals apart — was unreachable from the worker.
    #
    # Spelt out rather than referring to ``AGENT_ACTIVE`` and its siblings: those are defined
    # below this class, and a ``Literal`` is evaluated where it is written.
    status: Literal["active", "paused", "archived"] = "active"
    paused_reason: str | None = None
    tools: list[Tool] = Field(default_factory=list)
    # The bases this agent may search. Empty is the ordinary case, and it is what decides
    # whether ``search_knowledge_base`` is offered to the model at all (D8) — an agent with no
    # base is not given a tool that can only answer "nothing found".
    knowledge_bases: list[KnowledgeBaseRef] = Field(default_factory=list)
    # What this agent has learned across runs (§5.3). ``memory_enabled`` gates both halves —
    # writing a new summary and reading the stored one — because a switch that only stopped
    # the writes would leave the last summary in front of the model for ever.
    memory_enabled: bool = True
    memory_summary: str | None = None
    # How many runs the stored summary was built from. It is the optimistic lock: the task
    # that writes the next summary names the number it read, so two summarisers finishing at
    # once cannot overwrite each other's work with a version that never saw it.
    memory_summary_runs: int = 0
    # The agents this one may hand work to (§3.5.4). Empty is the ordinary case, and it is
    # what decides whether any ``delegate_to_*`` tool is built at all — an agent with no
    # subagent is not offered a delegation tool it has nowhere to send.
    #
    # Depth is 1, so every agent nested in here has an empty list of its own. That is enforced
    # at registration, where an operator can still fix it, and asserted again when the graph is
    # built — a row written before the rule existed would otherwise be a combinatorial cost
    # nobody asked for.
    subagents: list[Subagent] = Field(default_factory=list)

    def system_prompt(self) -> str:
        """The system message, assembled in the order §4.3.1 fixes.

        The order is a cost decision rather than a presentational one. Blocks 1–3 change only
        when somebody edits the agent, so they are a stable prefix a provider can cache;
        block 4 changes after every successful run. Putting the memory anywhere but last
        invalidates that prefix on every execution — and nothing reports it, because the runs
        still work and only the cache-read counter falls to zero.
        """
        blocks = [self.objective]
        if self.guidance:
            blocks.append(self.guidance)
        if self.knowledge_bases:
            listed = "\n".join(
                f"- {base.name}: {base.description}" for base in self.knowledge_bases
            )
            blocks.append(
                "You can search the following collections of documents with "
                f"search_knowledge_base:\n{listed}"
            )
        if self.memory_enabled and self.memory_summary:
            # Capped on the way in as well as on the way out. The write truncates, but this
            # is the block that is paid for on every call of every run, so a row written by
            # anything other than the summariser is bounded here too.
            blocks.append(
                "What you have learned from earlier runs:\n"
                f"{self.memory_summary[:MEMORY_MAX_CHARS]}"
            )
        return "\n\n".join(blocks)


class Subagent(BaseModel):
    """One agent a coordinator may hand a task to, and the two words it is chosen by (§3.5.4).

    **The whole agent, not a reference.** The runtime runs the subagent's own graph inside the
    coordinator's run — it needs the provider, the model and the tools — and an id here would
    send the executor back to the database from inside a tool call, on a session that belongs
    to somebody else.

    **The alias is a tool name.** It is concatenated into ``delegate_to_<alias>`` and handed to
    a provider, so it is constrained to what a tool name may contain rather than to what reads
    nicely: a space or a capital there is a call the vendor refuses, discovered inside a run
    instead of at registration.

    **The hint is a description, and it carries the same weight.** It is the only text the
    model reads when deciding whether to delegate, exactly as a tool's ``description`` is the
    only text it reads when deciding whether to call one. A vague hint is a subagent that is
    never used, or one that is used for everything, and neither failure looks like anything.
    """

    alias: str = Field(pattern=r"^[a-z0-9_]{1,32}$")
    task_hint: str = Field(min_length=1)
    agent: Agent


# ``Agent`` names ``Subagent`` in a field and ``Subagent`` names ``Agent`` back. Postponed
# annotations let both be written; this is what resolves them, and without it the first
# ``Agent(...)`` raises about an undefined type rather than about anything a caller did.
Agent.model_rebuild()


class DocumentStatus(StrEnum):
    """How far a document's ingestion got (§5.4.1).

    The same four values the ``ck_documents_status`` constraint admits, named here because
    three layers read them — the worker that advances them, the route that reports them, and
    the screen that colours them — and a literal spelled in three places is one typo away
    from a status nothing matches and nothing complains about.
    """

    PENDING = "pending"
    PROCESSING = "processing"
    READY = "ready"
    FAILED = "failed"


class RunStatus(StrEnum):
    PENDING = "pending"
    RUNNING = "running"
    SUCCEEDED = "succeeded"
    FAILED = "failed"
    EXHAUSTED = "exhausted"
    CANCELLED = "cancelled"


# Why a run did not happen, or ended the moment it started, because the agent is not active.
#
# One constant rather than the literal it used to be in three places — the route that refuses
# a manual run, the executor that refuses a delivered one, and the trigger firing service.
# All three are the same refusal seen from different sides, and an operator reading a
# rejected webhook and an operator reading a failed run have to be reading the same word or
# neither of them can search for it. It lives here because the domain is the only package all
# three already import.
AGENT_PAUSED = "agent_paused"

# The status an agent is put into instead of being deleted, and the refusal that names it.
#
# ``runs.agent_id`` is ``ON DELETE CASCADE``, so deleting an agent takes its whole history of
# runs, steps and cost with it — and the agent somebody wants gone is usually the one that
# misbehaved, whose record is the part worth keeping. Archiving removes it from every list
# that offers an agent to use, refuses every run, and keeps the history addressable.
#
# The refusal is worded apart from ``AGENT_PAUSED`` because the repairs are: a paused agent
# is resumed, an archived one is a decision somebody made about a thing they finished with.
# Reading ``agent_paused`` on a run refused by an archived agent would send an operator to
# look for a pause that is not there.
#: Why an agent was paused when the month's ceiling did the pausing (§5.5).
#:
#: A distinct reason rather than a sentence, because two readers act on it: the interface
#: offers "resume" differently for a cost pause — resuming one is a decision about money and
#: about *this* month, and it records an override so the next run does not undo it — and an
#: operator reading a log wants one word to search for.
MONTHLY_COST_CAP = "monthly_cost_cap"

AGENT_ARCHIVED = "archived"
AGENT_ARCHIVED_REFUSAL = "agent_archived"

AGENT_ACTIVE = "active"


def refusal_for(status: str) -> str:
    """Why a run will not happen, given the agent's status.

    Every gate in the system asks ``!= "active"`` rather than ``== "paused"`` — the route
    that refuses a manual run, the executor that refuses a delivered one, the trigger firing
    service — each with a comment saying it was written that way for the day a third status
    arrived. This is that day, and this function is what those gates say afterwards: the
    check stays the same, and only the recorded word follows the status.
    """
    return AGENT_ARCHIVED_REFUSAL if status == AGENT_ARCHIVED else AGENT_PAUSED


# Why a run that was running has been ended by somebody other than the worker that owned it:
# that worker is gone. Written by the tick's sweep and by nothing else — a live worker always
# records its own outcome, so this word appearing at all means a process died mid-run.
WORKER_LOST = "worker_lost"

# Why a run ended without an answer: it was still going when ``RUN_SOFT_TIME_LIMIT`` expired.
# The design names this code (§5.6); until Phase 2 nothing could write it, because the
# exception that means it derives from ``Exception`` and the executor's broad handler caught
# it first and recorded the type name instead.
SOFT_TIME_LIMIT_EXCEEDED = "soft_time_limit_exceeded"


class TriggerType(StrEnum):
    CRON = "cron"
    WEBHOOK = "webhook"
    MANUAL = "manual"
    AGENT_COMPLETION = "agent_completion"


# 32 bytes of entropy, as the spec requires (§4.4). ``token_urlsafe`` returns roughly 4/3
# characters per byte, so the string is 43 characters — the length assertion in the tests is
# against that, not against the byte count.
WEBHOOK_TOKEN_BYTES = 32


def new_webhook_token() -> str:
    """A fresh webhook token.

    ``secrets`` rather than ``random``: this string *is* the authentication on a public
    endpoint, so a predictable one is an open endpoint. It is generated here and never
    accepted from a client — a user-chosen token would be a user-chosen password on a URL
    that travels through every proxy and access log between the sender and this process.
    """
    return secrets.token_urlsafe(WEBHOOK_TOKEN_BYTES)


def validate_cron_expression(value: str) -> str:
    """Reject an expression ``croniter`` cannot iterate.

    A cron expression is written wrong quietly and often, and the failure otherwise surfaces
    as a schedule that simply never fires — which looks identical to a schedule nobody
    enabled. ``ValueError`` because the caller is Pydantic, which turns it into a 422 naming
    the field and lets anything else out as a 500.
    """
    if not croniter.is_valid(value):
        raise ValueError(f"cron_expression is not a valid cron expression: {value}")
    return value


def validate_timezone(value: str) -> str:
    """Reject a zone that is not in the IANA database this machine carries.

    ``ZoneInfo`` raises ``ZoneInfoNotFoundError``, which derives from ``KeyError`` and not
    from ``ValueError`` — so without this conversion a typo in a form field would arrive as
    a 500 rather than as a message pointing at the field.
    """
    try:
        ZoneInfo(value)
    # Blind on purpose: ``ZoneInfoNotFoundError`` for an unknown key, ``ValueError`` for a
    # key with a path separator in it, and ``TypeError`` for a non-string all mean the same
    # thing to the operator — this is not a time zone.
    except Exception as exc:
        raise ValueError(f"timezone is not an IANA time zone: {value}") from exc
    return value


class Trigger(BaseModel):
    """What starts a run without anyone clicking.

    The type decides which of the optional fields are mandatory, and the rules below are the
    readable half of a pair: the migration states the same conditions as ``CHECK``
    constraints, which is the half that holds against a writer that never passes through
    this model. Neither is redundant — the database cannot produce a sentence, and this
    cannot constrain a direct ``INSERT``.

    ``croniter`` and ``ZoneInfo`` are imported here despite this package's rule against
    infrastructure imports (P2). Both are pure calculation over values with no I/O, no
    process state and no framework behind them; what P2 keeps out is Celery and LangGraph,
    whose presence would make a domain object impossible to construct without a broker or a
    graph runtime. Whether an expression is a schedule at all is a fact about the trigger,
    not about the deployment — the time arithmetic that *uses* it lives in
    ``services.trigger_scheduler``.
    """

    id: str
    name: str = Field(min_length=1)
    type: TriggerType
    agent_id: str
    # Mandatory for every type, including ``manual``: a trigger that starts a run has to say
    # what the run's input is, and "the empty string" is not an answer a model can act on.
    input_template: str = Field(min_length=1)

    cron_expression: str | None = None
    timezone: str | None = None
    webhook_token: str | None = None

    source_agent_id: str | None = None
    on_status: list[RunStatus] = Field(default_factory=lambda: [RunStatus.SUCCEEDED])

    enabled: bool = True
    next_run_at: datetime | None = None
    last_run_at: datetime | None = None

    @field_validator("on_status")
    @classmethod
    def must_fire_on_something(cls, value: list[RunStatus]) -> list[RunStatus]:
        """An empty list is refused rather than stored.

        A trigger that can never fire is almost always a mistake, and it is far cheaper to
        refuse it at registration than to investigate afterwards why a pipeline stops at its
        second link.
        """
        if not value:
            raise ValueError("on_status must name at least one status")
        return value

    @model_validator(mode="after")
    def check_fields_required_by_type(self) -> Trigger:
        if self.type is TriggerType.CRON:
            if not self.cron_expression:
                raise ValueError("cron_expression is required for type=cron")
            if not self.timezone:
                raise ValueError("timezone is required for type=cron")
            validate_cron_expression(self.cron_expression)
            validate_timezone(self.timezone)
        elif self.type is TriggerType.WEBHOOK:
            if not self.webhook_token:
                raise ValueError("webhook_token is required for type=webhook")
        elif self.type is TriggerType.AGENT_COMPLETION and not self.source_agent_id:
            raise ValueError("source_agent_id is required for type=agent_completion")
        return self


class RunFeedbackRating(StrEnum):
    POSITIVE = "positive"
    NEGATIVE = "negative"


class RunFeedback(BaseModel):
    """Evaluation and correction of an agent run recorded by a human operator."""

    id: uuid.UUID
    workspace_id: uuid.UUID
    run_id: uuid.UUID
    rating: RunFeedbackRating
    corrected_output: str | None = None
    operator_notes: str | None = None
    created_at: datetime
    updated_at: datetime


class ArchitectMessageRole(StrEnum):
    """Who spoke in a Solution Architect session — narrower than ``MessageRole``.

    A session has exactly two speakers: the developer describing what they want, and the
    architect proposing a topology. Neither an ``operator`` handover nor a ``system``
    notice happens here (§ADR-0002) — this is a design conversation, not a customer
    channel — so the vocabulary is not borrowed from ``MessageRole``.
    """

    USER = "user"
    ASSISTANT = "assistant"


class ArchitectMessage(BaseModel):
    """One turn of a Solution Architect conversation, as stored in ``messages`` (JSONB).

    Kept as a plain list of these on the session rather than a table of its own: the
    history is read and written as a whole on every turn — the chat endpoint appends one
    turn and rewrites the array — and there is no query that needs a single message by id.
    """

    role: ArchitectMessageRole
    content: str


class ArchitectSession(BaseModel):
    """A design-time conversation with the Solution Architect and its live Blueprint draft.

    ``user_id`` is nullable (unlike every other workspace-scoped model here): a session
    started before authentication was wired, or by a script, still has to be readable by an
    operator with access to the workspace — a hard requirement on the author would make the
    whole session unreachable the moment the row was orphaned.

    ``draft_yaml`` is nullable and starts empty. The architect's product is a living draft
    (§ADR-0002): a session may exist as pure conversation before the model has proposed
    anything a client could parse as YAML.
    """

    id: uuid.UUID
    workspace_id: uuid.UUID
    user_id: uuid.UUID | None = None
    title: str = Field(min_length=1, max_length=200)
    messages: list[ArchitectMessage] = Field(default_factory=list)
    draft_yaml: str | None = None
    created_at: datetime
    updated_at: datetime

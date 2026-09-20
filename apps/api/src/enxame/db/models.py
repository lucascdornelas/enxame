from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from typing import Any

from pgvector.sqlalchemy import Vector
from sqlalchemy import (
    BigInteger,
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    Numeric,
    String,
    Text,
    UniqueConstraint,
    func,
    text,
)
from sqlalchemy.dialects.postgresql import ARRAY, JSONB, UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from enxame.db.base import Base
from enxame.domain.models import DEFAULT_WORKSPACE_ID


def _uuid() -> uuid.UUID:
    return uuid.uuid4()


class WorkspaceRow(Base):
    __tablename__ = "workspaces"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    slug: Mapped[str] = mapped_column(String(64), nullable=False, unique=True, index=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    status: Mapped[str] = mapped_column(String(32), nullable=False, default="active")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ToolRow(Base):
    __tablename__ = "tools"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_tools_workspace_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    kind: Mapped[str] = mapped_column(String(32), nullable=False)
    name: Mapped[str] = mapped_column(String(64), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False)
    input_schema: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    config: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class AgentRow(Base):
    __tablename__ = "agents"
    __table_args__ = (UniqueConstraint("workspace_id", "name", name="uq_agents_workspace_name"),)

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    objective: Mapped[str] = mapped_column(Text, nullable=False)
    guidance: Mapped[str | None] = mapped_column(Text)
    # Python-side defaults, so this needs no migration and rewrites no stored row: they only
    # apply to an INSERT that names neither column, which the API never issues. Moved with
    # the others so a direct writer — a fixture, a script — does not silently create agents
    # on a provider the deployment stopped defaulting to.
    provider: Mapped[str] = mapped_column(String(32), nullable=False, default="google")
    model: Mapped[str] = mapped_column(String(64), nullable=False, default="gemini-3.5-flash")
    provider_params: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    max_iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=15)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    paused_reason: Mapped[str | None] = mapped_column(Text)
    # §5.3. ``memory_summary_runs`` is the optimistic lock rather than a statistic: the
    # summariser writes conditionally on the value it read, so two that overlap cannot
    # overwrite each other with a version that never saw the other's work.
    memory_enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    memory_summary: Mapped[str | None] = mapped_column(Text)
    memory_summary_runs: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    memory_updated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    # §5.5. ``NULL`` is "no ceiling" and is the default; zero is a ceiling of zero, which is a
    # different and legitimate thing. ``Numeric`` rather than a float for the reason
    # ``runs.cost_cents`` is: this value is compared against a sum of exact figures, and a
    # binary approximation would drift from it by an amount that grows with the month.
    monthly_cap_cents: Mapped[Decimal | None] = mapped_column(Numeric(12, 4))
    # ``YYYY-MM``, both of them. The first keeps the 80% warning to once a month; the second
    # records that an operator saw the excess and resumed anyway, which is what stops the
    # next run repausing the agent — see ``domain.governance``.
    cap_warned_month: Mapped[str | None] = mapped_column(String(7))
    cap_override_month: Mapped[str | None] = mapped_column(String(7))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    tools: Mapped[list[ToolRow]] = relationship(secondary="agent_tools", lazy="selectin")
    # ``selectin`` like the tools, and for the same reason: the run executor loads an agent
    # outside a request and then builds a graph from it, so a lazy load would fire against a
    # session that is already closed — and ``MissingGreenlet`` from inside a worker names
    # nothing that leads back to here. Phase 2 already paid for that lesson once.
    knowledge_bases: Mapped[list[KnowledgeBaseRow]] = relationship(
        secondary="agent_knowledge_bases", lazy="selectin"
    )
    # Not ``secondary``, unlike the two above: the link row carries the alias and the task
    # hint, which are the two things the coordinator's prompt is built from. A secondary
    # relationship would hand back the agents and throw away what the model reads to choose
    # between them.
    #
    # ``foreign_keys`` because both columns of that table point at this one, and SQLAlchemy
    # cannot guess which side a coordinator is on.
    # ``selectin`` reaches the link rows, and **not** the agents they name: this relationship
    # is self-referential through the link table — ``AgentRow`` → ``AgentSubagentRow`` →
    # ``AgentRow`` — and an eager loader stops at the first level of a cycle rather than
    # recursing for ever. The far side is loaded explicitly by ``AGENT_LOAD`` in
    # ``db.repositories``, which is where a reader will be looking when it is missing.
    subagents: Mapped[list[AgentSubagentRow]] = relationship(
        foreign_keys="AgentSubagentRow.coordinator_id",
        lazy="selectin",
        cascade="all, delete-orphan",
    )


class AgentToolRow(Base):
    __tablename__ = "agent_tools"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True
    )
    tool_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("tools.id", ondelete="RESTRICT"), primary_key=True
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )


class AgentSubagentRow(Base):
    """One agent a coordinator may delegate to, and the words the model chooses it by (§4.3).

    A row of its own rather than a bare link table, because ``alias`` and ``task_hint`` are the
    delegation: the alias becomes the tool name the model calls (``delegate_to_<alias>``) and
    the hint becomes its description. They do for a subagent what ``name`` and ``description``
    do for a registered tool.

    The asymmetric foreign keys are the point, and ``0006_subagents`` argues them at length:
    a coordinator takes its configuration with it, and an agent that somebody delegates *to*
    cannot be deleted out from under them.
    """

    __tablename__ = "agent_subagents"

    coordinator_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True
    )
    subagent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="RESTRICT"), primary_key=True
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    alias: Mapped[str] = mapped_column(Text, nullable=False)
    task_hint: Mapped[str] = mapped_column(Text, nullable=False)

    # The agent on the far side, eagerly, because the runtime needs the whole of it to run the
    # sub-graph — its provider, its model, its tools. ``selectin`` for the reason every other
    # relationship on ``AgentRow`` uses it: the executor loads an agent outside a request.
    subagent: Mapped[AgentRow] = relationship(foreign_keys=[subagent_id], lazy="selectin")


class TriggerRow(Base):
    """A trigger, with the conditional columns its type decides (spec §4.4).

    The type is stored as text with a ``CHECK`` rather than as a PostgreSQL ``ENUM``, and so
    is ``on_status``, which the spec writes as ``run_status[]``. The reason is the table next
    door: Phase 1 stored ``runs.status`` as a plain string, so introducing an enum type here
    would leave the same vocabulary spelled two ways in one schema — and every status added
    later would need an ``ALTER TYPE`` in a migration that also has to touch the text column.
    The constraint gives the same guarantee at the same place.
    """

    __tablename__ = "triggers"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    cron_expression: Mapped[str | None] = mapped_column(Text)
    timezone: Mapped[str | None] = mapped_column(Text)
    webhook_token: Mapped[str | None] = mapped_column(Text, unique=True)
    # ``CASCADE`` here, unlike the run columns below: this is configuration, not history.
    # A trigger whose source agent is gone can never fire again, so keeping the row would
    # only leave a dead entry in the operator's list.
    source_agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE")
    )
    on_status: Mapped[list[str] | None] = mapped_column(ARRAY(Text))
    input_template: Mapped[str] = mapped_column(Text, nullable=False)
    enabled: Mapped[bool] = mapped_column(Boolean, nullable=False, default=True)
    next_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    last_run_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index(
            "idx_triggers_due",
            "next_run_at",
            postgresql_where=text("type = 'cron' AND enabled"),
        ),
    )


class ChannelRow(Base):
    """A communication channel configuration bound to a workspace."""

    __tablename__ = "channels"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
    )
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    mode: Mapped[str] = mapped_column(String(32), nullable=False, default="autonomous")
    agent_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="SET NULL")
    )
    credentials: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="active")
    is_sandbox: Mapped[bool] = mapped_column(
        Boolean, nullable=False, default=False, server_default=text("false")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("ix_channels_workspace_type", "workspace_id", "type"),
        Index("ix_channels_workspace_id", "workspace_id", "id"),
    )


class ThreadRow(Base):
    """A persistent conversation session with an external contact in a channel.

    ``workspace_id`` is carried here as well as on ``channels`` rather than joined for: every
    tenant-scoped query in the platform filters on it directly, and a thread that has to reach
    through its channel to prove which tenant it belongs to is one join away from an isolation
    bug on the day somebody forgets it.
    """

    __tablename__ = "threads"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    # No index of its own: ``uq_threads_channel_contact`` leads with ``channel_id``, and
    # PostgreSQL serves a lookup on a composite index's leading column from that index. A
    # second B-tree would be written on every inbound turn and read by nothing.
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("channels.id", ondelete="CASCADE"),
        nullable=False,
    )
    external_contact_id: Mapped[str] = mapped_column(String(128), nullable=False, index=True)
    contact_metadata: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False, default=dict)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="open")
    assigned_to: Mapped[str] = mapped_column(String(16), nullable=False, default="agent")
    last_message_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now()
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    # No index on ``workspace_id`` alone here: ``index=True`` on the column already declares
    # ``ix_threads_workspace_id``, and repeating the name in ``__table_args__`` builds two
    # ``Index`` objects that collide the moment anything emits DDL from the metadata.
    __table_args__ = (
        UniqueConstraint("channel_id", "external_contact_id", name="uq_threads_channel_contact"),
    )


class ThreadMessageRow(Base):
    """An individual inbound or outbound message within a thread.

    ``run_id`` is ``SET NULL`` where ``thread_id`` and ``channel_id`` are ``CASCADE``, and the
    asymmetry is the point: deleting a channel deletes the conversations that only existed
    inside it, but deleting a run must not delete what the contact said — the message is the
    record of the conversation and the run is only what the platform did about it.
    """

    __tablename__ = "thread_messages"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    # Covered by ``ix_thread_messages_thread_created``, which leads with this column.
    thread_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("threads.id", ondelete="CASCADE"), nullable=False
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    # Covered by ``uq_thread_messages_channel_message``, which leads with this column — and
    # that constraint is the deduplication key, so it is on the hottest write path there is.
    channel_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("channels.id", ondelete="CASCADE"),
        nullable=False,
    )
    direction: Mapped[str] = mapped_column(String(16), nullable=False)
    external_message_id: Mapped[str] = mapped_column(String(256), nullable=False)
    role: Mapped[str] = mapped_column(String(32), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    media_urls: Mapped[list[str]] = mapped_column(ARRAY(Text), nullable=False, default=list)
    run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL")
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        UniqueConstraint(
            "channel_id", "external_message_id", name="uq_thread_messages_channel_message"
        ),
        Index("ix_thread_messages_thread_created", "thread_id", "created_at"),
    )


class ContactMemoryRow(Base):
    """A retained fact or preference about an external contact within a workspace."""

    __tablename__ = "contact_memories"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
    )
    external_contact_id: Mapped[str] = mapped_column(String(128), nullable=False)
    channel_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("channels.id", ondelete="SET NULL"), nullable=True
    )
    fact: Mapped[str] = mapped_column(Text, nullable=False)
    category: Mapped[str] = mapped_column(String(32), nullable=False)
    source_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        Index("ix_contact_memories_workspace_contact", "workspace_id", "external_contact_id"),
    )


class RunRow(Base):
    __tablename__ = "runs"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), nullable=False
    )
    # ``SET NULL`` and never ``CASCADE``, on this column and on ``parent_run_id`` below.
    # Deleting a trigger must not delete the record of what it already did, and deleting a
    # run must not take the links below it with it — the history is the only account of a
    # pipeline that misbehaved, and it is wanted most precisely when someone is deleting
    # things to make the misbehaviour stop.
    trigger_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("triggers.id", ondelete="SET NULL")
    )
    # What makes a redelivered webhook, or a redelivered chaining task, produce one run
    # instead of two. The uniqueness is on ``(trigger_id, idempotency_key)`` and is enforced
    # by a partial index in the migration, so a run with no key — every manual one — is
    # exempt rather than colliding with every other keyless run.
    idempotency_key: Mapped[str | None] = mapped_column(Text)
    parent_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL")
    )
    chain_depth: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    input: Mapped[str] = mapped_column(Text, nullable=False)
    output: Mapped[str | None] = mapped_column(Text)
    error: Mapped[str | None] = mapped_column(Text)
    iterations: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    input_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    output_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cache_read_tokens: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    cost_cents: Mapped[float] = mapped_column(Numeric(12, 4), nullable=False, default=0)
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    promoted_to_knowledge_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (
        Index("idx_runs_agent_created", "agent_id", "created_at"),
        Index(
            "idx_runs_idempotency",
            "trigger_id",
            "idempotency_key",
            unique=True,
            postgresql_where=text("idempotency_key IS NOT NULL"),
        ),
    )


class KnowledgeBaseRow(Base):
    """A collection of documents an agent may search (spec §4.5).

    The embedding model is **per base**, not per deployment, so a private base on a local
    model can sit beside a higher-precision one on a hosted provider. The cost of that is the
    dimension: pgvector needs a fixed one per column to build an index, which is why the
    chunks live in one table per dimension and why ``embedding_dim`` is stored here — it is
    what a reader resolves the table from.
    """

    __tablename__ = "knowledge_bases"
    __table_args__ = (
        UniqueConstraint("workspace_id", "name", name="uq_knowledge_bases_workspace_name"),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    name: Mapped[str] = mapped_column(Text, nullable=False)
    # Read by the agent when deciding whether to search, so it carries the same weight as a
    # tool's description — the platform puts it in front of the model verbatim.
    description: Mapped[str] = mapped_column(Text, nullable=False)
    embedding_provider: Mapped[str] = mapped_column(String(32), nullable=False)
    embedding_model: Mapped[str] = mapped_column(String(128), nullable=False)
    embedding_dim: Mapped[int] = mapped_column(Integer, nullable=False)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


class AgentKnowledgeBaseRow(Base):
    """Which bases an agent may search.

    ``RESTRICT`` on the base, like ``agent_tools`` does on the tool: deleting a base an agent
    still lists would strip a capability from it silently, and the agent would go on
    describing a search it can no longer perform.
    """

    __tablename__ = "agent_knowledge_bases"

    agent_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("agents.id", ondelete="CASCADE"), primary_key=True
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="RESTRICT"),
        primary_key=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )


class DocumentRow(Base):
    """One uploaded file and how far its ingestion got.

    ``status`` is what makes ingestion observable. Without it a PDF that failed extraction is
    indistinguishable from one still processing, and the base answers an empty search with no
    explanation — which reads as the base being wrong rather than the file.
    """

    __tablename__ = "documents"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    knowledge_base_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("knowledge_bases.id", ondelete="CASCADE"),
        nullable=False,
    )
    filename: Mapped[str] = mapped_column(Text, nullable=False)
    content_type: Mapped[str] = mapped_column(Text, nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    storage_path: Mapped[str] = mapped_column(Text, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="pending")
    error: Mapped[str | None] = mapped_column(Text)
    chunk_count: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    source_run_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="SET NULL"), nullable=True, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())


# The dimensions this deployment can store, and therefore the tables that exist.
#
# One table per dimension because pgvector fixes the dimension on the column: an HNSW index
# cannot be built over a column whose width varies, and the index is the whole reason to use
# pgvector rather than a float array. 768 has no embedding model behind it in this phase and
# is created anyway — the three are generated from one template, so the third is free, and
# the alternative is a migration every time a model of a new width is added.
EMBEDDING_DIMS = (384, 768, 1536)


def _chunk_model(dim: int) -> type[Base]:
    """Build the ORM class for ``chunks_<dim>``.

    Generated rather than written three times, for the reason the migration generates the
    tables: they differ in exactly one number, and three hand-written copies are three places
    for a later column to be added to two of them.
    """
    return type(
        f"Chunk{dim}Row",
        (Base,),
        {
            "__tablename__": f"chunks_{dim}",
            "id": mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid),
            "workspace_id": mapped_column(
                UUID(as_uuid=True),
                ForeignKey("workspaces.id", ondelete="CASCADE"),
                nullable=False,
                default=lambda: DEFAULT_WORKSPACE_ID,
                index=True,
            ),
            "document_id": mapped_column(
                UUID(as_uuid=True),
                ForeignKey("documents.id", ondelete="CASCADE"),
                nullable=False,
            ),
            "ordinal": mapped_column(Integer, nullable=False),
            "content": mapped_column(Text, nullable=False),
            "token_count": mapped_column(Integer, nullable=False),
            "embedding": mapped_column(Vector(dim), nullable=False),
            "created_at": mapped_column(DateTime(timezone=True), server_default=func.now()),
            "__table_args__": (
                UniqueConstraint("document_id", "ordinal", name=f"uq_chunks_{dim}_ordinal"),
            ),
        },
    )


# Keyed by dimension because that is how a reader arrives: a base stores its ``embedding_dim``
# and everything downstream resolves the table from it. The key is never taken from user
# input — §5.4.2 is explicit — it comes from a column this schema constrains.
CHUNK_ROWS: dict[int, type[Base]] = {dim: _chunk_model(dim) for dim in EMBEDDING_DIMS}


class RunStepRow(Base):
    __tablename__ = "run_steps"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("runs.id", ondelete="CASCADE"), nullable=False
    )
    parent_step_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("run_steps.id", ondelete="CASCADE")
    )
    ordinal: Mapped[int] = mapped_column(Integer, nullable=False)
    iteration: Mapped[int] = mapped_column(Integer, nullable=False)
    type: Mapped[str] = mapped_column(String(32), nullable=False)
    payload: Mapped[dict[str, Any]] = mapped_column(JSONB, nullable=False)
    duration_ms: Mapped[int | None] = mapped_column(Integer)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())

    __table_args__ = (UniqueConstraint("run_id", "ordinal", name="uq_run_steps_ordinal"),)


class RunFeedbackRow(Base):
    """Human-in-the-loop evaluation and correction of an agent run."""

    __tablename__ = "run_feedbacks"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    run_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("runs.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    rating: Mapped[str] = mapped_column(String(16), nullable=False)
    corrected_output: Mapped[str | None] = mapped_column(Text)
    operator_notes: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )

    __table_args__ = (
        UniqueConstraint("run_id", name="uq_run_feedbacks_run_id"),
        CheckConstraint("rating IN ('positive', 'negative')", name="ck_run_feedbacks_rating"),
    )


class UserRow(Base):
    __tablename__ = "users"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    email: Mapped[str] = mapped_column(String(255), nullable=False, unique=True, index=True)
    hashed_password: Mapped[str | None] = mapped_column(String(255), nullable=True)
    name: Mapped[str | None] = mapped_column(String(128), nullable=True)
    avatar_url: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class ArchitectSessionRow(Base):
    """A design-time conversation with the Solution Architect, and its live draft (§ADR-0002).

    ``user_id`` is ``SET NULL`` rather than ``CASCADE``, unlike every other author column in
    this schema. A deleted user's runs and messages disappear because they belong to a
    conversation with a *contact*, but a Solution Architect session belongs to the
    *workspace* it was designing for — the draft Blueprint is still worth reopening after
    the person who started it leaves.

    ``messages`` carries the whole turn history as JSONB rather than a table of its own: it
    is read and rewritten as one array on every chat turn, and nothing ever queries a
    single message by id — the same shape ``AgentRow.provider_params`` takes for a
    different reason.
    """

    __tablename__ = "architect_sessions"

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        default=lambda: DEFAULT_WORKSPACE_ID,
        index=True,
    )
    user_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id", ondelete="SET NULL"), nullable=True
    )
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    messages: Mapped[list[dict[str, Any]]] = mapped_column(JSONB, nullable=False, default=list)
    draft_yaml: Mapped[str | None] = mapped_column(Text, nullable=True)
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


class WorkspaceMembershipRow(Base):
    __tablename__ = "workspace_memberships"
    __table_args__ = (
        UniqueConstraint("user_id", "workspace_id", name="uq_workspace_memberships_user_workspace"),
        CheckConstraint(
            "role IN ('admin', 'builder', 'operator', 'viewer')",
            name="ck_workspace_memberships_role",
        ),
    )

    id: Mapped[uuid.UUID] = mapped_column(UUID(as_uuid=True), primary_key=True, default=_uuid)
    user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("users.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    workspace_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True),
        ForeignKey("workspaces.id", ondelete="CASCADE"),
        nullable=False,
        index=True,
    )
    role: Mapped[str] = mapped_column(String(32), nullable=False, default="viewer")
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), server_default=func.now())
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), server_default=func.now(), onupdate=func.now()
    )


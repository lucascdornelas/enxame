"""Data access for tools, agents and runs.

A repository borrows a session; it never owns one. Nothing here commits or rolls back,
because the unit of work is the caller's: creating an agent writes to two tables and has
to land as one transaction, and a repository that committed per call could not offer that.
``flush`` appears only where the caller needs a value the database assigns — a primary
key, a generated ordinal — before the transaction ends.

``to_tool`` and ``to_agent`` are the other half of the module: the single place that
decides what a stored row *means*. Above them everything speaks ``Agent`` and ``Tool``;
below them, ``AgentRow`` and ``ToolRow``. Keeping the translation here rather than in the
routes is what lets the run executor load an agent without going through HTTP.
"""

from __future__ import annotations

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy import (
    Insert,
    Row,
    ScalarSelect,
    Update,
    delete,
    func,
    insert,
    select,
    tuple_,
    update,
)
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from enxame.db.models import (
    CHUNK_ROWS,
    AgentKnowledgeBaseRow,
    AgentRow,
    AgentSubagentRow,
    AgentToolRow,
    ArchitectSessionRow,
    ChannelRow,
    ContactMemoryRow,
    DocumentRow,
    KnowledgeBaseRow,
    RunFeedbackRow,
    RunRow,
    RunStepRow,
    ThreadMessageRow,
    ThreadRow,
    ToolRow,
    TriggerRow,
    UserRow,
    WorkspaceMembershipRow,
    WorkspaceRow,
)
from enxame.domain.events import AgentEvent
from enxame.domain.models import (
    AGENT_ARCHIVED,
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    WORKER_LOST,
    Agent,
    ArchitectMessage,
    ArchitectSession,
    Channel,
    ChannelMode,
    ChannelStatus,
    ChannelType,
    ContactMemory,
    ContactMemoryCategory,
    DocumentStatus,
    Hit,
    KnowledgeBaseRef,
    MessageDirection,
    MessageRole,
    RunFeedbackRating,
    RunStatus,
    Subagent,
    Thread,
    ThreadMessage,
    ThreadStatus,
    Tool,
    ToolKind,
    Trigger,
    TriggerType,
    User,
    Workspace,
    WorkspaceMembership,
    WorkspaceRole,
    WorkspaceStatus,
)
from enxame.domain.pricing import cost_of
from enxame.security.crypto import DEFAULT_SENSITIVE_KEYS, decrypt_dict, encrypt_dict

RUN_LIST_LIMIT = 50


def _agent_load() -> tuple[Any, ...]:
    """The one relationship an agent's own eager loaders cannot reach for it.

    ``AgentRow.subagents`` is self-referential through the link table, so the mapper's eager
    loader stops after the link rows rather than recursing into the agents they name. Left
    there, ``to_agent`` walks ``link.subagent`` and triggers a lazy load — which works inside a
    request and raises ``MissingGreenlet`` in the worker, where the executor loads an agent and
    then builds a graph from it long after the session closed. That failure names nothing that
    leads back to here, which is why this is spelled out rather than left to a default.

    **The third hop looks pointless and is not.** Depth is 1 (§4.3), so the agents on the far
    side have no subagents — but ``to_agent`` recurses into them and reads the collection to
    find that out. Unloaded, that read is the lazy load this function exists to prevent, and it
    is the one that actually fired: an empty collection still has to be *known* to be empty.
    """
    return (
        selectinload(AgentRow.subagents)
        .selectinload(AgentSubagentRow.subagent)
        .selectinload(AgentRow.subagents),
    )


@dataclass(frozen=True, slots=True)
class RunPage:
    """One page of runs, and whether another follows.

    A named pair rather than a bare tuple. Every call site reads both halves, and
    ``rows, has_more = repo.list(...)`` puts the meaning of the second one in the caller's
    variable name — where a reader has to trust it rather than check it, and where the two
    can be swapped without anything complaining.
    """

    rows: list[RunRow]
    has_more: bool


@dataclass(frozen=True, slots=True)
class ContactMemoryPage:
    """One page of contact memories, and whether another follows."""

    rows: list[ContactMemoryRow]
    has_more: bool


def to_workspace(row: WorkspaceRow) -> Workspace:
    return Workspace(
        id=row.id,
        slug=getattr(row, "slug", DEFAULT_WORKSPACE_SLUG),
        name=getattr(row, "name", "Default Workspace"),
        status=WorkspaceStatus(getattr(row, "status", WorkspaceStatus.ACTIVE)),
        created_at=getattr(row, "created_at", None) or datetime.now(UTC),
        updated_at=getattr(row, "updated_at", None) or datetime.now(UTC),
    )


class WorkspaceRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        slug: str,
        name: str,
        status: WorkspaceStatus | str = WorkspaceStatus.ACTIVE,
        workspace_id: uuid.UUID | None = None,
    ) -> Workspace:
        status_str = status.value if isinstance(status, WorkspaceStatus) else status
        row = WorkspaceRow(
            id=workspace_id or uuid.uuid4(),
            slug=slug,
            name=name,
            status=status_str,
        )
        self._session.add(row)
        await self._session.flush()
        return to_workspace(row)

    async def get(self, workspace_id: uuid.UUID) -> Workspace | None:
        row = await self._session.get(WorkspaceRow, workspace_id)
        if not isinstance(row, WorkspaceRow):
            return None
        return to_workspace(row)

    async def get_by_slug(self, slug: str) -> Workspace | None:
        stmt = select(WorkspaceRow).where(WorkspaceRow.slug == slug)
        res = await self._session.execute(stmt)
        scalars = res.scalars()
        if hasattr(scalars, "first"):
            row = scalars.first()
        elif isinstance(scalars, list) and scalars:
            row = scalars[0]
        else:
            row = None
        if not isinstance(row, WorkspaceRow):
            return None
        return to_workspace(row)

    async def list(
        self, status: WorkspaceStatus | str | None = WorkspaceStatus.ACTIVE
    ) -> list[Workspace]:
        stmt = select(WorkspaceRow)
        if status is not None:
            status_str = status.value if isinstance(status, WorkspaceStatus) else status
            stmt = stmt.where(WorkspaceRow.status == status_str)
        stmt = stmt.order_by(WorkspaceRow.created_at.asc())
        res = await self._session.execute(stmt)
        return [to_workspace(r) for r in res.scalars().all()]

    async def get_default(self) -> Workspace | None:
        ws = await self.get(DEFAULT_WORKSPACE_ID)
        if ws is not None:
            return ws
        return await self.get_by_slug(DEFAULT_WORKSPACE_SLUG)

    async def ensure_default(self) -> Workspace:
        ws = await self.get_default()
        if ws is not None:
            return ws
        return await self.create(
            slug=DEFAULT_WORKSPACE_SLUG,
            name="Default Workspace",
            workspace_id=DEFAULT_WORKSPACE_ID,
        )


def to_tool(row: ToolRow) -> Tool:
    return Tool(
        id=str(row.id),
        kind=ToolKind(row.kind),
        name=row.name,
        description=row.description,
        input_schema=row.input_schema,
        config=decrypt_dict(row.config),
        enabled=row.enabled,
    )


def to_agent(row: AgentRow) -> Agent:
    return Agent(
        id=str(row.id),
        workspace_id=getattr(row, "workspace_id", None) or DEFAULT_WORKSPACE_ID,
        name=row.name,
        objective=row.objective,
        guidance=row.guidance,
        provider=row.provider,
        model=row.model,
        # The column's default is applied by the INSERT, so a row that has not been
        # flushed carries ``None`` here. Tolerated rather than passed straight through
        # because Pydantic rejects ``None`` for a mapping field: the fallback turns a
        # would-be 500 into the empty mapping the default would have produced anyway.
        provider_params=row.provider_params or {},
        max_iterations=row.max_iterations,
        status=row.status,
        paused_reason=row.paused_reason,
        # Disabled tools are dropped at this exact point, the last one before an agent's
        # tools are bound to a chat model. ``enabled`` is an operator's kill switch: a
        # tool switched off must stop being callable on the next run, without anyone
        # having to edit the tool list of every agent that holds it. Filtering in the
        # route instead would leave the executor's own path — which loads the agent
        # directly — binding a tool the operator had already withdrawn.
        tools=[to_tool(t) for t in row.tools if t.enabled],
        knowledge_bases=[to_knowledge_base(base) for base in row.knowledge_bases],
        # The columns carry client-side defaults, so a row the INSERT has not touched holds
        # ``None`` where the default will be — the same hazard ``provider_params`` has above.
        # Passed through as ``None`` these would be rejected by the model.
        memory_enabled=row.memory_enabled if row.memory_enabled is not None else True,
        memory_summary=row.memory_summary,
        memory_summary_runs=row.memory_summary_runs or 0,
        # Recursive, and bounded by the registration rule rather than by anything here: depth
        # is 1, so the agent on the far side has no subagents of its own and the recursion
        # stops one level down. ``build_graph`` asserts that rather than trusting it, because a
        # row written before the rule existed would otherwise be a cost nobody modelled.
        subagents=[
            Subagent(alias=link.alias, task_hint=link.task_hint, agent=to_agent(link.subagent))
            for link in row.subagents
        ],
    )


def to_knowledge_base(row: KnowledgeBaseRow) -> KnowledgeBaseRef:
    return KnowledgeBaseRef(
        id=str(row.id),
        name=row.name,
        description=row.description,
        embedding_provider=row.embedding_provider,
        embedding_model=row.embedding_model,
        embedding_dim=row.embedding_dim,
    )


def to_channel(row: ChannelRow) -> Channel:
    return Channel(
        id=row.id,
        workspace_id=row.workspace_id,
        name=row.name,
        type=ChannelType(row.type),
        mode=ChannelMode(row.mode),
        agent_id=row.agent_id,
        credentials=decrypt_dict(row.credentials),
        status=ChannelStatus(row.status),
        is_sandbox=bool(getattr(row, "is_sandbox", False)),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def to_thread(row: ThreadRow) -> Thread:
    return Thread(
        id=row.id,
        workspace_id=row.workspace_id,
        channel_id=row.channel_id,
        external_contact_id=row.external_contact_id,
        contact_metadata=row.contact_metadata or {},
        status=ThreadStatus(row.status),
        assigned_to=getattr(row, "assigned_to", None) or "agent",
        last_message_at=row.last_message_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def to_thread_message(row: ThreadMessageRow) -> ThreadMessage:
    return ThreadMessage(
        id=row.id,
        thread_id=row.thread_id,
        workspace_id=row.workspace_id,
        channel_id=row.channel_id,
        direction=MessageDirection(row.direction),
        external_message_id=row.external_message_id,
        role=MessageRole(row.role),
        content=row.content,
        media_urls=row.media_urls or [],
        run_id=row.run_id,
        created_at=row.created_at,
    )


def to_contact_memory(row: ContactMemoryRow) -> ContactMemory:
    return ContactMemory(
        id=row.id,
        workspace_id=row.workspace_id,
        external_contact_id=row.external_contact_id,
        channel_id=row.channel_id,
        fact=row.fact,
        category=ContactMemoryCategory(row.category),
        source_run_id=row.source_run_id,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def to_trigger(row: TriggerRow) -> Trigger:
    """A stored trigger as the domain sees it.

    ``on_status`` is only meaningful for ``agent_completion`` and is null for every other
    type, so the fallback here is not a default being re-applied — it is the field the
    domain model requires being filled with the value it would have had. Same shape as
    ``to_agent`` does for ``provider_params``, and for the same reason: Pydantic rejects
    ``None`` where a list is declared, and a 500 on reading a perfectly valid row is a worse
    answer than the value the constraint already guarantees is irrelevant.
    """
    return Trigger(
        id=str(row.id),
        name=row.name,
        type=TriggerType(row.type),
        agent_id=str(row.agent_id),
        input_template=row.input_template,
        cron_expression=row.cron_expression,
        timezone=row.timezone,
        webhook_token=row.webhook_token,
        source_agent_id=str(row.source_agent_id) if row.source_agent_id else None,
        on_status=[RunStatus(status) for status in row.on_status or [RunStatus.SUCCEEDED]],
        enabled=row.enabled,
        next_run_at=row.next_run_at,
        last_run_at=row.last_run_at,
    )


class ChannelRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self, workspace_id: uuid.UUID | None = None) -> list[ChannelRow]:
        stmt = select(ChannelRow).order_by(ChannelRow.created_at.desc())
        if workspace_id is not None:
            stmt = stmt.where(ChannelRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        return list(result.scalars())

    async def get(
        self, channel_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> ChannelRow | None:
        row = await self._session.get(ChannelRow, channel_id)
        if row is None:
            return None
        if workspace_id is not None and row.workspace_id != workspace_id:
            return None
        return row

    async def create(self, **fields: Any) -> ChannelRow:
        if "workspace_id" not in fields:
            fields["workspace_id"] = DEFAULT_WORKSPACE_ID
        if "credentials" in fields and isinstance(fields["credentials"], dict):
            fields["credentials"] = encrypt_dict(fields["credentials"])
        row = ChannelRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def update(self, row: ChannelRow, **fields: Any) -> ChannelRow:
        if "credentials" in fields and isinstance(fields["credentials"], dict):
            fields["credentials"] = encrypt_dict(fields["credentials"])
        for k, v in fields.items():
            setattr(row, k, v)
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return row

    async def delete(self, row: ChannelRow) -> None:
        await self._session.delete(row)


class ThreadRepository:
    """Conversations with external contacts, and the turns inside them.

    Two uniqueness rules define this repository, and both are enforced by the database
    rather than by a read before the write: one thread per ``(channel, contact)``, one
    message per ``(channel, external_message_id)``. A ``SELECT`` first would be check-then-act
    and would lose the race against a simultaneous redelivery — which is the case
    deduplication exists for, not an edge of it. Both methods below therefore insert into a
    ``SAVEPOINT``, let the constraint decide, and re-read on conflict. Same verdict-from-the-
    index discipline as ``services.trigger_firing``.

    The savepoint is what makes the recovery possible at all. PostgreSQL fails every further
    statement in an aborted transaction, so without ``begin_nested`` the conflict would poison
    the caller's whole unit of work — including the ``INSERT`` of the thread this message
    belongs to, which may be uncommitted in the same transaction.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_or_create(
        self,
        *,
        channel_id: uuid.UUID,
        external_contact_id: str,
        workspace_id: uuid.UUID,
        contact_metadata: dict[str, Any] | None = None,
    ) -> ThreadRow:
        """The contact's thread on this channel, created if this is their first message.

        ``contact_metadata`` is merged rather than replaced: each vendor sends whichever
        fields it has to hand on a given delivery, so overwriting would let a payload that
        omits the display name erase one an earlier payload supplied.
        """
        row = await self._find_thread(channel_id, external_contact_id)
        if row is not None:
            return self._merge_metadata(row, contact_metadata)

        row = ThreadRow(
            workspace_id=workspace_id,
            channel_id=channel_id,
            external_contact_id=external_contact_id,
            contact_metadata=contact_metadata or {},
            status=str(ThreadStatus.OPEN),
            last_message_at=datetime.now(UTC),
        )
        try:
            async with self._session.begin_nested():
                self._session.add(row)
                await self._session.flush()
        except IntegrityError:
            # Somebody else created this contact's thread between the read and the insert.
            # Their row is as good as the one we wanted.
            existing = await self._find_thread(channel_id, external_contact_id)
            if existing is None:
                raise
            return self._merge_metadata(existing, contact_metadata)
        return row

    async def _find_thread(
        self, channel_id: uuid.UUID, external_contact_id: str
    ) -> ThreadRow | None:
        result = await self._session.execute(
            select(ThreadRow).where(
                ThreadRow.channel_id == channel_id,
                ThreadRow.external_contact_id == external_contact_id,
            )
        )
        return result.scalars().first()

    @staticmethod
    def _merge_metadata(row: ThreadRow, contact_metadata: dict[str, Any] | None) -> ThreadRow:
        if contact_metadata:
            # ``updated_at`` is left to the column's ``onupdate=func.now()``: the database's
            # clock is the one every other timestamp on this row comes from, and mixing in
            # the API host's would make the two drift.
            row.contact_metadata = {**(row.contact_metadata or {}), **contact_metadata}
        return row

    async def get(
        self, thread_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> ThreadRow | None:
        row = await self._session.get(ThreadRow, thread_id)
        if row is None:
            return None
        if workspace_id is not None and row.workspace_id != workspace_id:
            return None
        return row

    async def add_message(
        self,
        *,
        thread_id: uuid.UUID,
        workspace_id: uuid.UUID,
        channel_id: uuid.UUID,
        direction: MessageDirection | str,
        external_message_id: str,
        role: MessageRole | str,
        content: str,
        media_urls: list[str] | None = None,
        run_id: uuid.UUID | None = None,
    ) -> tuple[ThreadMessageRow, bool]:
        """Record a turn. Returns the row and whether this call is what created it.

        ``False`` means the constraint refused the insert because the turn was already
        recorded — a redelivery. The caller needs the distinction because a duplicate must
        not be queued a second time, which is the entire point of the deduplication key.

        ``direction`` accepts the enum or the stored string so a caller reading a row back
        does not have to convert twice; the column holds the string either way.
        """
        dir_str = direction.value if isinstance(direction, MessageDirection) else str(direction)
        message = ThreadMessageRow(
            thread_id=thread_id,
            workspace_id=workspace_id,
            channel_id=channel_id,
            direction=dir_str,
            external_message_id=external_message_id,
            role=str(role),
            content=content,
            media_urls=media_urls or [],
            run_id=run_id,
        )
        try:
            async with self._session.begin_nested():
                self._session.add(message)
                await self._session.flush()
        except IntegrityError:
            existing = await self.find_message(channel_id, external_message_id)
            if existing is None:
                # The conflicting row was deleted between the insert and this read. Raised
                # rather than papered over: answering with no row at all would be a null the
                # caller never anticipated.
                raise
            return existing, False

        # Written from Python's clock because no server-side default can know it: the column
        # records when the turn arrived, not when the row was touched.
        thread = await self._session.get(ThreadRow, thread_id)
        if thread is not None:
            thread.last_message_at = datetime.now(UTC)

        await self._session.flush()
        return message, True

    async def find_message(
        self, channel_id: uuid.UUID, external_message_id: str
    ) -> ThreadMessageRow | None:
        stmt = select(ThreadMessageRow).where(
            ThreadMessageRow.channel_id == channel_id,
            ThreadMessageRow.external_message_id == external_message_id,
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def find_thread_for_run(self, run_id: uuid.UUID) -> ThreadRow | None:
        """Find the thread associated with a run via inbound or outbound messages."""
        stmt = (
            select(ThreadRow)
            .join(ThreadMessageRow, ThreadMessageRow.thread_id == ThreadRow.id)
            .where(ThreadMessageRow.run_id == run_id)
        )
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def list_messages(self, thread_id: uuid.UUID, limit: int = 50) -> list[ThreadMessageRow]:
        """The thread's latest turns oldest-first, which is the order a prompt needs them in.

        The ceiling is a cost control as much as a page size: this list becomes an agent's
        context, and an unbounded conversation would be an unbounded bill.
        """
        stmt = (
            select(ThreadMessageRow)
            .where(ThreadMessageRow.thread_id == thread_id)
            .order_by(ThreadMessageRow.created_at.desc())
            .limit(limit)
        )
        result = await self._session.execute(stmt)
        return list(reversed(list(result.scalars())))

    async def list_threads(
        self,
        workspace_id: uuid.UUID,
        channel_id: uuid.UUID | None = None,
        status: str | None = None,
        limit: int = 100,
    ) -> list[ThreadRow]:
        stmt = select(ThreadRow).where(ThreadRow.workspace_id == workspace_id)
        if channel_id is not None:
            stmt = stmt.where(ThreadRow.channel_id == channel_id)
        if status is not None:
            stmt = stmt.where(ThreadRow.status == status)
        stmt = stmt.order_by(ThreadRow.last_message_at.desc()).limit(limit)
        result = await self._session.execute(stmt)
        return list(result.scalars())

    async def update_status(
        self,
        thread_id: uuid.UUID,
        workspace_id: uuid.UUID,
        status: str,
    ) -> ThreadRow | None:
        row = await self.get(thread_id, workspace_id=workspace_id)
        if row is None:
            return None
        row.status = status
        await self._session.flush()
        return row

    async def update_assigned_to(
        self,
        thread_id: uuid.UUID,
        workspace_id: uuid.UUID,
        assigned_to: str,
    ) -> ThreadRow | None:
        row = await self.get(thread_id, workspace_id=workspace_id)
        if row is None:
            return None
        row.assigned_to = assigned_to
        await self._session.flush()
        return row


class TriggerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self, agent_id: uuid.UUID | None = None, workspace_id: uuid.UUID | None = None
    ) -> list[TriggerRow]:
        stmt = select(TriggerRow).order_by(TriggerRow.created_at.desc())
        if workspace_id is not None:
            stmt = stmt.where(TriggerRow.workspace_id == workspace_id)
        if agent_id is not None:
            stmt = stmt.where(TriggerRow.agent_id == agent_id)
        result = await self._session.execute(stmt)
        scalars = list(result.scalars())
        if workspace_id is not None:
            return [
                r
                for r in scalars
                if getattr(r, "workspace_id", None) is None
                or getattr(r, "workspace_id", None) == workspace_id
            ]
        return scalars

    async def get(
        self, trigger_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> TriggerRow | None:
        row = await self._session.get(TriggerRow, trigger_id)
        if row is None:
            return None
        row_ws = getattr(row, "workspace_id", None)
        if workspace_id is not None and row_ws is not None and row_ws != workspace_id:
            return None
        return row

    async def get_by_token(self, token: str) -> TriggerRow | None:
        """The webhook this token belongs to, enabled or not.

        The ``enabled`` check is the caller's, not this method's, and that is deliberate:
        ``/hooks`` has to answer the *same* 404 for a disabled trigger as for an unknown
        token, so it needs to be the one deciding — a repository that filtered here would
        make the two cases indistinguishable to the route as well, which sounds like the
        same thing and is not: the route would then be unable to log the difference.
        """
        result = await self._session.execute(
            select(TriggerRow).where(TriggerRow.webhook_token == token)
        )
        return result.scalars().first()

    async def claim_due(self, now: datetime) -> list[TriggerRow]:
        """Every cron trigger that is due, locked against any other tick reading them.

        ``FOR UPDATE SKIP LOCKED`` and not a plain select. Two ticks can overlap — the beat
        publishes one a minute and a tick that takes longer than that is a tick still
        running when the next arrives — and both would otherwise read the same due rows and
        fire each of them twice. ``SKIP LOCKED`` rather than plain ``FOR UPDATE`` because the
        second tick has nothing to wait for: the rows the first one holds are being dealt
        with, and blocking would only make the overlap longer.

        The lock lives until the caller's transaction ends, which is why the caller moves
        ``next_run_at`` forward and commits *before* firing anything — see
        ``services.trigger_scheduler.run_due_schedules``.
        """
        result = await self._session.execute(
            select(TriggerRow)
            .where(
                TriggerRow.type == str(TriggerType.CRON),
                TriggerRow.enabled.is_(True),
                TriggerRow.next_run_at <= now,
            )
            .with_for_update(skip_locked=True)
        )
        return list(result.scalars())

    async def completion_triggers_for(self, agent_id: uuid.UUID, status: str) -> list[TriggerRow]:
        """The enabled links that this agent finishing in this status should follow.

        ``on_status`` is an array and the containment test is done in the database rather
        than in Python: the alternative reads every completion trigger in the table on every
        finished run.
        """
        result = await self._session.execute(
            select(TriggerRow).where(
                TriggerRow.type == str(TriggerType.AGENT_COMPLETION),
                TriggerRow.enabled.is_(True),
                TriggerRow.source_agent_id == agent_id,
                TriggerRow.on_status.contains([status]),
            )
        )
        return list(result.scalars())

    async def mark_fired(
        self, row: TriggerRow, *, fired_at: datetime, next_run_at: datetime
    ) -> None:
        row.last_run_at = fired_at
        row.next_run_at = next_run_at
        await self._session.flush()

    async def disable(self, row: TriggerRow) -> None:
        row.enabled = False
        await self._session.flush()

    async def create(self, **fields: Any) -> TriggerRow:
        """Insert a trigger from named columns. See ``ToolRepository.create`` on ``fields``."""
        if "workspace_id" not in fields:
            fields["workspace_id"] = DEFAULT_WORKSPACE_ID
        row = TriggerRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete(self, row: TriggerRow) -> None:
        await self._session.delete(row)


class ToolRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self, workspace_id: uuid.UUID | None = None) -> list[ToolRow]:
        stmt = select(ToolRow).order_by(ToolRow.created_at.desc())
        if workspace_id is not None:
            stmt = stmt.where(ToolRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        scalars = list(result.scalars())
        if workspace_id is not None:
            return [
                r
                for r in scalars
                if getattr(r, "workspace_id", None) is None
                or getattr(r, "workspace_id", None) == workspace_id
            ]
        return scalars

    async def get(
        self, tool_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> ToolRow | None:
        row = await self._session.get(ToolRow, tool_id)
        if row is None:
            return None
        row_ws = getattr(row, "workspace_id", None)
        if workspace_id is not None and row_ws is not None and row_ws != workspace_id:
            return None
        return row

    async def get_by_name(self, name: str, workspace_id: uuid.UUID | None = None) -> ToolRow | None:
        stmt = select(ToolRow).where(ToolRow.name == name)
        if workspace_id is not None:
            stmt = stmt.where(ToolRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        scalars = result.scalars()
        row = scalars.first() if hasattr(scalars, "first") else next(iter(scalars), None)
        if row is not None and workspace_id is not None:
            row_ws = getattr(row, "workspace_id", None)
            if row_ws is not None and row_ws != workspace_id:
                return None
        return row

    async def existing_ids(
        self, tool_ids: list[uuid.UUID], workspace_id: uuid.UUID | None = None
    ) -> set[uuid.UUID]:
        """Which of these tools are registered, in one round trip.

        Exists so that ``create_agent`` can say which ids it did not recognise. Without it
        the only signal is the foreign key rejecting the link rows at flush, and an
        ``IntegrityError`` does not carry which constraint refused in any form this layer
        reads — so the one handler that catches it answers with the only violation it can
        name, a duplicate agent name, which is both the wrong status and untrue.

        Returns ids rather than rows because the caller only asks a membership question,
        and a set because it is about to be subtracted from one.
        """
        if not tool_ids:
            return set()
        stmt = select(ToolRow.id).where(ToolRow.id.in_(tool_ids))
        if workspace_id is not None:
            stmt = stmt.where(ToolRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        scalars = list(result.scalars())
        return {
            r.id if hasattr(r, "id") else r
            for r in scalars
            if getattr(r, "workspace_id", workspace_id) == workspace_id
        }

    async def create(self, **fields: Any) -> ToolRow:
        """Insert a tool from named columns.

        The keywords reach the ORM constructor as they are, so what keeps ``id`` and
        ``created_at`` out of a client's reach is the route: it names each column it
        forwards, from a request model that does not carry those fields. Nothing is
        filtered here, and an unknown name raises ``TypeError`` rather than passing
        silently — so a caller that ever splats a request body into this call would be
        handing the client the whole row.
        """
        if "workspace_id" not in fields:
            fields["workspace_id"] = DEFAULT_WORKSPACE_ID
        if "config" in fields and isinstance(fields["config"], dict):
            fields["config"] = encrypt_dict(fields["config"], keys=DEFAULT_SENSITIVE_KEYS)
        row = ToolRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete(self, row: ToolRow) -> None:
        await self._session.delete(row)


def _agent_tool_links(
    agent_id: uuid.UUID, tool_ids: list[uuid.UUID], workspace_id: uuid.UUID = DEFAULT_WORKSPACE_ID
) -> list[AgentToolRow]:
    return [
        AgentToolRow(agent_id=agent_id, tool_id=tool_id, workspace_id=workspace_id)
        for tool_id in dict.fromkeys(tool_ids)
    ]


def _agent_base_links(
    agent_id: uuid.UUID, base_ids: list[uuid.UUID]
) -> list[AgentKnowledgeBaseRow]:
    """The same shape as ``_agent_tool_links``, and deduplicated for the same reason."""
    return [
        AgentKnowledgeBaseRow(agent_id=agent_id, knowledge_base_id=base_id)
        for base_id in dict.fromkeys(base_ids)
    ]


@dataclass(frozen=True, slots=True)
class SubagentLink:
    """A delegation as the *writer* names it: an id, not the agent behind it.

    Distinct from ``domain.models.Subagent``, which carries the whole agent because the runtime
    runs its graph. Nothing writing a link needs that, and asking a caller to load an agent in
    order to point at one would make every edit read the table it is about to write.
    """

    subagent_id: uuid.UUID
    alias: str
    task_hint: str


def _agent_subagent_links(
    coordinator_id: uuid.UUID,
    subagents: list[SubagentLink],
    workspace_id: uuid.UUID = DEFAULT_WORKSPACE_ID,
) -> list[AgentSubagentRow]:
    """One link row per distinct subagent, in the order the caller listed them.

    Deduplicated on the *subagent*, not on the alias, because that is what the primary key is:
    naming one agent twice under two aliases would violate it at flush, and the route reads
    that ``IntegrityError`` as a name collision — the wrong status to act on and a false
    statement about the request. Two aliases for one agent is also not a thing an operator
    means: it puts two tools with the same destination in front of the model, and the choice
    between them is a coin flip dressed as a decision.

    The alias collision is left to the database. It has a constraint for it, the route turns
    that into its own refusal, and a check here would be a second opinion that can drift.
    """
    seen: dict[uuid.UUID, SubagentLink] = {}
    for entry in subagents:
        # First wins, like ``dict.fromkeys`` in the two helpers above: the order is the
        # operator's, and the alias they typed first is the one they were looking at.
        seen.setdefault(entry.subagent_id, entry)
    return [
        AgentSubagentRow(
            coordinator_id=coordinator_id,
            subagent_id=entry.subagent_id,
            alias=entry.alias,
            task_hint=entry.task_hint,
            workspace_id=workspace_id,
        )
        for entry in seen.values()
    ]


class KnowledgeBaseRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def refs(
        self, base_ids: list[uuid.UUID], workspace_id: uuid.UUID | None = None
    ) -> list[KnowledgeBaseRef]:
        """The bases among these ids that exist, as the domain sees them."""
        if not base_ids:
            return []
        stmt = select(KnowledgeBaseRow).where(KnowledgeBaseRow.id.in_(base_ids))
        if workspace_id is not None:
            stmt = stmt.where(KnowledgeBaseRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        found = {
            row.id: to_knowledge_base(row)
            for row in result.scalars()
            if getattr(row, "workspace_id", None) is None
            or getattr(row, "workspace_id", None) == workspace_id
        }
        return [found[base_id] for base_id in dict.fromkeys(base_ids) if base_id in found]

    async def list_with_counts(
        self, workspace_id: uuid.UUID | None = None
    ) -> list[tuple[KnowledgeBaseRow, int]]:
        """Every base, newest first, each with how many documents it holds."""
        stmt = (
            select(KnowledgeBaseRow, func.count(DocumentRow.id))
            .outerjoin(DocumentRow, DocumentRow.knowledge_base_id == KnowledgeBaseRow.id)
            .group_by(KnowledgeBaseRow.id)
            .order_by(KnowledgeBaseRow.created_at.desc())
        )
        if workspace_id is not None:
            stmt = stmt.where(KnowledgeBaseRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        rows = list(result)
        if workspace_id is not None:
            return [
                (row, count)
                for row, count in rows
                if getattr(row, "workspace_id", None) is None
                or getattr(row, "workspace_id", None) == workspace_id
            ]
        return [(row, count) for row, count in rows]

    async def get(
        self, base_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> KnowledgeBaseRow | None:
        row = await self._session.get(KnowledgeBaseRow, base_id)
        if row is None:
            return None
        row_ws = getattr(row, "workspace_id", None)
        if workspace_id is not None and row_ws is not None and row_ws != workspace_id:
            return None
        return row

    async def get_by_name(
        self, name: str, workspace_id: uuid.UUID | None = None
    ) -> KnowledgeBaseRow | None:
        stmt = select(KnowledgeBaseRow).where(KnowledgeBaseRow.name == name)
        if workspace_id is not None:
            stmt = stmt.where(KnowledgeBaseRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        scalars = result.scalars()
        row = scalars.first() if hasattr(scalars, "first") else next(iter(scalars), None)
        if row is not None and workspace_id is not None:
            row_ws = getattr(row, "workspace_id", None)
            if row_ws is not None and row_ws != workspace_id:
                return None
        return row

    async def create(self, **fields: Any) -> KnowledgeBaseRow:
        if "workspace_id" not in fields:
            fields["workspace_id"] = DEFAULT_WORKSPACE_ID
        row = KnowledgeBaseRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete(self, row: KnowledgeBaseRow) -> None:
        await self._session.delete(row)


class AgentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self, *, workspace_id: uuid.UUID | None = None, include_archived: bool = False
    ) -> list[AgentRow]:
        """The catalogue, newest first, without the agents somebody put away.

        Archived is hidden by default because this list is what the interface offers to
        *use*: an archived agent refuses every run, so leaving it in the picker is offering
        a choice that is answered with a 409. It stays reachable by id, and by asking — its
        runs link to it, and a timeline whose agent cannot be read is a history with a hole
        in it.
        """
        statement = select(AgentRow).options(*_agent_load()).order_by(AgentRow.created_at.desc())
        if workspace_id is not None:
            statement = statement.where(AgentRow.workspace_id == workspace_id)
        if not include_archived:
            statement = statement.where(AgentRow.status != AGENT_ARCHIVED)
        result = await self._session.execute(statement)
        scalars = list(result.scalars())
        if workspace_id is not None:
            return [
                r
                for r in scalars
                if getattr(r, "workspace_id", None) is None
                or getattr(r, "workspace_id", None) == workspace_id
            ]
        return scalars

    async def run_count(self, agent_id: uuid.UUID) -> int:
        """How many runs this agent has, which is what decides whether it can be deleted.

        Counted rather than fetched: the question is only whether the history is empty, and
        an agent with nine hundred runs would otherwise be loaded in full to find out.
        """
        result = await self._session.execute(
            select(func.count()).select_from(RunRow).where(RunRow.agent_id == agent_id)
        )
        return result.scalar_one()

    async def month_to_date_cents(
        self,
        agent_id: uuid.UUID,
        start: datetime,
        end: datetime,
        workspace_id: uuid.UUID | None = None,
    ) -> Decimal:
        """What this agent has spent in the window, in cents."""
        stmt = select(func.coalesce(func.sum(RunRow.cost_cents), 0)).where(
            RunRow.agent_id == agent_id,
            RunRow.created_at >= start,
            # Half-open, matching ``domain.governance.month_window``: a closed interval
            # has to name a last instant, and a run stamped after it is spend nobody
            # counted.
            RunRow.created_at < end,
        )
        if workspace_id is not None:
            stmt = stmt.where(RunRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        return Decimal(result.scalar_one())

    async def usage_by_agent(
        self, start: datetime, end: datetime, workspace_id: uuid.UUID | None = None
    ) -> Sequence[Row[Any]]:
        """One row per ``(agent, status)`` pair with runs in the window."""
        stmt = select(
            RunRow.agent_id.label("agent_id"),
            RunRow.status.label("status"),
            func.count().label("runs"),
            func.coalesce(func.sum(RunRow.input_tokens), 0).label("input_tokens"),
            func.coalesce(func.sum(RunRow.output_tokens), 0).label("output_tokens"),
            func.coalesce(func.sum(RunRow.cost_cents), 0).label("cost_cents"),
        ).where(RunRow.created_at >= start, RunRow.created_at < end)
        if workspace_id is not None:
            stmt = stmt.where(RunRow.workspace_id == workspace_id)
        stmt = stmt.group_by(RunRow.agent_id, RunRow.status)
        result = await self._session.execute(stmt)
        return result.all()

    async def replace_links(
        self,
        row: AgentRow,
        *,
        tool_ids: list[uuid.UUID] | None = None,
        knowledge_base_ids: list[uuid.UUID] | None = None,
        subagents: list[SubagentLink] | None = None,
    ) -> None:
        """Set an agent's tools and bases to exactly these, leaving ``None`` alone.

        Deleted and rewritten rather than diffed. The link tables carry no ordering column,
        so what preserves the operator's order is the insertion order of the rows — and a
        diff keeps the order of whatever was there before, which is the order of an earlier
        edit nobody is looking at. Rewriting is also the only way a *shorter* list detaches
        anything, which is what sending one is for.

        ``None`` means "not mentioned in this patch" and is distinct from ``[]``, which means
        "no tools at all". Truthiness cannot tell those apart, and the second is a legitimate
        edit — an agent that should stop calling anything.
        """
        ws_id = getattr(row, "workspace_id", DEFAULT_WORKSPACE_ID) or DEFAULT_WORKSPACE_ID
        if tool_ids is not None:
            await self._session.execute(delete(AgentToolRow).where(AgentToolRow.agent_id == row.id))
            self._session.add_all(_agent_tool_links(row.id, tool_ids, workspace_id=ws_id))
        if knowledge_base_ids is not None:
            await self._session.execute(
                delete(AgentKnowledgeBaseRow).where(AgentKnowledgeBaseRow.agent_id == row.id)
            )
            self._session.add_all(_agent_base_links(row.id, knowledge_base_ids))
        if subagents is not None:
            await self._session.execute(
                delete(AgentSubagentRow).where(AgentSubagentRow.coordinator_id == row.id)
            )
            self._session.add_all(_agent_subagent_links(row.id, subagents, workspace_id=ws_id))
        if tool_ids is not None or knowledge_base_ids is not None or subagents is not None:
            await self._session.flush()
            # For the reason ``create`` refreshes: the links were written as rows rather
            # than through the relationship, so ``row.tools`` still holds what was loaded.
            await self._session.refresh(row)

    async def delete(self, row: AgentRow) -> None:
        await self._session.delete(row)

    async def rows_by_ids(
        self, agent_ids: list[uuid.UUID], workspace_id: uuid.UUID | None = None
    ) -> list[AgentRow]:
        """The agents among these ids that exist, with their own delegations loaded.

        Rows rather than a membership set — the difference from ``ToolRepository.existing_ids``
        — because the caller has three questions and two of them need the row: whether each id
        exists, whether any of them is inactive, and whether any of them already delegates to
        somebody. The third is what caps depth at 1 (§4.3), and it is a fact about the stored
        row rather than about the request.
        """
        if not agent_ids:
            return []
        stmt = select(AgentRow).options(*_agent_load()).where(AgentRow.id.in_(agent_ids))
        if workspace_id is not None:
            stmt = stmt.where(AgentRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        rows = list(result.scalars())
        if workspace_id is not None:
            return [
                r
                for r in rows
                if getattr(r, "workspace_id", None) is None
                or getattr(r, "workspace_id", None) == workspace_id
            ]
        return rows

    async def is_a_subagent(self, agent_id: uuid.UUID) -> bool:
        """Whether some coordinator already delegates to this agent.

        The other half of the depth check. An agent that is somebody's subagent may not be
        given subagents of its own — checking only the first direction leaves the reverse
        order of editing as a way to build the two-level coordinator §4.3 forbids.
        """
        result = await self._session.execute(
            select(func.count())
            .select_from(AgentSubagentRow)
            .where(AgentSubagentRow.subagent_id == agent_id)
        )
        return result.scalar_one() > 0

    async def get_row(
        self, agent_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> AgentRow | None:
        row = await self._session.get(AgentRow, agent_id, options=list(_agent_load()))
        if row is None:
            return None
        row_ws = getattr(row, "workspace_id", None)
        if workspace_id is not None and row_ws is not None and row_ws != workspace_id:
            return None
        return row

    async def get_domain(
        self, agent_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> Agent | None:
        row = await self.get_row(agent_id, workspace_id=workspace_id)
        return to_agent(row) if row else None

    async def create(
        self,
        tool_ids: list[uuid.UUID],
        knowledge_base_ids: list[uuid.UUID] | None = None,
        subagents: list[SubagentLink] | None = None,
        **fields: Any,
    ) -> AgentRow:
        """Insert an agent and its links. See ``ToolRepository.create`` on ``fields``."""
        ws_id = fields.get("workspace_id", DEFAULT_WORKSPACE_ID)
        fields["workspace_id"] = ws_id
        row = AgentRow(**fields)
        self._session.add(row)
        # Flushed before the links because their foreign key needs the agent's id, which
        # the ORM assigns on insert.
        await self._session.flush()
        self._session.add_all(_agent_tool_links(row.id, tool_ids, workspace_id=ws_id))
        self._session.add_all(_agent_base_links(row.id, knowledge_base_ids or []))
        self._session.add_all(_agent_subagent_links(row.id, subagents or [], workspace_id=ws_id))
        await self._session.flush()
        # Refreshed so the relationships read back through the collection rather than being
        # left empty: the ORM does not update secondary collections on flush of the link row.
        await self._session.refresh(row)
        return row

    async def memory_source(self, run_id: uuid.UUID) -> Row[Any] | None:
        """What to summarise for this run, or ``None`` when there is nothing to learn from.

        Every condition is in the ``WHERE`` rather than checked afterwards, and the set of
        them is the eligibility rule (§5.3): the run succeeded, and the agent's memory is
        switched on. A failed run's transcript is a record of what did not work, and folding
        it into a prompt read on every later call is how an agent learns to repeat a mistake.

        Joined so the run and the agent are read at one instant. Read separately, a summariser
        could see an agent whose memory was switched off between the two queries and write to
        it anyway.
        """
        result = await self._session.execute(
            select(
                AgentRow.id,
                AgentRow.provider,
                AgentRow.memory_summary,
                AgentRow.memory_summary_runs,
                RunRow.input,
                RunRow.output,
            )
            .join(RunRow, RunRow.agent_id == AgentRow.id)
            .where(
                RunRow.id == run_id,
                RunRow.status == str(RunStatus.SUCCEEDED),
                AgentRow.memory_enabled.is_(True),
            )
        )
        return result.first()

    async def save_memory(self, agent_id: uuid.UUID, summary: str, expected_runs: int) -> bool:
        """Store the summary if the agent is still on ``expected_runs``. See ``_memory_update``."""
        result = await self._session.execute(_memory_update(agent_id, summary, expected_runs))
        return result.rowcount == 1


def _memory_update(agent_id: uuid.UUID, summary: str, expected_runs: int) -> Update:
    """The statement that stores a new memory — conditional, because it is also the lock.

    Two runs of one agent finishing seconds apart produce two summarisers that read the same
    summary and write back at about the same time. ``WHERE memory_summary_runs = :expected``
    folded into the UPDATE is what a read-then-write cannot offer: exactly one of them reports
    a row affected, and the loser learns it lost from the row count rather than from a SELECT
    whose answer stopped being true the moment it was read.

    Unconditional, the later write would replace a summary built from *more* runs than its
    own — a silent loss of everything the other summariser folded in, with nothing anywhere
    reporting it. Same mechanism as ``_claim_update``, applied to a different kind of race.
    """
    return (
        update(AgentRow)
        .where(AgentRow.id == agent_id, AgentRow.memory_summary_runs == expected_runs)
        .values(
            memory_summary=summary,
            memory_summary_runs=expected_runs + 1,
            memory_updated_at=datetime.now(UTC),
        )
    )


def _next_ordinal(run_id: uuid.UUID) -> ScalarSelect[int]:
    """The run's next step number, as a subquery the INSERT evaluates for itself.

    This is not an atomic counter. Two transactions under READ COMMITTED both read the
    same committed maximum and both compute the same ordinal; what separates them is
    ``uq_run_steps_ordinal``, which turns the collision into a rejected insert instead of
    a history containing two step 7s with no way to tell which came first. In Phase 1 a
    single Celery task owns a run, so there is no second writer — the constraint is what
    keeps the guarantee true if that ever stops holding.

    Folded into the insert rather than selected first because a run emits a step per model
    reply and per tool result: read-then-write costs a round trip on every one of them,
    and each round trip is a window in which the value read stops being the truth.
    """
    return (
        select(func.coalesce(func.max(RunStepRow.ordinal), 0) + 1)
        .where(RunStepRow.run_id == run_id)
        .scalar_subquery()
    )


def _step_insert(
    run_id: uuid.UUID,
    event: AgentEvent,
    parent_step_id: uuid.UUID | None = None,
    workspace_id: uuid.UUID | None = None,
) -> Insert:
    return (
        insert(RunStepRow)
        .values(
            run_id=run_id,
            workspace_id=workspace_id or DEFAULT_WORKSPACE_ID,
            parent_step_id=parent_step_id,
            ordinal=_next_ordinal(run_id),
            iteration=event.iteration,
            type=str(event.type),
            payload=event.payload,
            duration_ms=event.duration_ms,
        )
        .returning(RunStepRow)
    )


def _claim_update(run_id: uuid.UUID) -> Update:
    """The statement that starts a run — conditional, because it is also the guard.

    A worker does not merely record that a run began; it establishes that *this* delivery
    of the run is the one executing it. Celery redelivers: ``task_acks_late`` means a task
    whose worker was killed comes back, and a broker is entitled to deliver a message twice
    on its own. Two workers that both read ``pending`` and then both write ``running`` each
    drive the agent against the provider and each append a full history to the same run —
    paid for twice, and unreadable afterwards.

    ``WHERE status = 'pending'`` folded into the UPDATE is what a read-then-write cannot
    offer: the row is locked by the update itself, so of two concurrent statements exactly
    one reports a row affected, and the loser learns it lost from the row count rather than
    from a ``SELECT`` whose answer stopped being true the moment it was read.

    What it does not solve: a run left ``running`` by a worker that died is refused by every
    later delivery, because it is no longer pending. Recovering those is a sweep over stale
    rows, which Phase 1 does not have — see ``services.db_run_store``.
    """
    return (
        update(RunRow)
        .where(RunRow.id == run_id, RunRow.status == "pending")
        .values(status="running", started_at=datetime.now(UTC))
    )


def _sweep_update(cutoff: datetime) -> Update:
    """The statement that ends runs whose worker is never coming back.

    This is the other half of ``_claim_update``, and it is the half Phase 1 did not have. A
    worker killed mid-run leaves its run in ``running`` with nothing left to write to it —
    the process that would have recorded the failure is the one that died — and because
    ``claim`` only matches a *pending* run, every redelivery of that task is then refused.
    Refusing is right; it is what stops a run being executed and paid for twice. But without
    this sweep the run is refused for ever, and the row is the closest thing this system has
    to corrupted data.

    ``failed`` with ``worker_lost`` rather than ``cancelled``, as the design says (§5.6):
    nobody cancelled it. The cutoff is the caller's, computed from ``RUN_SOFT_TIME_LIMIT``,
    and it has to be generous — a run swept while it is still going would be marked failed
    under a worker that then goes on to write a real terminal state over the top.
    """
    return (
        update(RunRow)
        .where(RunRow.status == str(RunStatus.RUNNING), RunRow.started_at < cutoff)
        .values(status=str(RunStatus.FAILED), error=WORKER_LOST, finished_at=datetime.now(UTC))
    )


def _abandon_update(run_id: uuid.UUID, error: str) -> Update:
    """The statement that ends a run nobody was told to execute — conditional, like the claim.

    Its caller is the route recovering from a publish that raised. A publish can raise
    *after* the broker took the message, so a worker may already own the run; ``WHERE
    status = 'pending'`` makes "end it unless somebody started it" one statement instead of
    a read whose answer can stop being true before the write lands.

    Straight to ``failed`` rather than through ``claim`` and ``finish``: the run never
    started, and a ``started_at`` written to keep the bookkeeping symmetrical would be a
    time at which nothing happened.
    """
    return (
        update(RunRow)
        .where(RunRow.id == run_id, RunRow.status == "pending")
        .values(status="failed", error=error, finished_at=datetime.now(UTC))
    )


def _cancel_update(run_id: uuid.UUID) -> Update:
    """The statement that stops a run, conditional like the claim and the abandon.

    ``WHERE status IN ('pending', 'running')`` is what makes this safe to issue against a run
    whose state is changing underneath it. A run that finished a moment ago is left exactly as
    it finished — overwriting a ``succeeded`` row with ``cancelled`` would erase the answer the
    operator was about to read — and a run still pending is taken out of reach of every
    worker in one statement, because ``claim`` only accepts ``pending``.

    This is the first writer ``RunStatus.CANCELLED`` has ever had. Phase 1 named the status
    and left it unwritten: a revoked task is killed, so the process that would have recorded
    the cancellation is the one being killed.
    """
    return (
        update(RunRow)
        .where(RunRow.id == run_id, RunRow.status.in_(("pending", "running")))
        .values(status=str(RunStatus.CANCELLED), finished_at=datetime.now(UTC))
    )


def _finish_update(run_id: uuid.UUID, status: str, output: str | None, error: str | None) -> Update:
    """The statement that ends a run — conditional, and for the mirror of the reason above.

    ``_cancel_update`` refuses to overwrite a run that already finished. This is the same
    guarantee from the other side, and it is the half that was missing: cancelling a run in
    flight writes ``cancelled`` here and then revokes the task with ``terminate``. The SIGTERM
    that reaches the worker raises something descended from ``BaseException``, so no ``except``
    in ``RunExecutor`` matches it and the ``finally`` writes the default terminal state the run
    was given on the way in — ``failed``, carrying "the run ended without reporting an
    outcome". Written unconditionally that landed *after* the cancellation and replaced it:
    the operator was told ``cancelled`` and the row said ``failed`` a second later, blaming
    nothing they did.

    The ordinary path is untouched. A run this executor owns is ``running`` when it reaches
    here, and the one write that happens before the claim — the load failure — is issued
    against a run still ``pending``.
    """
    return (
        update(RunRow)
        .where(RunRow.id == run_id, RunRow.status.in_(("pending", "running")))
        .values(status=status, output=output, error=error, finished_at=datetime.now(UTC))
    )


class RunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        agent_id: uuid.UUID,
        input_text: str,
        *,
        workspace_id: uuid.UUID | None = None,
        status: str = "pending",
        error: str | None = None,
        trigger_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        parent_run_id: uuid.UUID | None = None,
        chain_depth: int = 0,
    ) -> RunRow:
        row = RunRow(
            workspace_id=workspace_id or DEFAULT_WORKSPACE_ID,
            agent_id=agent_id,
            input=input_text,
            status=status,
            error=error,
            trigger_id=trigger_id,
            idempotency_key=idempotency_key,
            parent_run_id=parent_run_id,
            chain_depth=chain_depth,
            finished_at=None if status == "pending" else datetime.now(UTC),
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def find_by_idempotency(self, trigger_id: uuid.UUID, key: str) -> RunRow | None:
        """The run this trigger already created for this key, if there is one.

        Read *after* an ``IntegrityError``, never before the insert. A ``SELECT`` first is
        check-then-act: the simultaneous resend — the exact case idempotency exists for —
        passes the check in both requests and inserts twice. The unique index is what
        decides, and this only asks what it decided.
        """
        result = await self._session.execute(
            select(RunRow).where(RunRow.trigger_id == trigger_id, RunRow.idempotency_key == key)
        )
        return result.scalars().first()

    async def get(self, run_id: uuid.UUID, workspace_id: uuid.UUID | None = None) -> RunRow | None:
        row = await self._session.get(RunRow, run_id)
        if row is None:
            return None
        row_ws = getattr(row, "workspace_id", None)
        if workspace_id is not None and row_ws is not None and row_ws != workspace_id:
            return None
        return row

    async def list(
        self,
        agent_id: uuid.UUID | None = None,
        after: tuple[datetime, uuid.UUID] | None = None,
        limit: int = RUN_LIST_LIMIT,
        workspace_id: uuid.UUID | None = None,
    ) -> RunPage:
        stmt = select(RunRow).order_by(RunRow.created_at.desc(), RunRow.id.desc()).limit(limit + 1)
        if workspace_id is not None:
            stmt = stmt.where(RunRow.workspace_id == workspace_id)
        if agent_id is not None:
            stmt = stmt.where(RunRow.agent_id == agent_id)
        if after is not None:
            stmt = stmt.where(tuple_(RunRow.created_at, RunRow.id) < after)

        result = await self._session.execute(stmt)
        scalars = list(result.scalars())
        if workspace_id is not None:
            scalars = [
                r
                for r in scalars
                if getattr(r, "workspace_id", None) is None
                or getattr(r, "workspace_id", None) == workspace_id
            ]
        return RunPage(rows=scalars[:limit], has_more=len(scalars) > limit)

    async def claim(self, run_id: uuid.UUID) -> bool:
        """Take ownership of a pending run, reporting whether this caller got it.

        ``False`` is not an error and writes nothing: the run is already running, already
        finished, or gone. The caller's only correct response is to stop.
        """
        result = await self._session.execute(_claim_update(run_id))
        return result.rowcount == 1

    async def sweep_orphans(self, cutoff: datetime) -> int:
        """End every run left ``running`` since before ``cutoff``, answering how many.

        The count is returned so the tick can log it: a sweep that finds runs is a worker
        having died, which is worth knowing about even though the recovery is automatic.
        """
        result = await self._session.execute(_sweep_update(cutoff))
        return result.rowcount

    async def abandon(self, run_id: uuid.UUID, error: str) -> bool:
        """Fail a run that never reached a worker, reporting whether this caller did it.

        ``False`` means the run is no longer pending — a worker took it after all — and the
        caller's only correct response is to leave it alone.
        """
        result = await self._session.execute(_abandon_update(run_id, error))
        return result.rowcount == 1

    async def cancel(self, run_id: uuid.UUID) -> bool:
        """Stop a run that has not finished, reporting whether this caller did it.

        ``False`` means it had already reached a terminal state, which is not an error: the
        operator asked for something that has already happened by other means.
        """
        result = await self._session.execute(_cancel_update(run_id))
        return result.rowcount == 1

    async def finish(
        self, run_id: uuid.UUID, status: str, output: str | None = None, error: str | None = None
    ) -> bool:
        """Record how a run ended, reporting whether this caller was the one to say so.

        By id and through a statement rather than by mutating a loaded row: the guard in
        ``_finish_update`` is the point, and an ORM write would have to re-read the status
        first and then race whoever changed it in between. ``False`` means the run had
        already reached a terminal state — an ordinary outcome, not a failure.
        """
        result = await self._session.execute(_finish_update(run_id, status, output, error))
        return result.rowcount == 1

    async def accumulate_usage(self, run: RunRow, event: AgentEvent, model: str) -> None:
        run.input_tokens += event.usage.input_tokens
        run.output_tokens += event.usage.output_tokens
        run.cache_read_tokens += event.usage.cache_read_tokens
        # Priced per event and added up, rather than computed once from the totals at the
        # end. Two reasons, and the second is the load-bearing one: a run that is still
        # going has a cost worth showing, and a run that never reaches its terminal write —
        # a killed worker — has already spent money that the final calculation would never
        # have performed. ``Decimal`` throughout, because this is money and the column is
        # ``NUMERIC``; see ``domain.pricing``.
        # ``or 0`` for the reason ``to_agent`` gives about ``provider_params`` and ``_out``
        # gives about ``chain_depth``: the column's default is applied by the INSERT, so a
        # row that has not been flushed carries ``None`` — and ``Decimal(None)`` is a
        # ``TypeError`` from inside the data layer rather than the zero the default would
        # have produced. A stored ``Decimal("0.0000")`` is falsy and takes the same branch to
        # the same value, so the guard costs nothing on the ordinary path.
        run.cost_cents = Decimal(run.cost_cents or 0) + cost_of(model, event.usage)
        # ``max`` rather than assignment: events from one iteration arrive interleaved with
        # the tool results of the previous one, which carry the older number.
        run.iterations = max(run.iterations, event.iteration)
        await self._session.flush()

    async def add_cost(self, run_id: uuid.UUID, cents: Decimal) -> None:
        """Add to what this run cost, in one statement rather than a read and a write.

        The summariser runs after the run has finished, from another task, so a read-modify-
        write here would race with anything else touching the row. ``cost_cents + :cents``
        computed by the database is the same arithmetic without the window.

        ``COALESCE`` because the column carries a client-side default that an INSERT which
        never named it leaves as ``NULL`` — the same hazard ``accumulate_usage`` guards
        against, and the reason a run created before this column existed does not poison the
        addition.
        """
        await self._session.execute(
            update(RunRow)
            .where(RunRow.id == run_id)
            .values(cost_cents=func.coalesce(RunRow.cost_cents, 0) + cents)
        )

    async def add_step(
        self,
        run_id: uuid.UUID,
        event: AgentEvent,
        parent_step_id: uuid.UUID | None = None,
        workspace_id: uuid.UUID | None = None,
    ) -> RunStepRow:
        result = await self._session.scalars(
            _step_insert(run_id, event, parent_step_id, workspace_id=workspace_id)
        )
        return result.one()

    async def step_payload(self, run_id: uuid.UUID, ordinal: int) -> dict[str, Any] | None:
        """One step's payload, addressed by the run it belongs to *and* its ordinal.

        Both columns are in the ``WHERE``, and that is where the isolation lives: a
        ``transform`` may only read steps of the run it is part of (§4.2.3). Selecting by
        ordinal and comparing the run afterwards would be the same rule enforced in the
        weaker place — one edit away from being dropped, and silent when it is.

        Only the payload is returned rather than the row. The caller wants data to
        transform, and handing back a ``RunStepRow`` would hand it a session-bound object
        whose session this method is about to close.
        """
        result = await self._session.execute(
            select(RunStepRow.payload).where(
                RunStepRow.run_id == run_id, RunStepRow.ordinal == ordinal
            )
        )
        return result.scalar_one_or_none()

    async def mark_promoted_to_knowledge(
        self, run_id: uuid.UUID, promoted_at: datetime | None = None
    ) -> None:
        ts = promoted_at or datetime.now(UTC)
        await self._session.execute(
            update(RunRow).where(RunRow.id == run_id).values(promoted_to_knowledge_at=ts)
        )
        await self._session.flush()

    async def list_steps(self, run_id: uuid.UUID, after: int = 0) -> list[RunStepRow]:
        """The run's steps in order, optionally only those past a step already seen.

        ``after`` is a cursor rather than an offset, and the ordinal is what makes it one:
        it is assigned by the INSERT and never reused, so a reader that has been given step
        7 asks for what came after 7 and cannot be shifted by a row that was rejected or
        deleted. The SSE stream asks twice — once to resume a reconnected client, once at
        the end to pick up whatever the live bus did not deliver — and both are the tail of
        a history that may be long, which is the whole reason this is a ``WHERE`` and not a
        list comprehension around the full read.
        """
        result = await self._session.execute(
            select(RunStepRow)
            .where(RunStepRow.run_id == run_id, RunStepRow.ordinal > after)
            .order_by(RunStepRow.ordinal)
        )
        return list(result.scalars())


def _claim_document_update(document_id: uuid.UUID) -> Update:
    """The statement that starts an ingestion — conditional, exactly like ``_claim_update``.

    Same mechanism and the same reason: ``ingest_document`` runs under ``task_acks_late``, so
    a worker killed mid-ingestion gets the task back, and a broker may deliver a message twice
    on its own. Two workers ingesting one document would each embed the whole file — paid for
    twice on a hosted provider — and each write a full set of chunks, leaving the base with
    every passage duplicated and a ``chunk_count`` that matches neither.

    ``WHERE status = 'pending'`` folded into the UPDATE is what makes exactly one of them win,
    and the loser learns it lost from the row count rather than from a SELECT whose answer
    stopped being true the moment it was read.

    ``error`` is cleared because a document is only pending again after somebody asked for it
    to be reprocessed, and the error it failed with last time is not a fact about this attempt.
    """
    return (
        update(DocumentRow)
        .where(DocumentRow.id == document_id, DocumentRow.status == str(DocumentStatus.PENDING))
        .values(status=str(DocumentStatus.PROCESSING), error=None)
    )


def _sweep_documents_update(cutoff: datetime) -> Update:
    """The statement that ends ingestions whose worker is never coming back.

    The document half of ``_sweep_update``, and it exists for exactly the same reason: the
    claim takes a document from ``pending`` and nothing else, so one left in ``processing``
    by a killed worker is never reclaimed by any redelivery. The runs gained their sweep in
    Phase 2; the documents did not, and the only recovery was to upload the file again.

    **The cutoff is measured from ``created_at``, which is the upload and not the claim.**
    There is no column for when processing started, and adding one would be a migration for a
    recovery path that runs rarely — so the cutoff is read against a timestamp that is always
    *earlier* than the one it wants, which makes the sweep fire sooner rather than later. What
    keeps that safe is which write wins: a document swept while a worker is genuinely still
    embedding it is marked ``failed`` and then has its real outcome written over the top by
    that worker. The generous multiplier is what makes the case rare in the first place.
    """
    return (
        update(DocumentRow)
        .where(
            DocumentRow.status == str(DocumentStatus.PROCESSING),
            DocumentRow.created_at < cutoff,
        )
        .values(status=str(DocumentStatus.FAILED), error=WORKER_LOST)
    )


class DocumentRepository:
    """Documents and their chunks — the write side of ingestion.

    The chunk table is resolved from the base's ``embedding_dim`` through ``CHUNK_ROWS``, and
    the key never comes from user input (§5.4.2): it is read from a column this schema
    constrains, which is what keeps a table name from being something a request can influence.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(
        self, base_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> list[DocumentRow]:
        """One base's documents, newest first. Uncapped, because the base is (200 per base)."""
        stmt = (
            select(DocumentRow)
            .where(DocumentRow.knowledge_base_id == base_id)
            .order_by(DocumentRow.created_at.desc())
        )
        if workspace_id is not None:
            stmt = stmt.where(DocumentRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        scalars = list(result.scalars())
        if workspace_id is not None:
            return [
                r
                for r in scalars
                if getattr(r, "workspace_id", None) is None
                or getattr(r, "workspace_id", None) == workspace_id
            ]
        return scalars

    async def count(self, base_id: uuid.UUID) -> int:
        result = await self._session.execute(
            select(func.count(DocumentRow.id)).where(DocumentRow.knowledge_base_id == base_id)
        )
        return result.scalar_one()

    async def get(
        self, document_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> DocumentRow | None:
        row = await self._session.get(DocumentRow, document_id)
        if row is None:
            return None
        row_ws = getattr(row, "workspace_id", None)
        if workspace_id is not None and row_ws is not None and row_ws != workspace_id:
            return None
        return row

    async def create(self, **fields: Any) -> DocumentRow:
        if "workspace_id" not in fields:
            fields["workspace_id"] = DEFAULT_WORKSPACE_ID
        row = DocumentRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete(self, row: DocumentRow) -> None:
        await self._session.delete(row)

    async def claim(self, document_id: uuid.UUID) -> Row[Any] | None:
        """Take the document from ``pending`` to ``processing``, answering how to ingest it.

        ``None`` when the claim matched nothing — another delivery won it, the document was
        deleted, or it is not pending. All three are ordinary outcomes for a task that may be
        delivered more than once, and none of them is a failure to record against the row.
        """
        result = await self._session.execute(_claim_document_update(document_id))
        if result.rowcount != 1:
            return None
        return await self.ingestion_target(document_id)

    async def ingestion_target(self, document_id: uuid.UUID) -> Row[Any] | None:
        """The document's file, joined to its base's embedding decisions.

        Joined rather than fetched in two steps because the two are one fact: which bytes to
        read and which model turns them into vectors of which width. A worker that read them
        separately could see a base whose model changed between the two reads and embed a
        document with one model into the table of another.
        """
        result = await self._session.execute(
            select(
                DocumentRow.filename,
                DocumentRow.storage_path,
                KnowledgeBaseRow.embedding_provider,
                KnowledgeBaseRow.embedding_model,
                KnowledgeBaseRow.embedding_dim,
            )
            .join(KnowledgeBaseRow, DocumentRow.knowledge_base_id == KnowledgeBaseRow.id)
            .where(DocumentRow.id == document_id)
        )
        return result.first()

    async def replace_chunks(
        self, document_id: uuid.UUID, dim: int, chunks: list[dict[str, Any]]
    ) -> None:
        """Write the document's chunks and mark it ready — one transaction, by the caller.

        The delete first, so reprocessing replaces rather than accumulates. Nothing here
        commits: the delete, the insert and the status must land together, because a commit
        between them would leave a moment where the document reads ``ready`` with half its
        passages, and a search answering from half a document is worse than one answering
        from none — it looks like it worked.
        """
        chunk_row = CHUNK_ROWS[dim]
        doc = await self._session.get(DocumentRow, document_id)
        ws_id = getattr(doc, "workspace_id", DEFAULT_WORKSPACE_ID) or DEFAULT_WORKSPACE_ID
        await self._session.execute(delete(chunk_row).where(chunk_row.document_id == document_id))
        if chunks:
            await self._session.execute(
                insert(chunk_row),
                [{"document_id": document_id, "workspace_id": ws_id, **chunk} for chunk in chunks],
            )
        await self._session.execute(
            update(DocumentRow)
            .where(DocumentRow.id == document_id)
            .values(status=str(DocumentStatus.READY), chunk_count=len(chunks), error=None)
        )

    async def sweep_stuck(self, cutoff: datetime) -> int:
        """End every ingestion left ``processing`` since before ``cutoff``, answering how many."""
        result = await self._session.execute(_sweep_documents_update(cutoff))
        return result.rowcount

    async def mark_failed(self, document_id: uuid.UUID, error: str) -> None:
        """Record why this document is not searchable, where the operator will look for it."""
        await self._session.execute(
            update(DocumentRow)
            .where(DocumentRow.id == document_id)
            .values(status=str(DocumentStatus.FAILED), error=error)
        )


class ChunkRepository:
    """The read side of a knowledge base: the passages nearest to a vector (§5.4.2)."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def nearest(
        self,
        *,
        dim: int,
        base_ids: list[str],
        vector: list[float],
        limit: int,
        workspace_id: uuid.UUID | None = None,
    ) -> list[Hit]:
        """The ``limit`` closest passages in these bases, nearest first.

        The table comes from ``dim`` through ``CHUNK_ROWS`` — a key read from a constrained
        column, never from a request (§5.4.2). Nothing here interpolates a name into SQL: the
        mapped class carries it, so a value that is not one of the three dimensions raises a
        ``KeyError`` here rather than reaching Postgres as a relation name.

        ``score`` is ``1 - cosine_distance``, which is the similarity the design's floor is
        expressed in. Returning the distance instead would order identically and invert the
        floor — every weak match passing 0.3 and every strong one dropped.

        ``status = 'ready'`` is part of the join, not a filter applied afterwards: chunks
        exist for a document whose ingestion has not finished, and a half-ingested document
        answering a search is worse than one that answers nothing, because it looks complete.
        """
        if not base_ids:
            # An empty ``ANY`` array would be a legal query returning nothing, but building it
            # at all means opening a connection to prove what the caller already knows.
            return []

        chunk_row = CHUNK_ROWS[dim]
        distance = chunk_row.embedding.cosine_distance(vector)
        stmt = (
            select(
                DocumentRow.filename,
                chunk_row.content,
                (1 - distance).label("score"),
                DocumentRow.source_run_id,
            )
            .join(DocumentRow, chunk_row.document_id == DocumentRow.id)
            .where(
                DocumentRow.knowledge_base_id.in_([uuid.UUID(base_id) for base_id in base_ids]),
                DocumentRow.status == str(DocumentStatus.READY),
            )
        )
        if workspace_id is not None:
            stmt = stmt.where(chunk_row.workspace_id == workspace_id)
        stmt = stmt.order_by(distance).limit(limit)
        result = await self._session.execute(stmt)
        return [
            Hit(
                document=row.filename,
                score=float(row.score),
                excerpt=row.content,
                source_run_id=str(row.source_run_id) if row.source_run_id is not None else None,
            )
            for row in result
        ]


class RunFeedbackRepository:
    """Persistence for human-in-the-loop run evaluations and corrections."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def get_by_run_id(
        self, run_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> RunFeedbackRow | None:
        stmt = select(RunFeedbackRow).where(RunFeedbackRow.run_id == run_id)
        if workspace_id is not None:
            stmt = stmt.where(RunFeedbackRow.workspace_id == workspace_id)
        result = await self._session.execute(stmt)
        return result.scalars().first()

    async def upsert(
        self,
        run_id: uuid.UUID,
        workspace_id: uuid.UUID,
        rating: RunFeedbackRating | str,
        corrected_output: str | None = None,
        operator_notes: str | None = None,
    ) -> RunFeedbackRow:
        row = await self.get_by_run_id(run_id, workspace_id=workspace_id)
        if row is not None:
            row.rating = str(rating)
            if corrected_output is not None:
                row.corrected_output = corrected_output
            if operator_notes is not None:
                row.operator_notes = operator_notes
            row.updated_at = datetime.now(UTC)
        else:
            row = RunFeedbackRow(
                workspace_id=workspace_id,
                run_id=run_id,
                rating=str(rating),
                corrected_output=corrected_output,
                operator_notes=operator_notes,
            )
            self._session.add(row)
        await self._session.flush()
        return row


class ContactMemoryRepository:
    """Data access for contact-level long-term memories and LGPD purge."""

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(self, **fields: Any) -> ContactMemoryRow:
        if "workspace_id" not in fields:
            fields["workspace_id"] = DEFAULT_WORKSPACE_ID
        row = ContactMemoryRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def get(
        self,
        memory_id: uuid.UUID,
        workspace_id: uuid.UUID | None = None,
        external_contact_id: str | None = None,
    ) -> ContactMemoryRow | None:
        row = await self._session.get(ContactMemoryRow, memory_id)
        if row is None:
            return None
        if workspace_id is not None and row.workspace_id != workspace_id:
            return None
        if external_contact_id is not None and row.external_contact_id != external_contact_id:
            return None
        return row

    def _list_statement(
        self,
        workspace_id: uuid.UUID,
        external_contact_id: str,
        category: str | None = None,
        after: tuple[datetime, uuid.UUID] | None = None,
        limit: int = 50,
    ) -> Any:
        stmt = (
            select(ContactMemoryRow)
            .where(
                ContactMemoryRow.workspace_id == workspace_id,
                ContactMemoryRow.external_contact_id == external_contact_id,
            )
            .order_by(ContactMemoryRow.created_at.desc(), ContactMemoryRow.id.desc())
            .limit(limit + 1)
        )
        if category is not None:
            stmt = stmt.where(ContactMemoryRow.category == category)
        if after is not None:
            stmt = stmt.where(tuple_(ContactMemoryRow.created_at, ContactMemoryRow.id) < after)
        return stmt

    async def list(
        self,
        external_contact_id: str,
        workspace_id: uuid.UUID,
        category: str | None = None,
        after: tuple[datetime, uuid.UUID] | None = None,
        limit: int = 50,
    ) -> ContactMemoryPage:
        stmt = self._list_statement(
            workspace_id=workspace_id,
            external_contact_id=external_contact_id,
            category=category,
            after=after,
            limit=limit,
        )
        result = await self._session.execute(stmt)
        scalars = list(result.scalars())
        return ContactMemoryPage(rows=scalars[:limit], has_more=len(scalars) > limit)

    async def update(
        self,
        row: ContactMemoryRow,
        *,
        fact: str | None = None,
        category: str | None = None,
    ) -> ContactMemoryRow:
        if fact is not None:
            row.fact = fact
        if category is not None:
            row.category = category
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return row

    async def delete(self, row: ContactMemoryRow) -> None:
        await self._session.delete(row)
        await self._session.flush()

    def _purge_statement(self, workspace_id: uuid.UUID, external_contact_id: str) -> Any:
        return delete(ContactMemoryRow).where(
            ContactMemoryRow.workspace_id == workspace_id,
            ContactMemoryRow.external_contact_id == external_contact_id,
        )

    async def delete_all_for_contact(
        self, workspace_id: uuid.UUID, external_contact_id: str
    ) -> int:
        stmt = self._purge_statement(workspace_id, external_contact_id)
        result = await self._session.execute(stmt)
        await self._session.flush()
        return result.rowcount


def to_user(row: UserRow) -> User:
    return User(
        id=row.id,
        email=row.email,
        hashed_password=row.hashed_password,
        name=row.name,
        avatar_url=row.avatar_url,
        created_at=getattr(row, "created_at", None) or datetime.now(UTC),
        updated_at=getattr(row, "updated_at", None) or datetime.now(UTC),
    )


def to_membership(row: WorkspaceMembershipRow) -> WorkspaceMembership:
    return WorkspaceMembership(
        id=row.id,
        user_id=row.user_id,
        workspace_id=row.workspace_id,
        role=WorkspaceRole(row.role),
        created_at=getattr(row, "created_at", None) or datetime.now(UTC),
        updated_at=getattr(row, "updated_at", None) or datetime.now(UTC),
    )


def _first_scalar(result: Any) -> Any | None:
    scalars = result.scalars()
    if hasattr(scalars, "first"):
        return scalars.first()
    elif isinstance(scalars, list) and scalars:
        return scalars[0]
    return None


class UserRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        email: str,
        hashed_password: str | None = None,
        name: str | None = None,
        avatar_url: str | None = None,
        user_id: uuid.UUID | None = None,
    ) -> User:
        row = UserRow(
            id=user_id or uuid.uuid4(),
            email=email.strip().lower(),
            hashed_password=hashed_password,
            name=name,
            avatar_url=avatar_url,
        )
        self._session.add(row)
        await self._session.flush()
        return to_user(row)

    async def get(self, user_id: uuid.UUID) -> User | None:
        row = await self._session.get(UserRow, user_id)
        if not isinstance(row, UserRow):
            return None
        return to_user(row)

    async def get_by_email(self, email: str) -> User | None:
        stmt = select(UserRow).where(UserRow.email == email.strip().lower())
        res = await self._session.execute(stmt)
        row = _first_scalar(res)
        if not isinstance(row, UserRow):
            return None
        return to_user(row)

    async def list(self) -> list[User]:
        stmt = select(UserRow).order_by(UserRow.created_at.asc())
        res = await self._session.execute(stmt)
        return [to_user(r) for r in res.scalars().all()]

    async def update(
        self,
        user_id: uuid.UUID,
        name: str | None = None,
        avatar_url: str | None = None,
    ) -> User | None:
        row = await self._session.get(UserRow, user_id)
        if not isinstance(row, UserRow):
            return None
        if name is not None:
            row.name = name
        if avatar_url is not None:
            row.avatar_url = avatar_url
        await self._session.flush()
        return to_user(row)


class WorkspaceMembershipRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        user_id: uuid.UUID,
        workspace_id: uuid.UUID,
        role: WorkspaceRole = WorkspaceRole.VIEWER,
        membership_id: uuid.UUID | None = None,
    ) -> WorkspaceMembership:
        row = WorkspaceMembershipRow(
            id=membership_id or uuid.uuid4(),
            user_id=user_id,
            workspace_id=workspace_id,
            role=role.value,
        )
        self._session.add(row)
        await self._session.flush()
        return to_membership(row)

    async def get(self, user_id: uuid.UUID, workspace_id: uuid.UUID) -> WorkspaceMembership | None:
        stmt = select(WorkspaceMembershipRow).where(
            WorkspaceMembershipRow.user_id == user_id,
            WorkspaceMembershipRow.workspace_id == workspace_id,
        )
        res = await self._session.execute(stmt)
        row = _first_scalar(res)
        if not isinstance(row, WorkspaceMembershipRow):
            return None
        return to_membership(row)

    async def get_by_id(self, membership_id: uuid.UUID) -> WorkspaceMembership | None:
        row = await self._session.get(WorkspaceMembershipRow, membership_id)
        if not isinstance(row, WorkspaceMembershipRow):
            return None
        return to_membership(row)

    async def list_for_user(self, user_id: uuid.UUID) -> list[WorkspaceMembership]:
        stmt = (
            select(WorkspaceMembershipRow)
            .where(WorkspaceMembershipRow.user_id == user_id)
            .order_by(WorkspaceMembershipRow.created_at.asc())
        )
        res = await self._session.execute(stmt)
        return [to_membership(r) for r in res.scalars().all()]

    async def list_for_workspace(self, workspace_id: uuid.UUID) -> list[WorkspaceMembership]:
        stmt = (
            select(WorkspaceMembershipRow)
            .where(WorkspaceMembershipRow.workspace_id == workspace_id)
            .order_by(WorkspaceMembershipRow.created_at.asc())
        )
        res = await self._session.execute(stmt)
        return [to_membership(r) for r in res.scalars().all()]

    async def list_for_workspace_with_users(
        self, workspace_id: uuid.UUID
    ) -> list[tuple[WorkspaceMembership, User]]:
        stmt = (
            select(WorkspaceMembershipRow, UserRow)
            .join(UserRow, WorkspaceMembershipRow.user_id == UserRow.id)
            .where(WorkspaceMembershipRow.workspace_id == workspace_id)
            .order_by(WorkspaceMembershipRow.created_at.asc())
        )
        res = await self._session.execute(stmt)
        return [(to_membership(m), to_user(u)) for m, u in res.all()]

    async def get_with_user(
        self, membership_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> tuple[WorkspaceMembership, User] | None:
        stmt = (
            select(WorkspaceMembershipRow, UserRow)
            .join(UserRow, WorkspaceMembershipRow.user_id == UserRow.id)
            .where(WorkspaceMembershipRow.id == membership_id)
        )
        if workspace_id is not None:
            stmt = stmt.where(WorkspaceMembershipRow.workspace_id == workspace_id)
        res = await self._session.execute(stmt)
        row = res.first()
        if not row:
            return None
        m, u = row
        return (to_membership(m), to_user(u))

    async def count_admins(self, workspace_id: uuid.UUID) -> int:
        stmt = select(func.count(WorkspaceMembershipRow.id)).where(
            WorkspaceMembershipRow.workspace_id == workspace_id,
            WorkspaceMembershipRow.role == WorkspaceRole.ADMIN.value,
        )
        res = await self._session.execute(stmt)
        return int(res.scalar() or 0)

    async def update_role(
        self, membership_id: uuid.UUID, role: WorkspaceRole
    ) -> WorkspaceMembership | None:
        row = await self._session.get(WorkspaceMembershipRow, membership_id)
        if not isinstance(row, WorkspaceMembershipRow):
            return None
        row.role = role.value
        row.updated_at = datetime.now(UTC)
        await self._session.flush()
        return to_membership(row)

    async def delete(self, membership_id: uuid.UUID) -> bool:
        row = await self._session.get(WorkspaceMembershipRow, membership_id)
        if not isinstance(row, WorkspaceMembershipRow):
            return False
        await self._session.delete(row)
        await self._session.flush()
        return True


def to_architect_session(row: ArchitectSessionRow) -> ArchitectSession:
    return ArchitectSession(
        id=row.id,
        workspace_id=row.workspace_id,
        user_id=row.user_id,
        title=row.title,
        messages=[ArchitectMessage.model_validate(m) for m in row.messages or []],
        draft_yaml=row.draft_yaml,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


class ArchitectSessionRepository:
    """Data access for Solution Architect design sessions (§ADR-0002).

    A session's identity is (id, workspace); every method that takes an id also takes the
    active workspace and returns ``None`` for a row that belongs to another one — the same
    isolation ``ToolRepository`` and ``KnowledgeBaseRepository`` enforce, so that a session
    id leaked into the wrong workspace's request is a 404 rather than a cross-tenant read.
    """

    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        *,
        workspace_id: uuid.UUID,
        title: str,
        user_id: uuid.UUID | None = None,
    ) -> ArchitectSessionRow:
        row = ArchitectSessionRow(
            workspace_id=workspace_id,
            user_id=user_id,
            title=title,
            messages=[],
            draft_yaml=None,
        )
        self._session.add(row)
        await self._session.flush()
        return row

    async def get(
        self, session_id: uuid.UUID, workspace_id: uuid.UUID | None = None
    ) -> ArchitectSessionRow | None:
        row = await self._session.get(ArchitectSessionRow, session_id)
        if row is None:
            return None
        if workspace_id is not None and row.workspace_id != workspace_id:
            return None
        return row

    async def list_for_workspace(self, workspace_id: uuid.UUID) -> list[ArchitectSessionRow]:
        """Every session in the workspace, most recently touched first.

        Ordered by ``updated_at`` rather than ``created_at``: this is the list a developer
        opens to resume a design, and the draft they were last editing — not the one they
        started first — is the one they are looking for.
        """
        stmt = (
            select(ArchitectSessionRow)
            .where(ArchitectSessionRow.workspace_id == workspace_id)
            .order_by(ArchitectSessionRow.updated_at.desc())
        )
        result = await self._session.execute(stmt)
        return list(result.scalars())

    async def update(
        self,
        row: ArchitectSessionRow,
        *,
        title: str | None = None,
        draft_yaml: str | None = None,
        messages: list[dict[str, Any]] | None = None,
    ) -> ArchitectSessionRow:
        if title is not None:
            row.title = title
        if draft_yaml is not None:
            row.draft_yaml = draft_yaml
        if messages is not None:
            row.messages = messages
        await self._session.flush()
        return row

    async def delete(self, row: ArchitectSessionRow) -> None:
        await self._session.delete(row)

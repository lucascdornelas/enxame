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
from datetime import UTC, datetime
from typing import Any

from sqlalchemy import Insert, ScalarSelect, Update, func, insert, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.db.models import AgentRow, AgentToolRow, RunRow, RunStepRow, ToolRow, TriggerRow
from enxame.domain.events import AgentEvent
from enxame.domain.models import Agent, RunStatus, Tool, ToolKind, Trigger, TriggerType

RUN_LIST_LIMIT = 50


def to_tool(row: ToolRow) -> Tool:
    return Tool(
        id=str(row.id),
        kind=ToolKind(row.kind),
        name=row.name,
        description=row.description,
        input_schema=row.input_schema,
        config=row.config,
        enabled=row.enabled,
    )


def to_agent(row: AgentRow) -> Agent:
    return Agent(
        id=str(row.id),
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


class TriggerRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self, agent_id: uuid.UUID | None = None) -> list[TriggerRow]:
        stmt = select(TriggerRow).order_by(TriggerRow.created_at.desc())
        if agent_id is not None:
            stmt = stmt.where(TriggerRow.agent_id == agent_id)
        result = await self._session.execute(stmt)
        return list(result.scalars())

    async def get(self, trigger_id: uuid.UUID) -> TriggerRow | None:
        return await self._session.get(TriggerRow, trigger_id)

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

    async def create(self, **fields: Any) -> TriggerRow:
        """Insert a trigger from named columns. See ``ToolRepository.create`` on ``fields``."""
        row = TriggerRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete(self, row: TriggerRow) -> None:
        await self._session.delete(row)


class ToolRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self) -> list[ToolRow]:
        result = await self._session.execute(select(ToolRow).order_by(ToolRow.created_at.desc()))
        return list(result.scalars())

    async def get(self, tool_id: uuid.UUID) -> ToolRow | None:
        return await self._session.get(ToolRow, tool_id)

    async def existing_ids(self, tool_ids: list[uuid.UUID]) -> set[uuid.UUID]:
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
        result = await self._session.execute(select(ToolRow.id).where(ToolRow.id.in_(tool_ids)))
        return set(result.scalars())

    async def create(self, **fields: Any) -> ToolRow:
        """Insert a tool from named columns.

        The keywords reach the ORM constructor as they are, so what keeps ``id`` and
        ``created_at`` out of a client's reach is the route: it names each column it
        forwards, from a request model that does not carry those fields. Nothing is
        filtered here, and an unknown name raises ``TypeError`` rather than passing
        silently — so a caller that ever splats a request body into this call would be
        handing the client the whole row.
        """
        row = ToolRow(**fields)
        self._session.add(row)
        await self._session.flush()
        return row

    async def delete(self, row: ToolRow) -> None:
        await self._session.delete(row)


def _agent_tool_links(agent_id: uuid.UUID, tool_ids: list[uuid.UUID]) -> list[AgentToolRow]:
    """One link row per distinct tool, in the order the caller listed them.

    The list comes from a request body, and ``agent_tools`` is keyed on
    ``(agent_id, tool_id)`` — so a client that names the same tool twice would otherwise
    violate the primary key at flush time. The route reads that ``IntegrityError`` as a
    name collision and answers "an agent with that name already exists", which is both
    the wrong status to act on and a false statement about the request.

    ``dict.fromkeys`` rather than ``set`` because the order is the operator's: Phase 1 has
    no route that edits an agent, so what is written here is the only record of it.
    """
    return [AgentToolRow(agent_id=agent_id, tool_id=tool_id) for tool_id in dict.fromkeys(tool_ids)]


class AgentRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def list(self) -> list[AgentRow]:
        result = await self._session.execute(select(AgentRow).order_by(AgentRow.created_at.desc()))
        return list(result.scalars())

    async def get_row(self, agent_id: uuid.UUID) -> AgentRow | None:
        return await self._session.get(AgentRow, agent_id)

    async def get_domain(self, agent_id: uuid.UUID) -> Agent | None:
        row = await self.get_row(agent_id)
        return to_agent(row) if row else None

    async def create(self, tool_ids: list[uuid.UUID], **fields: Any) -> AgentRow:
        """Insert an agent and its tool links. See ``ToolRepository.create`` on ``fields``."""
        row = AgentRow(**fields)
        self._session.add(row)
        # Flushed before the links because their foreign key needs the agent's id, which
        # the ORM assigns on insert.
        await self._session.flush()
        self._session.add_all(_agent_tool_links(row.id, tool_ids))
        await self._session.flush()
        # The links were written as rows, not through the relationship, so ``row.tools``
        # is still the empty collection a new instance starts with. Without the refresh
        # the response reports an agent with no tools immediately after creating one with
        # tools — and ``get_domain`` on the same instance would build an agent that can
        # call nothing.
        await self._session.refresh(row)
        return row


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


def _step_insert(run_id: uuid.UUID, event: AgentEvent) -> Insert:
    """Build the single statement that appends ``event`` to a run's history.

    RETURNING the whole row so the assigned ordinal comes back with the insert; reading it
    afterwards would reintroduce the round trip ``_next_ordinal`` exists to avoid.
    """
    return (
        insert(RunStepRow)
        .values(
            run_id=run_id,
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


class RunRepository:
    def __init__(self, session: AsyncSession) -> None:
        self._session = session

    async def create(
        self,
        agent_id: uuid.UUID,
        input_text: str,
        *,
        status: str = "pending",
        error: str | None = None,
        trigger_id: uuid.UUID | None = None,
        idempotency_key: str | None = None,
        parent_run_id: uuid.UUID | None = None,
        chain_depth: int = 0,
    ) -> RunRow:
        """Insert a run. Everything past ``input_text`` is a trigger's business.

        ``status`` is a parameter because one caller needs a run that is born finished: a
        chained link whose target agent is paused is recorded as ``failed`` rather than
        skipped, so the broken pipeline stays visible in the history instead of ending in
        silence. ``finished_at`` follows from it rather than being passed alongside — a run
        created in a terminal state has already ended, and letting the two be set
        independently is how a finished run acquires a null end time.
        """
        row = RunRow(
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

    async def get(self, run_id: uuid.UUID) -> RunRow | None:
        return await self._session.get(RunRow, run_id)

    async def list(self, agent_id: uuid.UUID | None = None) -> list[RunRow]:
        stmt = select(RunRow).order_by(RunRow.created_at.desc()).limit(RUN_LIST_LIMIT)
        # ``is not None`` rather than truthiness: a UUID is always truthy, so the two agree
        # today, and only one of them says what the filter means.
        if agent_id is not None:
            stmt = stmt.where(RunRow.agent_id == agent_id)
        result = await self._session.execute(stmt)
        return list(result.scalars())

    async def claim(self, run_id: uuid.UUID) -> bool:
        """Take ownership of a pending run, reporting whether this caller got it.

        ``False`` is not an error and writes nothing: the run is already running, already
        finished, or gone. The caller's only correct response is to stop.
        """
        result = await self._session.execute(_claim_update(run_id))
        return result.rowcount == 1

    async def abandon(self, run_id: uuid.UUID, error: str) -> bool:
        """Fail a run that never reached a worker, reporting whether this caller did it.

        ``False`` means the run is no longer pending — a worker took it after all — and the
        caller's only correct response is to leave it alone.
        """
        result = await self._session.execute(_abandon_update(run_id, error))
        return result.rowcount == 1

    async def finish(
        self, run: RunRow, status: str, output: str | None = None, error: str | None = None
    ) -> None:
        run.status = status
        run.output = output
        run.error = error
        run.finished_at = datetime.now(UTC)
        await self._session.flush()

    async def accumulate_usage(self, run: RunRow, event: AgentEvent) -> None:
        run.input_tokens += event.usage.input_tokens
        run.output_tokens += event.usage.output_tokens
        run.cache_read_tokens += event.usage.cache_read_tokens
        # ``max`` rather than assignment: events from one iteration arrive interleaved with
        # the tool results of the previous one, which carry the older number.
        run.iterations = max(run.iterations, event.iteration)
        await self._session.flush()

    async def add_step(self, run_id: uuid.UUID, event: AgentEvent) -> RunStepRow:
        result = await self._session.scalars(_step_insert(run_id, event))
        return result.one()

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

"""Tests for the parts of the data-access layer that need no database.

Two kinds of thing live in ``db.repositories``, and only one of them is testable here.
The translation functions and the statement builders are ordinary functions over ORM
objects: a declarative instance can be constructed unattached — no session, no engine, no
connection — and a statement can be compiled against the postgresql dialect without one
either. Everything that takes an ``AsyncSession`` is left to the integration suite that
arrives with the compose file, because the guarantees those methods make are guarantees
about Postgres — a unique constraint rejecting a duplicate, a foreign key refusing a
delete — and a session double would report them as held while testing nothing.

The rows built here are deliberately unflushed. Column defaults (``enabled=True``,
``provider_params={}``) are applied by the INSERT, so an in-memory row carries ``None``
wherever the caller did not, which is why each row below names every field its assertion
depends on.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

from sqlalchemy.dialects import postgresql

from enxame.db.models import (
    AgentRow,
    AgentSubagentRow,
    ArchitectSessionRow,
    ThreadMessageRow,
    ThreadRow,
    ToolRow,
)
from enxame.db.repositories import (
    ArchitectSessionRepository,
    RunRepository,
    ThreadRepository,
    _abandon_update,
    _agent_tool_links,
    _claim_update,
    _step_insert,
    to_agent,
    to_architect_session,
    to_thread,
    to_thread_message,
    to_tool,
)
from enxame.domain.events import AgentEvent, StepType
from enxame.domain.models import (
    ArchitectMessageRole,
    MessageDirection,
    MessageRole,
    ThreadStatus,
    ToolKind,
)

SCHEMA: dict[str, Any] = {
    "type": "object",
    "properties": {"order_id": {"type": "string"}},
    "required": ["order_id"],
}
CONFIG: dict[str, Any] = {"method": "GET", "url_template": "https://api.x.com/o/{order_id}"}


def make_tool_row(name: str = "get_order", *, enabled: bool = True, **overrides: Any) -> ToolRow:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "kind": "http",
        "name": name,
        "description": "Looks up an order.",
        "input_schema": SCHEMA,
        "config": CONFIG,
        "enabled": enabled,
    }
    fields.update(overrides)
    return ToolRow(**fields)


def make_agent_row(**overrides: Any) -> AgentRow:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": "support",
        "objective": "Answer questions about orders.",
        "guidance": "Be brief.",
        "provider": "anthropic",
        "model": "claude-opus-5",
        "provider_params": {"temperature": 0.2},
        "max_iterations": 8,
        "status": "active",
        "paused_reason": None,
        "tools": [],
    }
    fields.update(overrides)
    return AgentRow(**fields)


def test_to_tool_maps_every_column() -> None:
    """The row's uuid reaches the domain as a string, and the kind as the enum."""
    row = make_tool_row()

    tool = to_tool(row)

    assert tool.id == str(row.id)
    assert tool.kind is ToolKind.HTTP
    assert tool.name == "get_order"
    assert tool.description == "Looks up an order."
    assert tool.input_schema == SCHEMA
    assert tool.config == CONFIG
    assert tool.enabled is True


def test_to_tool_preserves_a_disabled_tool() -> None:
    """Translating a disabled tool is allowed; the tool-test route runs one on purpose."""
    assert to_tool(make_tool_row(enabled=False)).enabled is False


def test_to_agent_maps_every_column() -> None:
    row = make_agent_row()

    agent = to_agent(row)

    assert agent.id == str(row.id)
    assert agent.name == "support"
    assert agent.objective == "Answer questions about orders."
    assert agent.guidance == "Be brief."
    assert agent.provider == "anthropic"
    assert agent.model == "claude-opus-5"
    assert agent.provider_params == {"temperature": 0.2}
    assert agent.max_iterations == 8
    assert agent.status == "active"
    assert agent.paused_reason is None


def make_subagent_link(alias: str = "pesquisa") -> AgentSubagentRow:
    """A link row with the far side already attached, as ``selectin`` leaves it."""
    row = AgentSubagentRow(
        coordinator_id=uuid.uuid4(),
        subagent_id=uuid.uuid4(),
        alias=alias,
        task_hint="Looks a supplier up in the registry.",
    )
    row.subagent = make_agent_row(name=f"sub-{alias}", objective="Look things up.")
    return row


def test_to_agent_carries_the_agents_it_may_delegate_to() -> None:
    """The alias and the hint travel with the agent, because the tool is built from all three.

    A translation that handed back only the agents would drop the two strings the model reads
    to choose between them — and `delegate_to_<alias>` would have no name.
    """
    row = make_agent_row()
    row.subagents = [make_subagent_link()]

    agent = to_agent(row)

    assert [sub.alias for sub in agent.subagents] == ["pesquisa"]
    assert agent.subagents[0].task_hint.startswith("Looks a supplier up")
    # The whole agent, not an id: the runtime runs its graph from what is here.
    assert agent.subagents[0].agent.name == "sub-pesquisa"
    assert agent.subagents[0].agent.objective == "Look things up."


def test_to_agent_of_an_agent_with_no_subagents_is_an_empty_list() -> None:
    # The ordinary case, and it is what decides whether any delegation tool is built at all.
    assert to_agent(make_agent_row()).subagents == []


def test_to_agent_translates_an_archived_row() -> None:
    """``archived`` is a status the domain has to be able to hold, not only a column value.

    Every path that *runs* an agent comes through here: ``DbRunStore.load`` translates the row
    before the executor ever sees it. So a run already queued when somebody archives the agent
    arrives at this function — and a domain model that will not hold the word turns that into
    a Pydantic ``ValidationError`` recorded on the run, in place of the ``agent_archived`` the
    gate in ``RunExecutor`` was written to record. That gate is unreachable from the worker
    until this passes: ``to_agent`` cannot produce an archived agent for it to refuse.
    """
    agent = to_agent(make_agent_row(status="archived"))

    assert agent.status == "archived"


def test_to_agent_drops_disabled_tools() -> None:
    """A tool an operator switched off must not reach the agent that would call it.

    This is the whole effect of ``enabled``: the link row survives, so the agent still
    lists the tool, but nothing binds it to a chat model until it is switched back on.
    """
    row = make_agent_row(
        tools=[make_tool_row("live_one"), make_tool_row("switched_off", enabled=False)]
    )

    agent = to_agent(row)

    assert [tool.name for tool in agent.tools] == ["live_one"]


def test_to_agent_keeps_the_order_of_the_remaining_tools() -> None:
    row = make_agent_row(
        tools=[make_tool_row("first"), make_tool_row("gone", enabled=False), make_tool_row("last")]
    )

    assert [tool.name for tool in to_agent(row).tools] == ["first", "last"]


def test_to_agent_survives_a_row_whose_defaults_have_not_been_applied() -> None:
    """``provider_params`` is ``None`` until the INSERT applies the column default.

    The domain model rejects ``None`` for a mapping, so without the fallback an agent
    read before its defaults landed would fail validation rather than come back with the
    empty mapping the default was going to produce.
    """
    row = make_agent_row(provider_params=None)

    assert to_agent(row).provider_params == {}


def test_agent_tool_links_drops_a_repeated_tool() -> None:
    """``agent_tools`` is keyed on ``(agent_id, tool_id)``, and the list is client input.

    Left as sent, the duplicate breaks the primary key at flush time and the route reports
    it as a name collision — a 409 about something the request never said.
    """
    agent_id = uuid.uuid4()
    tool_id = uuid.uuid4()

    links = _agent_tool_links(agent_id, [tool_id, tool_id])

    assert [link.tool_id for link in links] == [tool_id]
    assert [link.agent_id for link in links] == [agent_id]


def test_agent_tool_links_keeps_the_order_the_operator_chose() -> None:
    # Fixed, and listed out of ascending order, so that de-duplicating through anything
    # that reorders — a set, a sort — is caught rather than caught one time in six.
    first = uuid.UUID("0192f0c0-0000-7000-8000-000000000003")
    second = uuid.UUID("0192f0c0-0000-7000-8000-000000000001")
    third = uuid.UUID("0192f0c0-0000-7000-8000-000000000002")

    links = _agent_tool_links(uuid.uuid4(), [first, second, first, third])

    assert [link.tool_id for link in links] == [first, second, third]


def compiled_step_insert(run_id: uuid.UUID, event: AgentEvent) -> Any:
    """Compile the insert against postgresql, the only dialect this schema targets."""
    return _step_insert(run_id, event).compile(dialect=postgresql.dialect())


def make_event(**overrides: Any) -> AgentEvent:
    fields: dict[str, Any] = {
        "type": StepType.TOOL_CALL,
        "iteration": 3,
        "payload": {"tool_name": "get_order"},
        "duration_ms": 42,
    }
    fields.update(overrides)
    return AgentEvent(**fields)


def test_step_insert_computes_the_ordinal_inside_the_statement() -> None:
    """No caller supplies an ordinal: one statement reads the maximum and writes past it.

    The read-then-write version costs a round trip per step, and a run emits a step per
    model reply and per tool result. Asserted on the compiled SQL because there is no
    Postgres here — what this pins down is that the value is computed by the database,
    not that two writers cannot still collide. Nothing but ``uq_run_steps_ordinal``
    prevents that.
    """
    compiled = compiled_step_insert(uuid.uuid4(), make_event())
    sql = str(compiled).lower()

    assert "max(run_steps.ordinal)" in sql
    assert "coalesce" in sql
    assert "ordinal" not in compiled.params


def test_step_insert_scopes_the_ordinal_to_one_run() -> None:
    """Each run numbers its steps from 1; an unscoped maximum would number them globally."""
    run_id = uuid.uuid4()

    compiled = compiled_step_insert(run_id, make_event())

    # Two binds carry the same value: the column being written and the subquery's filter.
    # The second is the one under test, so the assertion counts them.
    assert list(compiled.params.values()).count(run_id) == 2


def test_step_insert_returns_the_stored_row() -> None:
    """The assigned ordinal comes back with the insert rather than in a follow-up select."""
    sql = str(compiled_step_insert(uuid.uuid4(), make_event())).lower()

    assert "returning" in sql
    assert "run_steps.ordinal" in sql.split("returning", 1)[1]


def test_step_insert_carries_the_event() -> None:
    compiled = compiled_step_insert(uuid.uuid4(), make_event())

    assert compiled.params["iteration"] == 3
    assert compiled.params["type"] == "tool_call"
    assert compiled.params["payload"] == {"tool_name": "get_order"}
    assert compiled.params["duration_ms"] == 42


class CapturingSession:
    """A session that answers nothing and keeps the statement it was handed.

    The exception to this module's rule about ``AsyncSession``: what is asserted below is
    the statement ``list_steps`` builds, which is this repository's own decision, not
    Postgres's behaviour.
    """

    def __init__(self) -> None:
        self.statements: list[Any] = []

    async def execute(self, statement: Any) -> Any:
        self.statements.append(statement)

        class Result:
            def scalars(self) -> list[Any]:
                return []

        return Result()


async def compiled_list_steps(after: int) -> Any:
    session = CapturingSession()
    await RunRepository(session).list_steps(uuid.uuid4(), after)  # type: ignore[arg-type]
    return session.statements[0].compile(dialect=postgresql.dialect())


async def test_list_steps_reads_a_whole_run_by_default() -> None:
    """Every caller before the SSE stream wants all of it, and asks for it by asking."""
    compiled = await compiled_list_steps(0)

    assert list(compiled.params.values()).count(0) == 1
    assert "order by run_steps.ordinal" in str(compiled).lower()


async def test_list_steps_takes_a_cursor_rather_than_an_offset() -> None:
    """The SSE stream reads the tail twice — to resume a client, and to flush at the end.

    Filtered in the statement rather than by discarding rows afterwards: both reads are the
    end of a history that may be long, and the point of them is to be cheap. An ordinal is
    the right cursor because it is assigned by the INSERT and never reused, so a client
    holding step 7 asks for what came after 7 and cannot be shifted by a row that was
    rejected by ``uq_run_steps_ordinal`` or deleted — which is exactly what an OFFSET of 7
    would be.
    """
    compiled = await compiled_list_steps(7)
    sql = str(compiled).lower()

    assert "run_steps.ordinal > " in sql
    assert "offset" not in sql
    assert 7 in compiled.params.values()


def compiled_claim_update(run_id: uuid.UUID) -> Any:
    return _claim_update(run_id).compile(dialect=postgresql.dialect())


def test_claim_only_matches_a_run_that_is_still_pending() -> None:
    """The predicate is the guard, and dropping it is the whole defect it prevents.

    Without ``status = 'pending'`` in the WHERE clause the statement starts any run it is
    pointed at, including one already halfway through — which is what a redelivered Celery
    task is: a second worker that would append a second history to the same run and pay
    the provider for it twice. Asserted on the compiled SQL because there is no Postgres
    here; that exactly one of two concurrent claims wins is the database's guarantee, and
    it is asserted against a real one in the integration suite the compose file brings.
    """
    compiled = compiled_claim_update(uuid.uuid4())

    where = str(compiled).lower().split("where", 1)[1]
    assert "runs.status" in where
    assert "pending" in compiled.params.values()


def test_claim_starts_the_run_in_the_same_statement_that_guards_it() -> None:
    """One statement, not a select followed by an update: two can both pass a select."""
    compiled = compiled_claim_update(uuid.uuid4())
    sql = str(compiled).lower()

    assert sql.startswith("update runs set")
    assert compiled.params["status"] == "running"
    assert compiled.params["started_at"].tzinfo is not None


def test_claim_is_scoped_to_one_run() -> None:
    run_id = uuid.uuid4()

    assert run_id in compiled_claim_update(run_id).params.values()


def compiled_abandon_update(run_id: uuid.UUID, error: str = "not queued") -> Any:
    return _abandon_update(run_id, error).compile(dialect=postgresql.dialect())


def test_abandon_only_matches_a_run_that_is_still_pending() -> None:
    """Its caller is a route whose publish raised — which can happen after the broker took it.

    Unconditional, the statement would overwrite a run a worker is already executing, and
    the operator would read ``failed`` about a run that is about to succeed. The predicate
    is the same one ``claim`` uses, for the same reason: the question and the write have to
    be one statement.
    """
    compiled = compiled_abandon_update(uuid.uuid4())

    where = str(compiled).lower().split("where", 1)[1]
    assert "runs.status" in where
    assert "pending" in compiled.params.values()


def test_abandon_ends_the_run_rather_than_starting_it() -> None:
    """Straight to ``failed``, with the reason stored where an operator will look for it.

    Not via ``claim`` and ``finish``: the run never started, and the ``started_at`` that
    route would write is a time at which nothing happened.
    """
    compiled = compiled_abandon_update(uuid.uuid4(), "the broker did not accept it")

    assert compiled.params["status"] == "failed"
    assert compiled.params["error"] == "the broker did not accept it"
    assert compiled.params["finished_at"].tzinfo is not None
    assert "started_at" not in compiled.params


def test_step_insert_records_the_step_type_as_plain_text() -> None:
    """``StepType`` is a ``StrEnum``; the column stores its value, not ``StepType.TEXT``.

    Both halves matter. The value is what a reader of ``run_steps.type`` gets, and it
    would become ``"StepType.TEXT"`` the day the enum stops deriving from ``str``. The
    exact type is what keeps a domain object from reaching the driver: it works today only
    because a ``StrEnum`` *is* a ``str``, which is a property of the domain, not a promise
    this layer is entitled to make.
    """
    compiled = compiled_step_insert(uuid.uuid4(), make_event(type=StepType.TEXT))

    assert compiled.params["type"] == "text"
    assert type(compiled.params["type"]) is str


def test_to_thread_maps_every_column() -> None:
    now = datetime(2026, 9, 13, 12, 0, tzinfo=UTC)
    row = ThreadRow(
        id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        channel_id=uuid.uuid4(),
        external_contact_id="5511999998888",
        contact_metadata={"name": "Ana"},
        status="open",
        last_message_at=now,
        created_at=now,
        updated_at=now,
    )

    thread = to_thread(row)

    assert thread.id == row.id
    assert thread.workspace_id == row.workspace_id
    assert thread.channel_id == row.channel_id
    assert thread.external_contact_id == "5511999998888"
    assert thread.contact_metadata == {"name": "Ana"}
    assert thread.status is ThreadStatus.OPEN
    assert thread.last_message_at == now
    assert thread.created_at == now
    assert thread.updated_at == now


def test_to_thread_message_maps_every_column() -> None:
    now = datetime(2026, 9, 13, 12, 0, tzinfo=UTC)
    row = ThreadMessageRow(
        id=uuid.uuid4(),
        thread_id=uuid.uuid4(),
        workspace_id=uuid.uuid4(),
        channel_id=uuid.uuid4(),
        direction="inbound",
        external_message_id="wamid.123",
        role="user",
        content="Olá",
        media_urls=["https://example.com/img.png"],
        run_id=None,
        created_at=now,
    )

    msg = to_thread_message(row)

    assert msg.id == row.id
    assert msg.thread_id == row.thread_id
    assert msg.workspace_id == row.workspace_id
    assert msg.channel_id == row.channel_id
    assert msg.direction is MessageDirection.INBOUND
    assert msg.external_message_id == "wamid.123"
    assert msg.role is MessageRole.USER
    assert msg.content == "Olá"
    assert msg.media_urls == ["https://example.com/img.png"]
    assert msg.run_id is None
    assert msg.created_at == now


async def test_list_messages_orders_by_created_at_desc() -> None:
    session = CapturingSession()
    thread_id = uuid.uuid4()
    await ThreadRepository(session).list_messages(thread_id, limit=25)  # type: ignore[arg-type]
    compiled = session.statements[0].compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()

    assert "order by thread_messages.created_at desc" in sql
    assert (
        "limit 25" in sql or compiled.params.get("param_1") == 25 or 25 in compiled.params.values()
    )


def make_architect_session_row(**overrides: Any) -> ArchitectSessionRow:
    now = datetime(2026, 9, 19, 12, 0, tzinfo=UTC)
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "workspace_id": uuid.uuid4(),
        "user_id": uuid.uuid4(),
        "title": "Support triage design",
        "messages": [{"role": "user", "content": "I need a triage flow"}],
        "draft_yaml": None,
        "created_at": now,
        "updated_at": now,
    }
    fields.update(overrides)
    return ArchitectSessionRow(**fields)


def test_to_architect_session_maps_every_column() -> None:
    row = make_architect_session_row()

    session = to_architect_session(row)

    assert session.id == row.id
    assert session.workspace_id == row.workspace_id
    assert session.user_id == row.user_id
    assert session.title == "Support triage design"
    assert session.draft_yaml is None
    assert session.created_at == row.created_at
    assert session.updated_at == row.updated_at
    assert len(session.messages) == 1
    assert session.messages[0].role is ArchitectMessageRole.USER
    assert session.messages[0].content == "I need a triage flow"


def test_to_architect_session_tolerates_no_user() -> None:
    """A session started without an author is still readable — see the row's docstring."""
    row = make_architect_session_row(user_id=None)

    assert to_architect_session(row).user_id is None


def test_to_architect_session_defaults_an_empty_history() -> None:
    row = make_architect_session_row(messages=[])

    assert to_architect_session(row).messages == []


async def test_list_for_workspace_orders_by_updated_at_desc() -> None:
    """The drawer resumes the draft last touched, not the one started first."""
    session = CapturingSession()
    workspace_id = uuid.uuid4()
    await ArchitectSessionRepository(session).list_for_workspace(workspace_id)  # type: ignore[arg-type]
    compiled = session.statements[0].compile(dialect=postgresql.dialect())
    sql = str(compiled).lower()

    assert "order by architect_sessions.updated_at desc" in sql
    assert workspace_id in compiled.params.values()


class GetOnlySession:
    """A session that answers ``get`` with a fixed row, for the workspace guard on it."""

    def __init__(self, row: ArchitectSessionRow | None) -> None:
        self._row = row

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any:
        return self._row


async def test_get_is_scoped_to_the_workspace_the_session_belongs_to() -> None:
    """A session id from another workspace must not be readable — the isolation the ticket
    asks for, and the reason ``get`` takes ``workspace_id`` at all rather than only an id."""
    row = make_architect_session_row(workspace_id=uuid.uuid4())
    session = GetOnlySession(row)

    found = await ArchitectSessionRepository(session).get(  # type: ignore[arg-type]
        row.id, workspace_id=row.workspace_id
    )
    not_found = await ArchitectSessionRepository(session).get(  # type: ignore[arg-type]
        row.id, workspace_id=uuid.uuid4()
    )

    assert found is row
    assert not_found is None

"""What the tick does with a session: the ordering, and the failures it has to survive.

The arithmetic is tested in ``test_trigger_scheduler``; what is left here is the part with
consequences — that a due trigger's ``next_run_at`` moves forward and is *committed before*
anything is fired, that one broken trigger does not stop the others, and that the sweep's
cutoff is generous enough not to end a run that is still going.

The concurrency claim these depend on — that ``FOR UPDATE SKIP LOCKED`` really lets exactly
one of two overlapping ticks take a due trigger — is a claim about PostgreSQL and lives in
``tests/integration/test_tick.py``.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import Select, Update

from enxame.db.models import AgentRow, TriggerRow
from enxame.services.trigger_scheduler import (
    ORPHAN_CUTOFF_MULTIPLIER,
    run_due_schedules,
    sweep_orphan_runs,
    sweep_stuck_documents,
)

AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
NOW = datetime(2026, 8, 13, 11, 0, 30, tzinfo=UTC)


def make_agent_row(status: str = "active") -> AgentRow:
    row = AgentRow(
        id=AGENT_ID,
        name="reporter",
        objective="Summarise yesterday's orders.",
        guidance=None,
        provider="google",
        model="gemini-3.5-flash",
        provider_params={},
        max_iterations=15,
        status=status,
        paused_reason=None,
        tools=[],
    )
    row.created_at = datetime(2026, 8, 13, tzinfo=UTC)
    return row


def make_cron_row(**overrides: Any) -> TriggerRow:
    fields: dict[str, Any] = {
        "id": uuid.uuid4(),
        "name": "daily report",
        "type": "cron",
        "agent_id": AGENT_ID,
        "input_template": "Summarise yesterday.",
        "cron_expression": "0 8 * * *",
        "timezone": "America/Sao_Paulo",
        "enabled": True,
        "next_run_at": datetime(2026, 8, 13, 11, 0, tzinfo=UTC),
    }
    return TriggerRow(**(fields | overrides))


class FakeResult:
    def __init__(self, rows: list[Any] | None = None, rowcount: int = 0) -> None:
        self._rows = rows or []
        self.rowcount = rowcount

    def scalars(self) -> FakeResult:
        return self

    def first(self) -> Any:
        return self._rows[0] if self._rows else None

    def one(self) -> Any:
        return self._rows[0]

    def __iter__(self) -> Any:
        return iter(self._rows)


class FakeSession:
    def __init__(self, *, due: list[TriggerRow] | None = None, swept: int = 0) -> None:
        self._due = due or []
        self._swept = swept
        self.agent = make_agent_row()
        self.calls: list[str] = []
        self.added: list[Any] = []
        self.updates: list[Update] = []
        self.selects: list[Select] = []

    async def execute(self, statement: Any) -> FakeResult:
        if isinstance(statement, Update):
            self.calls.append("sweep")
            self.updates.append(statement)
            return FakeResult(rowcount=self._swept)
        self.selects.append(statement)
        self.calls.append("select_due")
        return FakeResult(list(self._due))

    async def scalars(self, statement: Any) -> FakeResult:
        self.calls.append("add_step")
        return FakeResult([statement.compile().params])

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any:
        return self.agent

    def add(self, row: Any) -> None:
        self.added.append(row)

    async def flush(self) -> None:
        self.calls.append("flush")

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")


def publisher(session: FakeSession) -> Any:
    async def publish(run_id: str) -> None:
        session.calls.append("publish")

    return publish


async def test_a_due_trigger_fires_and_its_schedule_moves_forward():
    trigger = make_cron_row()
    session = FakeSession(due=[trigger])

    fired = await run_due_schedules(session, publish=publisher(session), now=NOW)

    assert fired == 1
    assert trigger.last_run_at == NOW
    # 08:00 São Paulo the following day, which is 11:00 UTC.
    assert trigger.next_run_at == datetime(2026, 8, 14, 11, 0, tzinfo=UTC)


async def test_the_schedule_is_committed_before_anything_is_fired():
    # ``claim_due`` holds a row lock only until this transaction ends, and ``fire`` commits.
    # Moving the schedule forward and committing first is what stops an overlapping tick
    # from picking up the triggers this one has not reached yet — the lock cannot do it,
    # because firing releases the lock halfway down the list.
    session = FakeSession(due=[make_cron_row(), make_cron_row()])

    await run_due_schedules(session, publish=publisher(session), now=NOW)

    assert session.calls.index("commit") < session.calls.index("publish")


async def test_nothing_due_writes_nothing():
    session = FakeSession(due=[])

    assert await run_due_schedules(session, publish=publisher(session), now=NOW) == 0
    assert "commit" not in session.calls


async def test_a_trigger_whose_schedule_cannot_be_computed_is_disabled_rather_than_retried():
    # A zone withdrawn by a tzdata update is the realistic way a stored-valid trigger stops
    # being computable. Left enabled it would be due for ever and take this branch every
    # minute; disabled, it shows up in the interface as something to fix.
    broken = make_cron_row(timezone="Mars/Olympus_Mons")
    session = FakeSession(due=[broken])

    fired = await run_due_schedules(session, publish=publisher(session), now=NOW)

    assert fired == 0
    assert broken.enabled is False


async def test_one_broken_trigger_does_not_stop_the_others():
    broken = make_cron_row(cron_expression="not a cron expression")
    healthy = make_cron_row()
    session = FakeSession(due=[broken, healthy])

    fired = await run_due_schedules(session, publish=publisher(session), now=NOW)

    assert fired == 1
    assert healthy.next_run_at == datetime(2026, 8, 14, 11, 0, tzinfo=UTC)


async def test_a_trigger_pointing_at_a_paused_agent_still_advances_its_schedule():
    # The refusal is about this occurrence, not about the schedule. Leaving ``next_run_at``
    # behind would make the trigger due on every tick for as long as the agent stays paused.
    trigger = make_cron_row()
    session = FakeSession(due=[trigger])
    session.agent = make_agent_row(status="paused")

    fired = await run_due_schedules(session, publish=publisher(session), now=NOW)

    assert fired == 0
    assert trigger.next_run_at == datetime(2026, 8, 14, 11, 0, tzinfo=UTC)
    assert "publish" not in session.calls


async def test_the_sweep_reaches_back_two_soft_time_limits():
    # One would be wrong: a run *at* the limit is still alive and about to record its own
    # outcome, because the soft limit raises inside the task and the executor writes a
    # terminal state. Marking it failed from here would race that write.
    session = FakeSession(swept=2)

    swept = await sweep_orphan_runs(session, now=NOW, soft_time_limit=600)

    assert swept == 2
    (statement,) = session.updates
    compiled = statement.compile()
    assert compiled.params["error"] == "worker_lost"
    assert compiled.params["status"] == "failed"


async def test_the_sweep_cutoff_is_computed_from_the_clock_it_was_given():
    session = FakeSession()

    await sweep_orphan_runs(session, now=NOW, soft_time_limit=300)

    (statement,) = session.updates
    cutoff = statement.compile().params["started_at_1"]
    assert cutoff == NOW - timedelta(seconds=ORPHAN_CUTOFF_MULTIPLIER * 300)


async def test_a_document_stuck_in_processing_is_swept_too():
    """The fourth item on the phase 3 verification's list, and the same shape as the runs.

    A worker killed mid-ingestion leaves its document in ``processing`` for ever: the claim
    takes a document from ``pending`` and nothing else, so no redelivery reclaims it and
    nothing sweeps it. The runs gained a sweep in Phase 2; the documents did not, and the
    only recovery was to upload the file again — which nothing on the screen said.
    """
    session = FakeSession(swept=1)

    swept = await sweep_stuck_documents(session, now=NOW, soft_time_limit=1800)

    assert swept == 1
    (statement,) = session.updates
    compiled = statement.compile()
    assert compiled.params["status"] == "failed"
    assert compiled.params["error"] == "worker_lost"


async def test_the_document_sweep_reaches_back_two_ingestion_limits():
    """Two, like the runs, and for the same reason: a document *at* the limit is still being
    embedded and about to record its own outcome."""
    session = FakeSession()

    await sweep_stuck_documents(session, now=NOW, soft_time_limit=1800)

    (statement,) = session.updates
    cutoff = statement.compile().params["created_at_1"]
    assert cutoff == NOW - timedelta(seconds=ORPHAN_CUTOFF_MULTIPLIER * 1800)


async def test_an_idle_document_sweep_writes_nothing_and_says_nothing():
    session = FakeSession(swept=0)

    assert await sweep_stuck_documents(session, now=NOW, soft_time_limit=1800) == 0

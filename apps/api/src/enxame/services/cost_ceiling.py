"""Applying the monthly ceiling to an agent, after one of its runs has finished (§5.5).

**Where this runs, and why there.** At the end of ``tasks.runs.execute_run``, after the
chaining and the memory update have been published. The run is committed and terminal before
this service is called, which is what makes the rule below safe.

**Nothing here may fail a run.** The work is done and paid for by the time anyone asks what
it cost; letting a bookkeeping error out would trade the work for the report. It is the same
asymmetry ``RunExecutor._publish`` states about the event bus and §5.6 states about a failed
memory update — so every exception is caught, logged, and answered with ``UNKNOWN``. The
ceiling is then late by one run, which is a bounded loss; the run is not.

**One query, not two, for an agent with no ceiling.** Most agents have none and every run of
every one of them arrives here. The cap is read first and the month is summed only if there
is something to compare it against.

**The granularity is one run**, which ``domain.governance`` states and which is worth
repeating where the writing happens: a single run can carry the month past the line rather
than up to it. A ceiling that holds to within one run's spend is what this buys.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from decimal import Decimal
from enum import StrEnum
from typing import Protocol, runtime_checkable

import structlog

from enxame.domain.governance import CapVerdict, evaluate_cap, month_window
from enxame.domain.models import AGENT_ACTIVE

logger = structlog.get_logger(__name__)


class CeilingOutcome(StrEnum):
    """What this service did, named so a caller and a test can tell the cases apart.

    ``WITHIN`` and ``NO_CEILING`` both mean "nothing was written" and are still distinct: one
    is an agent under its budget, the other an agent with no budget, and only the first is a
    number worth watching.
    """

    NO_CEILING = "no_ceiling"
    WITHIN = "within"
    WARNED = "warned"
    PAUSED = "paused"
    NOT_ACTIVE = "not_active"
    UNKNOWN = "unknown"


@runtime_checkable
class CapStore(Protocol):
    """What this service needs storage to do. The port, named where it is used.

    ``runtime_checkable`` like every protocol in ``domain.protocols`` and for the same
    reason: nothing imports this class, so drift between it and the implementation the worker
    actually runs is invisible until a ceiling silently stops being applied.
    """

    async def cap_state(
        self, agent_id: uuid.UUID
    ) -> tuple[Decimal | None, str, str | None, str | None]:
        """``(cap, status, warned_month, override_month)`` — one read, four answers.

        One call rather than four because they are read together and decided together, and
        because two reads could see an agent somebody paused in between.
        """
        ...

    async def month_to_date_cents(
        self, agent_id: uuid.UUID, start: datetime, end: datetime
    ) -> Decimal: ...

    async def pause_for_cost(self, agent_id: uuid.UUID, month: str) -> None:
        """Pause the agent, recording the reason and the month it was over."""
        ...

    async def mark_warned(self, agent_id: uuid.UUID, month: str) -> None: ...


async def apply_cost_ceiling(
    store: CapStore, agent_id: uuid.UUID, *, now: datetime
) -> CeilingOutcome:
    """Read this month's spend against the agent's ceiling, and act on the difference.

    ``now`` is injected rather than read from the clock so the month boundary is testable and
    so a caller that already knows the instant does not disagree with this one about which
    month a run at 23:59:59 belongs to.
    """
    try:
        cap, status, warned_month, override_month = await store.cap_state(agent_id)
        if cap is None:
            return CeilingOutcome.NO_CEILING
        if status != AGENT_ACTIVE:
            # Pausing a paused agent would overwrite the reason somebody else wrote, and an
            # archived one is not going to run whatever is decided here.
            return CeilingOutcome.NOT_ACTIVE

        month, start, end = month_window(now)
        spent = await store.month_to_date_cents(agent_id, start, end)
        verdict = evaluate_cap(
            spent=spent,
            cap=cap,
            month=month,
            warned_month=warned_month,
            override_month=override_month,
        )

        if verdict is CapVerdict.PAUSE:
            await store.pause_for_cost(agent_id, month)
            logger.warning(
                "agent.cost_cap_reached",
                agent_id=str(agent_id),
                month=month,
                spent_cents=str(spent),
                cap_cents=str(cap),
            )
            return CeilingOutcome.PAUSED

        if verdict is CapVerdict.WARN:
            await store.mark_warned(agent_id, month)
            logger.warning(
                "agent.cost_cap_warning",
                agent_id=str(agent_id),
                month=month,
                spent_cents=str(spent),
                cap_cents=str(cap),
            )
            return CeilingOutcome.WARNED

        return CeilingOutcome.WITHIN
    # Blind on purpose: the run is finished and committed by the time this service is
    # called, and a report about it must never be able to fail it.
    except Exception:
        logger.exception("agent.cost_ceiling_failed", agent_id=str(agent_id))
        return CeilingOutcome.UNKNOWN

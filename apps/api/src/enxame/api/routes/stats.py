"""What ran this month, and what it cost (F4.4).

One route, and the shape of it is the decision. The spec asks for a "dashboard of runs and
cost"; what makes that answerable in one query is fixing the window to a **month**, because
that is the period the ceiling is defined over (§5.5) — a spend measured over any other range
and shown beside a monthly cap is two different numbers in one row.

Everything is read in two queries regardless of how many agents there are: the agents, and one
grouped aggregate over their runs. The assembly below is what turns the second into a row per
agent with an entry for every status, including the ones with no runs.
"""

from __future__ import annotations

from datetime import UTC, datetime
from decimal import Decimal

from fastapi import APIRouter, status

from enxame.api.deps import SessionDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import AgentUsageOut, OverviewOut, OverviewTotals
from enxame.db.repositories import AgentRepository
from enxame.domain.governance import month_window, window_for
from enxame.domain.models import RunStatus

router = APIRouter(prefix="/stats", tags=["stats"])

#: Every status a run can end in, so a table is drawn with no holes in it.
ALL_STATUSES = tuple(str(value) for value in RunStatus)


@router.get("/overview", response_model=OverviewOut)
async def overview(session: SessionDep, month: str | None = None) -> OverviewOut:
    """Every agent's month: runs by status, tokens, cost, and the ceiling beside it.

    ``month`` is ``YYYY-MM`` and defaults to the current one. A value that is not a month is
    refused rather than answered for today — a screen quietly showing figures for a period
    nobody asked about is worse than an error.

    Archived agents are included. This is the record of what happened, not the catalogue of
    what can be used, and an agent archived halfway through a month spent what it spent.
    """
    label = month or month_window(datetime.now(UTC))[0]
    try:
        start, end = window_for(label)
    except ValueError as exc:
        raise ApiError(
            status.HTTP_422_UNPROCESSABLE_CONTENT, ErrorCode.MONTH_INVALID, str(exc)
        ) from exc

    repo = AgentRepository(session)
    agents = await repo.list(include_archived=True)
    usage = await repo.usage_by_agent(start, end)

    by_agent: dict[str, dict[str, object]] = {}
    for row in usage:
        entry = by_agent.setdefault(
            str(row.agent_id),
            {"runs": dict.fromkeys(ALL_STATUSES, 0), "input": 0, "output": 0, "cost": Decimal(0)},
        )
        # A status the domain has since dropped would otherwise vanish from the totals while
        # still being in the table, so it is added rather than assigned into a fixed set.
        runs = entry["runs"]
        assert isinstance(runs, dict)
        runs[row.status] = runs.get(row.status, 0) + row.runs
        entry["input"] = int(entry["input"]) + row.input_tokens  # type: ignore[arg-type]
        entry["output"] = int(entry["output"]) + row.output_tokens  # type: ignore[arg-type]
        entry["cost"] = Decimal(entry["cost"]) + Decimal(row.cost_cents)  # type: ignore[arg-type]

    rows: list[AgentUsageOut] = []
    for agent in agents:
        found = by_agent.get(str(agent.id))
        counts = found["runs"] if found else dict.fromkeys(ALL_STATUSES, 0)
        assert isinstance(counts, dict)
        rows.append(
            AgentUsageOut(
                id=str(agent.id),
                name=agent.name,
                status=agent.status,
                runs=counts,
                input_tokens=int(found["input"]) if found else 0,  # type: ignore[arg-type]
                output_tokens=int(found["output"]) if found else 0,  # type: ignore[arg-type]
                cost_cents=str(found["cost"]) if found else "0",
                monthly_cap_cents=(
                    None if agent.monthly_cap_cents is None else str(agent.monthly_cap_cents)
                ),
            )
        )

    return OverviewOut(
        month=label,
        agents=rows,
        # Summed from the rows above rather than queried again, so the total and the table can
        # never disagree.
        totals=OverviewTotals(
            runs=sum(sum(row.runs.values()) for row in rows),
            input_tokens=sum(row.input_tokens for row in rows),
            output_tokens=sum(row.output_tokens for row in rows),
            cost_cents=str(sum((Decimal(row.cost_cents) for row in rows), Decimal(0))),
        ),
    )

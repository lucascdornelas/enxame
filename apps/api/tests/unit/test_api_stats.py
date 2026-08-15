"""`GET /stats/overview` — what ran this month and what it cost (F4.4).

**A month, not an arbitrary window.** The plan said `?from&to`; a month is what the figures
here are actually about. The ceiling is monthly (§5.5), so a spend compared against a cap
over any other window is a comparison of two different things — and the question an operator
opens this screen with is "how much this month", which a free-form range answers by making
them pick the range first. `?month=YYYY-MM` gives the history without that.

The grouping itself is SQL and its correctness is Postgres's; what these tests cover is the
assembly — that a status with no runs reads as zero rather than as absent, that an agent with
no runs is still listed, and that the totals are the sum of what is shown rather than a second
query that could disagree with it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from decimal import Decimal
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select

from enxame.api import main
from enxame.api.deps import get_session
from enxame.config import get_settings
from enxame.db.models import AgentRow

AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
OTHER_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a2")


def make_agent_row(agent_id: uuid.UUID = AGENT_ID, **overrides: Any) -> AgentRow:
    row = AgentRow(
        id=agent_id,
        name="support",
        objective="Answer questions about orders.",
        provider="google",
        model="gemini-3.5-flash",
        provider_params={},
        max_iterations=15,
        status="active",
        tools=[],
    )
    row.created_at = datetime(2026, 8, 1, tzinfo=UTC)
    for field, value in overrides.items():
        setattr(row, field, value)
    return row


class Usage:
    """One ``(agent, status)`` group, as the aggregate query returns it."""

    def __init__(
        self,
        agent_id: uuid.UUID,
        status: str,
        runs: int,
        cost: str = "0",
        input_tokens: int = 0,
        output_tokens: int = 0,
    ) -> None:
        self.agent_id = agent_id
        self.status = status
        self.runs = runs
        self.cost_cents = Decimal(cost)
        self.input_tokens = input_tokens
        self.output_tokens = output_tokens


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> list[Any]:
        return self._rows

    def all(self) -> list[Any]:
        """What the grouped aggregate returns: rows, not entities."""
        return self._rows


class FakeSession:
    """Answers the two reads the overview makes: the agents, and the usage groups."""

    def __init__(self, *, agents: list[AgentRow], usage: list[Usage]) -> None:
        self._agents = agents
        self._usage = usage

    async def execute(self, statement: Any) -> FakeResult:
        assert isinstance(statement, Select)
        entity = statement.column_descriptions[0]["entity"]
        return FakeResult(list(self._agents) if entity is AgentRow else list(self._usage))


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client(api: ModuleType, session: FakeSession) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_an_agent_that_ran_reports_its_statuses_and_its_cost(api: ModuleType) -> None:
    session = FakeSession(
        agents=[make_agent_row()],
        usage=[
            Usage(AGENT_ID, "succeeded", 7, cost="12.5", input_tokens=900, output_tokens=300),
            Usage(AGENT_ID, "failed", 2, cost="1.5", input_tokens=100, output_tokens=10),
        ],
    )

    async with client(api, session) as http:
        response = await http.get("/api/v1/stats/overview?month=2026-08")

    assert response.status_code == 200
    (agent,) = response.json()["agents"]
    assert agent["runs"]["succeeded"] == 7
    assert agent["runs"]["failed"] == 2
    assert Decimal(agent["cost_cents"]) == Decimal(14)
    assert agent["input_tokens"] == 1000


async def test_a_status_with_no_runs_reads_as_zero_rather_than_missing(
    api: ModuleType,
) -> None:
    """A table with a hole in it is a table an operator reads as a bug. Every status the
    domain defines gets a number, and most of them are zero on most months."""
    session = FakeSession(
        agents=[make_agent_row()], usage=[Usage(AGENT_ID, "succeeded", 3, cost="1")]
    )

    async with client(api, session) as http:
        (agent,) = (await http.get("/api/v1/stats/overview?month=2026-08")).json()["agents"]

    assert agent["runs"]["failed"] == 0
    assert agent["runs"]["exhausted"] == 0
    assert agent["runs"]["cancelled"] == 0


async def test_an_agent_that_did_not_run_is_still_listed(api: ModuleType) -> None:
    """An agent missing from the dashboard reads as an agent that does not exist. Zero runs
    is a fact worth showing — it is what a trigger that never fired looks like."""
    session = FakeSession(
        agents=[make_agent_row(), make_agent_row(OTHER_ID, name="idle")], usage=[]
    )

    async with client(api, session) as http:
        agents = (await http.get("/api/v1/stats/overview?month=2026-08")).json()["agents"]

    assert [item["name"] for item in agents] == ["support", "idle"]
    assert all(item["cost_cents"] == "0" for item in agents)


async def test_the_totals_are_the_sum_of_what_is_shown(api: ModuleType) -> None:
    """Added up from the same rows rather than asked for separately. A second aggregate could
    disagree with the table under it — over a run written between the two queries — and a
    dashboard whose total does not match its rows is one nobody trusts again."""
    session = FakeSession(
        agents=[make_agent_row(), make_agent_row(OTHER_ID, name="other")],
        usage=[
            Usage(AGENT_ID, "succeeded", 2, cost="10", input_tokens=100),
            Usage(OTHER_ID, "succeeded", 3, cost="5", input_tokens=50),
        ],
    )

    async with client(api, session) as http:
        body = (await http.get("/api/v1/stats/overview?month=2026-08")).json()

    assert body["totals"]["runs"] == 5
    assert Decimal(body["totals"]["cost_cents"]) == Decimal(15)
    assert body["totals"]["input_tokens"] == 150


async def test_the_ceiling_is_reported_beside_the_spend(api: ModuleType) -> None:
    """The reason the window is a month: a spend compared against a monthly cap over any
    other range is a comparison of two different things."""
    session = FakeSession(
        agents=[make_agent_row(monthly_cap_cents=Decimal(100))],
        usage=[Usage(AGENT_ID, "succeeded", 1, cost="85")],
    )

    async with client(api, session) as http:
        (agent,) = (await http.get("/api/v1/stats/overview?month=2026-08")).json()["agents"]

    assert Decimal(agent["monthly_cap_cents"]) == Decimal(100)
    assert Decimal(agent["cost_cents"]) == Decimal(85)


async def test_the_month_defaults_to_the_current_one(api: ModuleType) -> None:
    session = FakeSession(agents=[], usage=[])

    async with client(api, session) as http:
        body = (await http.get("/api/v1/stats/overview")).json()

    assert body["month"] == datetime.now(UTC).strftime("%Y-%m")


async def test_a_month_that_is_not_a_month_is_refused(api: ModuleType) -> None:
    """`2026-13` and `august` both reach the same place, and neither names a window. Refused
    rather than silently answered for the current month, which would be a screen quietly
    showing figures for a period nobody asked about."""
    session = FakeSession(agents=[], usage=[])

    async with client(api, session) as http:
        response = await http.get("/api/v1/stats/overview?month=2026-13")

    assert response.status_code == 422

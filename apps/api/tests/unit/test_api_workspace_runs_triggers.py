"""Unit tests for trigger, run, and stats isolation across workspaces."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api import main
from enxame.api.deps import get_session
from enxame.db.models import AgentRow, RunRow, TriggerRow, WorkspaceRow
from enxame.domain.models import DEFAULT_WORKSPACE_ID, DEFAULT_WORKSPACE_SLUG

NOW = datetime(2026, 9, 13, 12, 0, 0, tzinfo=UTC)
WS_ALPHA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_BETA_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")


class FakeRunsTriggersSession:
    def __init__(self) -> None:
        self.workspaces: dict[uuid.UUID, WorkspaceRow] = {
            DEFAULT_WORKSPACE_ID: WorkspaceRow(
                id=DEFAULT_WORKSPACE_ID,
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_ALPHA_ID: WorkspaceRow(
                id=WS_ALPHA_ID,
                slug="alpha",
                name="Alpha",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
            WS_BETA_ID: WorkspaceRow(
                id=WS_BETA_ID,
                slug="beta",
                name="Beta",
                status="active",
                created_at=NOW,
                updated_at=NOW,
            ),
        }
        self.agents: dict[uuid.UUID, AgentRow] = {}
        self.triggers: dict[uuid.UUID, TriggerRow] = {}
        self.runs: dict[uuid.UUID, RunRow] = {}

    async def execute(self, statement: Any, params: Any = None) -> Any:
        compiled = statement.compile()
        sql = str(compiled)
        params_dict = compiled.params

        target_ws: uuid.UUID | None = None
        for val in params_dict.values():
            if isinstance(val, uuid.UUID) and val in self.workspaces:
                target_ws = val
                break

        if "FROM workspaces" in sql:
            for val in params_dict.values():
                if isinstance(val, str):
                    for w in self.workspaces.values():
                        if w.slug == val:
                            return FakeResult([w])
            return FakeResult(list(self.workspaces.values()))

        if "group by" in sql.lower():
            from dataclasses import dataclass

            @dataclass
            class UsageRow:
                agent_id: uuid.UUID
                status: str
                runs: int
                input_tokens: int
                output_tokens: int
                cost_cents: float

            aggregated = []
            for r in self.runs.values():
                if target_ws is not None and r.workspace_id != target_ws:
                    continue
                aggregated.append(
                    UsageRow(
                        agent_id=r.agent_id,
                        status=r.status,
                        runs=1,
                        input_tokens=r.input_tokens,
                        output_tokens=r.output_tokens,
                        cost_cents=float(r.cost_cents),
                    )
                )
            return FakeResult(aggregated)

        if "FROM triggers" in sql:
            rows = list(self.triggers.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.triggers:
                    rows = [self.triggers[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            return FakeResult(rows)

        if "FROM runs" in sql:
            rows = list(self.runs.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.runs:
                    rows = [self.runs[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            return FakeResult(rows)

        if "FROM agents" in sql:
            rows = list(self.agents.values())
            for val in params_dict.values():
                if isinstance(val, uuid.UUID) and val in self.agents:
                    rows = [self.agents[val]]
                    break
            if target_ws is not None:
                rows = [r for r in rows if r.workspace_id == target_ws]
            return FakeResult(rows)

        if "sum" in sql.lower() or "count" in sql.lower():
            return FakeResult([0])

        return FakeResult([])

    async def get(self, entity: Any, ident: Any, **_: Any) -> Any:
        if entity is WorkspaceRow:
            return self.workspaces.get(ident)
        if entity is AgentRow:
            return self.agents.get(ident)
        if entity is TriggerRow:
            return self.triggers.get(ident)
        if entity is RunRow:
            return self.runs.get(ident)
        return None

    def add(self, instance: Any) -> None:
        if isinstance(instance, TriggerRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            self.triggers[instance.id] = instance
        elif isinstance(instance, RunRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            self.runs[instance.id] = instance
        elif isinstance(instance, AgentRow):
            if instance.id is None:
                instance.id = uuid.uuid4()
            if instance.created_at is None:
                instance.created_at = NOW
            self.agents[instance.id] = instance

    async def delete(self, instance: Any) -> None:
        if isinstance(instance, TriggerRow) and instance.id in self.triggers:
            del self.triggers[instance.id]

    async def flush(self) -> None:
        pass

    async def commit(self) -> None:
        pass

    async def rollback(self) -> None:
        pass


class FakeResult:
    def __init__(self, rows: list[Any]) -> None:
        self._rows = rows

    def scalars(self) -> FakeResult:
        return self

    def all(self) -> list[Any]:
        return list(self._rows)

    def first(self) -> Any | None:
        return self._rows[0] if self._rows else None

    def scalar_one(self) -> Any:
        return self._rows[0] if self._rows else 0

    def __iter__(self) -> Any:
        return iter(self._rows)


@pytest.fixture
def fake_session() -> FakeRunsTriggersSession:
    return FakeRunsTriggersSession()


@pytest.fixture
def app(monkeypatch: pytest.MonkeyPatch, fake_session: FakeRunsTriggersSession) -> Any:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "sk-google")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@localhost:5432/test")
    monkeypatch.setenv("REDIS_URL", "redis://localhost:6379/0")

    app = main.create_app()
    app.dependency_overrides[get_session] = lambda: fake_session
    return app


@pytest.fixture
async def http(app: Any) -> AsyncClient:
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        yield client


@pytest.mark.asyncio
async def test_runs_and_triggers_isolation_across_workspaces(
    http: AsyncClient, fake_session: FakeRunsTriggersSession
) -> None:
    # 1. Populate agents in Alpha and Beta
    agent_alpha = AgentRow(
        id=uuid.uuid4(),
        workspace_id=WS_ALPHA_ID,
        name="alpha_agent",
        objective="Help",
        provider="google",
        model="gemini-3.5-flash",
        status="active",
        created_at=NOW,
    )
    agent_beta = AgentRow(
        id=uuid.uuid4(),
        workspace_id=WS_BETA_ID,
        name="beta_agent",
        objective="Help",
        provider="google",
        model="gemini-3.5-flash",
        status="active",
        created_at=NOW,
    )
    fake_session.agents[agent_alpha.id] = agent_alpha
    fake_session.agents[agent_beta.id] = agent_beta

    # 2. Create triggers in Alpha and Beta
    trig_alpha = TriggerRow(
        id=uuid.uuid4(),
        workspace_id=WS_ALPHA_ID,
        agent_id=agent_alpha.id,
        name="daily_alpha",
        type="cron",
        cron_expression="0 9 * * *",
        timezone="UTC",
        input_template="Run Alpha",
        enabled=True,
        created_at=NOW,
    )
    trig_beta = TriggerRow(
        id=uuid.uuid4(),
        workspace_id=WS_BETA_ID,
        agent_id=agent_beta.id,
        name="daily_beta",
        type="cron",
        cron_expression="0 9 * * *",
        timezone="UTC",
        input_template="Run Beta",
        enabled=True,
        created_at=NOW,
    )
    fake_session.triggers[trig_alpha.id] = trig_alpha
    fake_session.triggers[trig_beta.id] = trig_beta

    # 3. Create runs in Alpha and Beta
    run_alpha = RunRow(
        id=uuid.uuid4(),
        workspace_id=WS_ALPHA_ID,
        agent_id=agent_alpha.id,
        input="Alpha work",
        status="succeeded",
        iterations=1,
        input_tokens=10,
        output_tokens=20,
        cost_cents=0,
        created_at=NOW,
    )
    run_beta = RunRow(
        id=uuid.uuid4(),
        workspace_id=WS_BETA_ID,
        agent_id=agent_beta.id,
        input="Beta work",
        status="succeeded",
        iterations=1,
        input_tokens=10,
        output_tokens=20,
        cost_cents=0,
        created_at=NOW,
    )
    fake_session.runs[run_alpha.id] = run_alpha
    fake_session.runs[run_beta.id] = run_beta

    # 4. In Alpha, listing runs only returns Alpha's run
    runs_res = await http.get("/api/v1/runs", headers={"X-Workspace-ID": "alpha"})
    assert runs_res.status_code == 200
    run_ids = [r["id"] for r in runs_res.json()["items"]]
    assert str(run_alpha.id) in run_ids
    assert str(run_beta.id) not in run_ids

    # 5. Access Alpha's run from Beta -> 404
    cross_run = await http.get(f"/api/v1/runs/{run_alpha.id}", headers={"X-Workspace-ID": "beta"})
    assert cross_run.status_code == 404

    # 6. In Alpha, listing triggers only returns Alpha's trigger
    trig_res = await http.get("/api/v1/triggers", headers={"X-Workspace-ID": "alpha"})
    assert trig_res.status_code == 200
    trig_ids = [t["id"] for t in trig_res.json()["items"]]
    assert str(trig_alpha.id) in trig_ids
    assert str(trig_beta.id) not in trig_ids

    # 7. Access Alpha's trigger from Beta -> 404
    cross_trig = await http.get(
        f"/api/v1/triggers/{trig_alpha.id}", headers={"X-Workspace-ID": "beta"}
    )
    assert cross_trig.status_code == 404

    # 8. Stats overview in Alpha only includes Alpha's agents
    stats_alpha = await http.get("/api/v1/stats/overview", headers={"X-Workspace-ID": "alpha"})
    assert stats_alpha.status_code == 200
    agent_ids_alpha = [a["id"] for a in stats_alpha.json()["agents"]]
    assert str(agent_alpha.id) in agent_ids_alpha
    assert str(agent_beta.id) not in agent_ids_alpha

    # 9. Stats overview in Beta only includes Beta's agents
    stats_beta = await http.get("/api/v1/stats/overview", headers={"X-Workspace-ID": "beta"})
    assert stats_beta.status_code == 200
    agent_ids_beta = [a["id"] for a in stats_beta.json()["agents"]]
    assert str(agent_beta.id) in agent_ids_beta
    assert str(agent_alpha.id) not in agent_ids_beta

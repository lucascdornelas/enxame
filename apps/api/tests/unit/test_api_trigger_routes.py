"""Tests for the trigger routes, against a session double.

The same seam the other route suites use. What this layer owns is which status a refusal
deserves, which body a row becomes, and — for the first time in this codebase — what a
partial update does with a field the client did not mention.

Two of the assertions here are about a secret rather than about behaviour: that the token is
returned exactly once, and that no shape a client can read afterwards has anywhere to put it.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Select

from enxame.api import main
from enxame.api.deps import get_session
from enxame.api.routes import triggers as routes
from enxame.api.schemas import TriggerOut
from enxame.config import get_settings
from enxame.db.models import AgentRow, RunRow, TriggerRow

AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
SOURCE_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a2")
TRIGGER_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c1")
RUN_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000d1")


def make_agent_row(agent_id: uuid.UUID = AGENT_ID, status: str = "active") -> AgentRow:
    row = AgentRow(
        id=agent_id,
        name="support",
        objective="Answer questions about orders.",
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


def make_trigger_row(**overrides: Any) -> TriggerRow:
    fields: dict[str, Any] = {
        "id": TRIGGER_ID,
        "name": "daily report",
        "type": "cron",
        "agent_id": AGENT_ID,
        "input_template": "Summarise yesterday.",
        "cron_expression": "0 8 * * *",
        "timezone": "America/Sao_Paulo",
        "enabled": True,
        "next_run_at": datetime(2026, 8, 14, 11, 0, tzinfo=UTC),
        "last_run_at": None,
        "webhook_token": None,
        "source_agent_id": None,
        "on_status": None,
    }
    row = TriggerRow(**(fields | overrides))
    row.created_at = datetime(2026, 8, 13, tzinfo=UTC)
    return row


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
    def __init__(
        self,
        *,
        trigger: TriggerRow | None = None,
        triggers: list[TriggerRow] | None = None,
        agent: AgentRow | None = ...,  # type: ignore[assignment]
        edges: list[tuple[uuid.UUID, uuid.UUID]] | None = None,
    ) -> None:
        self.trigger = trigger
        self._triggers = triggers or []
        self.agent = make_agent_row() if agent is ... else agent
        self._edges = edges or []
        self.added: list[Any] = []
        self.deleted: list[Any] = []
        self.calls: list[str] = []

    async def execute(self, statement: Any) -> FakeResult:
        assert isinstance(statement, Select)
        columns = statement.column_descriptions
        if len(columns) == 2:
            # The cycle walk reads pairs of columns rather than whole rows: the edges, or the
            # agent names it puts in the sentence.
            if columns[0]["entity"] is AgentRow:
                self.calls.append("select_names")
                return FakeResult([(AGENT_ID, "support"), (SOURCE_ID, "reporter")])
            self.calls.append("select_edges")
            return FakeResult(list(self._edges))
        if columns[0]["entity"] is TriggerRow:
            self.calls.append("select_triggers")
            return FakeResult(list(self._triggers))
        self.calls.append("select_runs")
        return FakeResult([])

    async def scalars(self, statement: Any) -> FakeResult:
        self.calls.append("add_step")
        return FakeResult([statement.compile().params])

    async def get(self, entity: Any, identity: Any, **_: Any) -> Any:
        if entity is TriggerRow:
            return self.trigger
        return self.agent

    def add(self, row: Any) -> None:
        if isinstance(row, RunRow):
            row.id = RUN_ID
        elif getattr(row, "id", None) is None:
            row.id = TRIGGER_ID
        row.created_at = datetime(2026, 8, 13, tzinfo=UTC)
        self.added.append(row)

    async def delete(self, row: Any) -> None:
        self.deleted.append(row)

    async def flush(self) -> None:
        self.calls.append("flush")

    async def commit(self) -> None:
        self.calls.append("commit")

    async def rollback(self) -> None:
        self.calls.append("rollback")


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)
    get_settings.cache_clear()
    return main


@pytest.fixture(autouse=True)
def no_broker(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    published: list[str] = []

    async def publish(run_id: str) -> None:
        published.append(run_id)

    monkeypatch.setattr(routes, "publish", publish)
    return published


def client(api: ModuleType, session: FakeSession) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


CRON_BODY: dict[str, Any] = {
    "name": "daily report",
    "type": "cron",
    "agent_id": str(AGENT_ID),
    "input_template": "Summarise yesterday.",
    "cron_expression": "0 8 * * *",
    "timezone": "America/Sao_Paulo",
}


async def test_a_cron_trigger_is_registered_with_its_first_occurrence_already_computed(
    api: ModuleType,
) -> None:
    # Left null, the tick would never select it: the query is
    # ``next_run_at <= now()``, and null is not. A schedule that can never become due is the
    # worst kind of failure here, because it looks exactly like one nobody has enabled.
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/triggers", json=CRON_BODY)

    assert response.status_code == 201
    assert response.json()["next_run_at"] is not None
    assert response.json()["webhook_token"] is None


async def test_a_webhook_trigger_is_given_a_token_it_did_not_ask_for(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers",
            json={
                "name": "order created",
                "type": "webhook",
                "agent_id": str(AGENT_ID),
                "input_template": "New order {{ payload.id }}",
            },
        )

    body = response.json()
    assert response.status_code == 201
    assert body["webhook_token"]
    assert body["has_webhook_token"] is True


async def test_a_client_may_not_choose_the_token(api: ModuleType) -> None:
    """The token is the whole authentication on a public endpoint (§4.4).

    A model that accepted one would let a caller set a guessable password on a URL, so the
    field does not exist — and an attempt to send one is ignored rather than honoured.
    """
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers",
            json={
                "name": "order created",
                "type": "webhook",
                "agent_id": str(AGENT_ID),
                "input_template": "x",
                "webhook_token": "password123",
            },
        )

    assert response.json()["webhook_token"] != "password123"


def test_no_readable_shape_can_carry_the_token() -> None:
    # The same discipline as ``ProviderOut``: the interface needs to know *whether* a trigger
    # has a token, never what it is. Asserted against the model rather than one response, so
    # a field added later is caught here.
    assert "webhook_token" not in TriggerOut.model_fields
    assert TriggerOut.model_fields["has_webhook_token"].annotation is bool


async def test_a_cron_trigger_without_an_expression_is_refused(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers",
            json={
                "name": "broken",
                "type": "cron",
                "agent_id": str(AGENT_ID),
                "input_template": "x",
            },
        )

    assert response.status_code == 422
    assert "cron_expression" in response.text


async def test_an_unparseable_expression_names_the_field(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers", json={**CRON_BODY, "cron_expression": "every other tuesday"}
        )

    assert response.status_code == 422
    assert "cron_expression" in response.text


async def test_a_trigger_for_an_unknown_agent_is_refused_before_anything_is_written(
    api: ModuleType,
) -> None:
    session = FakeSession(agent=None)

    async with client(api, session) as http:
        response = await http.post("/api/v1/triggers", json=CRON_BODY)

    assert response.status_code == 422
    assert session.added == []


async def test_a_completion_trigger_that_closes_a_loop_is_accepted_with_a_warning(
    api: ModuleType,
) -> None:
    """A warning and not a refusal (§5.2.1).

    An agent that reprocesses until a check passes is a deliberate loop. What the design
    requires is that no loop is unbounded, and in this phase ``MAX_CHAIN_DEPTH`` is the only
    thing providing that — so saying it at registration is what makes it a choice.
    """
    session = FakeSession(edges=[(AGENT_ID, SOURCE_ID)])

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers",
            json={
                "name": "back again",
                "type": "agent_completion",
                "agent_id": str(AGENT_ID),
                "source_agent_id": str(SOURCE_ID),
                "input_template": "{{ source.output }}",
            },
        )

    assert response.status_code == 201
    assert "loop" in response.json()["cycle_warning"]


async def test_a_completion_trigger_with_no_loop_carries_no_warning(api: ModuleType) -> None:
    session = FakeSession(edges=[])

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers",
            json={
                "name": "then summarise",
                "type": "agent_completion",
                "agent_id": str(AGENT_ID),
                "source_agent_id": str(SOURCE_ID),
                "input_template": "{{ source.output }}",
            },
        )

    assert response.json()["cycle_warning"] is None
    # And the default the design states, applied at registration so the stored row says what
    # it does rather than leaving a reader to interpret a null.
    assert response.json()["on_status"] == ["succeeded"]


async def test_patching_one_field_leaves_the_others_alone(api: ModuleType) -> None:
    # The first ``PATCH`` in this codebase, and the distinction it has to make: a field the
    # client did not mention is not a field set to null.
    trigger = make_trigger_row()
    session = FakeSession(trigger=trigger)

    async with client(api, session) as http:
        response = await http.patch(f"/api/v1/triggers/{TRIGGER_ID}", json={"enabled": False})

    assert response.status_code == 200
    assert trigger.enabled is False
    assert trigger.name == "daily report"
    assert trigger.cron_expression == "0 8 * * *"


async def test_changing_the_expression_recomputes_when_the_trigger_is_next_due(
    api: ModuleType,
) -> None:
    # The stored instant describes the old schedule. Leaving it would fire the new expression
    # at the old time exactly once, which is the kind of thing nobody ever explains.
    trigger = make_trigger_row()
    was = trigger.next_run_at
    session = FakeSession(trigger=trigger)

    async with client(api, session) as http:
        await http.patch(f"/api/v1/triggers/{TRIGGER_ID}", json={"cron_expression": "*/5 * * * *"})

    assert trigger.next_run_at != was


async def test_a_patch_may_not_change_what_a_trigger_is(api: ModuleType) -> None:
    """``type`` and ``agent_id`` are absent from ``TriggerPatch`` on purpose.

    Changing either keeps the runs already attached to this trigger while making it describe
    something else, so the history would report events that never happened.
    """
    trigger = make_trigger_row()
    session = FakeSession(trigger=trigger)

    async with client(api, session) as http:
        await http.patch(
            f"/api/v1/triggers/{TRIGGER_ID}",
            json={"type": "webhook", "agent_id": str(SOURCE_ID)},
        )

    assert trigger.type == "cron"
    assert trigger.agent_id == AGENT_ID


async def test_firing_by_hand_starts_a_run_with_the_payload_given(
    api: ModuleType, no_broker: list[str]
) -> None:
    session = FakeSession(trigger=make_trigger_row(input_template="Order {{ payload.id }}"))

    async with client(api, session) as http:
        response = await http.post(
            f"/api/v1/triggers/{TRIGGER_ID}/fire", json={"payload": {"id": "A-1"}}
        )

    assert response.status_code == 202
    assert no_broker == [str(RUN_ID)]
    (run,) = [row for row in session.added if isinstance(row, RunRow)]
    assert run.input == "Order A-1"


async def test_firing_by_hand_twice_produces_two_runs(
    api: ModuleType, no_broker: list[str]
) -> None:
    # No idempotency key on this path: it is a human pressing a button and meaning it, and
    # deduplicating two presses onto one run would make "run it again" impossible.
    session = FakeSession(trigger=make_trigger_row())

    async with client(api, session) as http:
        await http.post(f"/api/v1/triggers/{TRIGGER_ID}/fire", json={})
        await http.post(f"/api/v1/triggers/{TRIGGER_ID}/fire", json={})

    assert len(no_broker) == 2


async def test_firing_a_trigger_of_a_paused_agent_is_refused(api: ModuleType) -> None:
    session = FakeSession(trigger=make_trigger_row(), agent=make_agent_row(status="paused"))

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/triggers/{TRIGGER_ID}/fire", json={})

    assert response.status_code == 409
    assert response.json()["detail"] == "agent_paused"
    assert response.json()["code"] == "agent_not_active"


async def test_regenerating_a_token_replaces_the_old_one(api: ModuleType) -> None:
    trigger = make_trigger_row(type="webhook", cron_expression=None, timezone=None)
    trigger.webhook_token = "old-token"
    session = FakeSession(trigger=trigger)

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/triggers/{TRIGGER_ID}/token")

    assert response.status_code == 200
    assert response.json()["webhook_token"] != "old-token"
    assert trigger.webhook_token == response.json()["webhook_token"]


async def test_only_a_webhook_has_a_token_to_regenerate(api: ModuleType) -> None:
    session = FakeSession(trigger=make_trigger_row())

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/triggers/{TRIGGER_ID}/token")

    assert response.status_code == 409


async def test_the_preview_answers_the_next_occurrences(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers/preview",
            json={"cron_expression": "*/15 * * * *", "timezone": "America/Sao_Paulo"},
        )

    assert response.status_code == 200
    assert len(response.json()["occurrences"]) == 5


async def test_the_preview_refuses_an_expression_that_does_not_parse(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/triggers/preview",
            json={"cron_expression": "every other tuesday", "timezone": "UTC"},
        )

    assert response.status_code == 422


async def test_deleting_a_trigger_leaves_its_runs(api: ModuleType) -> None:
    trigger = make_trigger_row()
    session = FakeSession(trigger=trigger)

    async with client(api, session) as http:
        response = await http.delete(f"/api/v1/triggers/{TRIGGER_ID}")

    assert response.status_code == 204
    assert session.deleted == [trigger]


async def test_an_unknown_trigger_is_a_404_on_every_route(api: ModuleType) -> None:
    session = FakeSession(trigger=None)

    async with client(api, session) as http:
        assert (await http.get(f"/api/v1/triggers/{TRIGGER_ID}")).status_code == 404
        assert (await http.patch(f"/api/v1/triggers/{TRIGGER_ID}", json={})).status_code == 404
        assert (await http.delete(f"/api/v1/triggers/{TRIGGER_ID}")).status_code == 404
        assert (await http.post(f"/api/v1/triggers/{TRIGGER_ID}/fire", json={})).status_code == 404
        assert (await http.post(f"/api/v1/triggers/{TRIGGER_ID}/token")).status_code == 404

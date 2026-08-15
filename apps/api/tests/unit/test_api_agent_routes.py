"""Tests for the agent routes, against a session that is a double rather than a database.

The same seam ``test_api_tool_routes`` uses, for the same reason: what a handler owns is
which status a refusal deserves, which body a row becomes, and in which order it writes —
and none of that needs Postgres. The double answers the handful of calls the repositories
make of it and records them in order, because two of the guarantees here *are* an order:
the run row is committed before the task is published, and a task that could not be
published does not leave the row behind.

What the double deliberately does not stand in for is the database's behaviour. That an
``IntegrityError`` is what a duplicate agent name really produces, and that a conditional
UPDATE really lets exactly one of two writers through, are claims about Postgres and belong
to ``tests/integration/test_api_agents.py``.

Celery is never imported. The route reaches its queue through ``agents.enqueue_run``, which
is one module-level function precisely so a test can replace it — and replacing it is not a
convenience here, it is the only way this file runs at all: importing the task binds it to
the Celery application, which resolves ``Settings``.
"""

from __future__ import annotations

import sys
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from threading import get_ident
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import Delete, Select, Update
from sqlalchemy.exc import IntegrityError

from enxame.api import main
from enxame.api.deps import get_session
from enxame.api.routes import agents as routes
from enxame.config import get_settings
from enxame.db.models import (
    AgentKnowledgeBaseRow,
    AgentRow,
    AgentToolRow,
    KnowledgeBaseRow,
    RunRow,
    ToolRow,
)
from enxame.db.repositories import to_agent

AGENT_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
TOOL_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")
MISSING_TOOL_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000ff")
BASE_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c1")
OTHER_BASE_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000c2")

PAYLOAD: dict[str, Any] = {
    "name": "support",
    "objective": "Answer questions about orders.",
}

SCHEMA: dict[str, Any] = {"type": "object", "properties": {}}


def make_tool_row(tool_id: uuid.UUID = TOOL_ID, *, enabled: bool = True) -> ToolRow:
    return ToolRow(
        id=tool_id,
        kind="http",
        name="get_order",
        description="Looks up an order.",
        input_schema=SCHEMA,
        config={"method": "GET", "url_template": "https://api.example.com/o"},
        enabled=enabled,
    )


def make_agent_row(**overrides: Any) -> AgentRow:
    fields: dict[str, Any] = {
        "id": AGENT_ID,
        "name": "support",
        "objective": "Answer questions about orders.",
        "guidance": None,
        "provider": "anthropic",
        "model": "claude-opus-5",
        "provider_params": {},
        "max_iterations": 15,
        "status": "active",
        "paused_reason": None,
        "tools": [],
    }
    fields.update(overrides)
    row = AgentRow(**fields)
    row.created_at = datetime(2026, 8, 12, tzinfo=UTC)
    return row


def integrity_error() -> IntegrityError:
    return IntegrityError("INSERT INTO agents", {}, Exception("duplicate key"))


def apply_defaults(row: Any) -> None:
    """What a flush against Postgres leaves on the instance, and nothing more.

    SQLAlchemy applies a column's client-side default during the flush and writes it back
    onto the object; the server defaults come back with the INSERT on asyncpg. A double that
    skipped this would hand ``AgentOut`` a ``status`` of ``None`` — a 500 the real database
    never produces — and every assertion about what was stored would describe a row shape
    that exists only here.
    """
    for column in row.__table__.columns:
        if getattr(row, column.key, None) is not None:
            continue
        if column.default is not None:
            arg = column.default.arg
            setattr(row, column.key, arg(None) if column.default.is_callable else arg)
        elif column.server_default is not None:
            setattr(row, column.key, datetime(2026, 8, 12, tzinfo=UTC))


class FakeResult:
    def __init__(
        self, rows: list[Any] | None = None, rowcount: int = 0, scalar: int | None = None
    ) -> None:
        self._rows = rows or []
        self.rowcount = rowcount
        self._scalar = scalar

    def scalars(self) -> list[Any]:
        return self._rows

    def scalar_one(self) -> int:
        return self._scalar or 0


class FakeSession:
    """The calls the three repositories make, and a record of the writes in order.

    ``calls`` holds only the things whose *sequence* is under test — flush, commit,
    rollback, the conditional abandon, and the enqueue, which the fixture below appends to
    this same list so that one assertion can pin the ordering across the two systems.
    """

    def __init__(
        self,
        *,
        rows: list[AgentRow] | None = None,
        found: AgentRow | None = None,
        known_tool_ids: list[uuid.UUID] | None = None,
        bases: list[KnowledgeBaseRow] | None = None,
        raises: Exception | None = None,
        abandoned: bool = True,
        run_count: int = 0,
    ) -> None:
        self._rows = rows or []
        self.found = found
        self._known_tool_ids = known_tool_ids if known_tool_ids is not None else [TOOL_ID]
        self._bases = bases or []
        self._raises = raises
        self._abandoned = abandoned
        self._run_count = run_count
        self.added: list[Any] = []
        self.deleted: list[Any] = []
        self.calls: list[str] = []
        self.selects: list[Any] = []

    async def execute(self, statement: Any) -> FakeResult:
        if isinstance(statement, Update):
            self.calls.append("abandon")
            return FakeResult(rowcount=1 if self._abandoned else 0)
        if isinstance(statement, Delete):
            # Link removal, which is how an edit replaces an agent's tools: the rows are
            # deleted and re-added rather than diffed, so the order the operator chose is
            # what ends up stored.
            self.calls.append("delete-links")
            return FakeResult()
        assert isinstance(statement, Select)
        self.selects.append(statement)
        # `select(count())` over the runs behind an agent, which is what `DELETE` consults.
        if statement.column_descriptions[0]["entity"] is None:
            return FakeResult(scalar=self._run_count)
        # The selects this suite triggers are told apart by what they read: agents as whole
        # rows, tools as bare ids, knowledge bases as whole rows of their own.
        entity = statement.column_descriptions[0]["entity"]
        if entity is ToolRow:
            return FakeResult(list(self._known_tool_ids))
        if entity is KnowledgeBaseRow:
            return FakeResult(list(self._bases))
        return FakeResult(list(self._rows))

    async def get(self, entity: Any, identity: Any, **_: Any) -> AgentRow | None:
        # ``**_`` swallows the eager-loading ``options`` that ``AgentRepository.get_row``
        # passes. A real session honours them and a double has nothing to do with them — but a
        # signature narrower than its caller's turns a loading strategy into a ``TypeError``
        # across seventy-five unrelated tests, which is how this was found.
        return self.found

    def add(self, row: Any) -> None:
        self.added.append(row)

    def add_all(self, rows: list[Any]) -> None:
        self.added.extend(rows)

    async def refresh(self, row: Any) -> None:
        return None

    async def flush(self) -> None:
        self.calls.append("flush")
        if self._raises is not None:
            raise self._raises
        for row in self.added:
            apply_defaults(row)

    async def commit(self) -> None:
        self.calls.append("commit")
        if self._raises is not None:
            raise self._raises

    async def delete(self, row: Any) -> None:
        self.deleted.append(row)

    async def rollback(self) -> None:
        self.calls.append("rollback")


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The application module with the environment ``create_app`` needs. See ``test_api_app``."""
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    # The provider the shipped ``DEFAULT_PROVIDER`` names, configured because a create
    # that omits ``provider`` now resolves to it and is validated like any other value.
    # Pydantic does not validate a field's *default*, so while these were literals the
    # refusal below never ran on an omitted field at all.
    monkeypatch.setenv("GOOGLE_API_KEY", "goog-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


@pytest.fixture(autouse=True)
def reachable(monkeypatch: pytest.MonkeyPatch) -> list[tuple[str, str]]:
    """Every provider/model pair this file names is reachable unless a test says otherwise.

    The routes ask the vendor before storing a pair, and a unit suite must not open a socket
    to find that out — so the default here is the answer every other test in this file
    assumes. The list it hands back is what a test asserts *was* asked, which is the other
    half: an edit that names no model must not spend a probe at all.
    """
    asked: list[tuple[str, str]] = []

    async def reaches(provider: str, model: str) -> None:
        asked.append((provider, model))

    monkeypatch.setattr(routes, "probe_model", reaches)
    return asked


def client(api: ModuleType, session: FakeSession) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


@pytest.fixture
def queue(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    """Replace the enqueue and record what was published. Returns the list of run ids."""
    published: list[str] = []

    def enqueue(run_id: str) -> None:
        published.append(run_id)

    monkeypatch.setattr(routes, "enqueue_run", enqueue)
    return published


def failing_queue(monkeypatch: pytest.MonkeyPatch, error: Exception) -> None:
    """An unreachable broker: ``delay`` raises after the run row is already committed."""

    def enqueue(run_id: str) -> None:
        raise error

    monkeypatch.setattr(routes, "enqueue_run", enqueue)


# --- Listing and reading ---


async def test_listing_returns_every_registered_agent(api: ModuleType) -> None:
    async with client(api, FakeSession(rows=[make_agent_row()])) as http:
        response = await http.get("/api/v1/agents")

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["support"]


async def test_getting_an_agent_that_is_not_there_is_a_404(api: ModuleType) -> None:
    async with client(api, FakeSession(found=None)) as http:
        response = await http.get(f"/api/v1/agents/{AGENT_ID}")

    assert response.status_code == 404
    assert response.json()["detail"] == "agent not found"
    assert response.json()["code"] == "agent_not_found"


async def test_the_agent_page_shows_a_tool_that_is_attached_but_switched_off(
    api: ModuleType,
) -> None:
    """The response lists every attached tool; ``to_agent`` lists only the callable ones.

    The asymmetry is the point, and this test is where it is chosen rather than inherited.
    A disabled tool dropped from this response is indistinguishable from one that was never
    attached, so re-enabling it becomes the repair nobody can find — while the runtime must
    not bind it, because ``enabled`` is the operator's kill switch. Both halves are asserted
    together so that making them agree in either direction fails here.
    """
    row = make_agent_row(tools=[make_tool_row(), make_tool_row(MISSING_TOOL_ID, enabled=False)])

    async with client(api, FakeSession(found=row)) as http:
        response = await http.get(f"/api/v1/agents/{AGENT_ID}")

    assert response.json()["tool_ids"] == [str(TOOL_ID), str(MISSING_TOOL_ID)]
    assert [tool.id for tool in to_agent(row).tools] == [str(TOOL_ID)]


# --- Creating ---


async def test_creating_an_agent_writes_the_agent_and_its_links(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/agents", json={**PAYLOAD, "tool_ids": [str(TOOL_ID)]})

    assert response.status_code == 201
    assert response.json()["name"] == "support"
    assert isinstance(session.added[0], AgentRow)
    assert [link.tool_id for link in session.added[1:]] == [TOOL_ID]
    assert session.calls == ["flush", "flush", "commit"]


def make_base_row(base_id: uuid.UUID = BASE_ID, *, model: str = "a-model") -> KnowledgeBaseRow:
    return KnowledgeBaseRow(
        id=base_id,
        name=f"base-{base_id.hex[-4:]}",
        description="Operational runbooks.",
        embedding_provider="fastembed",
        embedding_model=model,
        embedding_dim=384,
    )


async def test_creating_an_agent_attaches_the_bases_it_names(api: ModuleType) -> None:
    session = FakeSession(bases=[make_base_row()])

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents", json={**PAYLOAD, "knowledge_base_ids": [str(BASE_ID)]}
        )

    assert response.status_code == 201
    links = [row for row in session.added if isinstance(row, AgentKnowledgeBaseRow)]
    assert [link.knowledge_base_id for link in links] == [BASE_ID]
    # That the *response* carries the ids back needs a session whose ``refresh`` reloads the
    # relationship, which this double does not do — see ``tests/integration/test_api_agents``.


async def test_naming_a_base_that_does_not_exist_is_refused_by_id(api: ModuleType) -> None:
    """Checked before the write, like the tools are, and for the same reason.

    The link row's foreign key would refuse it at flush as an ``IntegrityError`` — the same
    exception a duplicate name produces — and the handler would answer 409 "an agent with that
    name already exists" to a request whose name was fine.
    """
    session = FakeSession(bases=[])

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents", json={**PAYLOAD, "knowledge_base_ids": [str(BASE_ID)]}
        )

    assert response.status_code == 422
    assert str(BASE_ID) in response.json()["detail"]
    assert response.json()["code"] == "unknown_knowledge_bases"


async def test_two_bases_on_different_embedding_models_are_refused(api: ModuleType) -> None:
    """§4.5, enforced where it can still be repaired.

    Allowed through, the agent works: both bases answer, every score is plausible, and the
    ranking between them is arbitrary. The only symptom is an agent that cites the wrong
    document, and nothing in a run's timeline points at the embedding model.
    """
    session = FakeSession(
        bases=[make_base_row(), make_base_row(OTHER_BASE_ID, model="another-model")]
    )

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents",
            json={**PAYLOAD, "knowledge_base_ids": [str(BASE_ID), str(OTHER_BASE_ID)]},
        )

    assert response.status_code == 422
    assert "same embedding model" in response.json()["detail"]
    assert response.json()["code"] == "mixed_embedding_models"


async def test_creating_an_agent_never_takes_a_column_from_the_body(api: ModuleType) -> None:
    """``AgentCreate`` declares no ``id`` and no ``status``, and the handler names each column.

    ``status`` is the one that matters beyond tidiness: it is the gate ``run_agent`` and the
    executor both read, and a client that could set it at creation could also set one
    neither of them recognises.
    """
    session = FakeSession()
    forged = uuid.UUID("22222222-2222-2222-2222-222222222222")

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents",
            json={**PAYLOAD, "id": str(forged), "status": "archived", "max_iterations": 3},
        )

    assert response.status_code == 201
    assert session.added[0].id != forged
    # The column's own default, not the value the body asked for.
    assert session.added[0].status == "active"
    # ``max_iterations`` is a declared field, so it is honoured; the other two are not.
    assert session.added[0].max_iterations == 3


async def test_an_agent_with_no_tools_costs_no_extra_query(api: ModuleType) -> None:
    """Most agents in Phase 1 have no tools, and asking about an empty list is a round trip.

    ``existing_ids`` returns early instead of compiling ``WHERE id IN ()``, which answers
    the same thing at the cost of a statement.
    """
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/agents", json=PAYLOAD)

    assert response.status_code == 201
    assert session.selects == []


async def test_a_duplicate_name_is_a_conflict(api: ModuleType) -> None:
    session = FakeSession(raises=integrity_error())

    async with client(api, session) as http:
        response = await http.post("/api/v1/agents", json=PAYLOAD)

    assert response.status_code == 409
    assert response.json()["detail"] == "an agent with that name already exists"
    assert response.json()["code"] == "agent_name_taken"
    assert session.calls[-1] == "rollback"


async def test_naming_a_tool_that_is_not_registered_is_not_reported_as_a_name_collision(
    api: ModuleType,
) -> None:
    """The link rows carry a foreign key, so an unknown id would be refused at flush.

    That refusal is an ``IntegrityError`` — the same exception a duplicate agent name
    produces, and nothing this layer reads off it says which constraint spoke. Left to the
    handler below it becomes 409 "an agent with that name already exists", which is the
    wrong status to act on and a false statement about a request whose name was fine.
    """
    session = FakeSession(known_tool_ids=[])

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents", json={**PAYLOAD, "tool_ids": [str(MISSING_TOOL_ID)]}
        )

    assert response.status_code == 422
    assert str(MISSING_TOOL_ID) in response.json()["detail"]
    assert response.json()["code"] == "unknown_tool_ids"
    # Nothing was written, and no transaction was opened to write it.
    assert session.added == []
    assert session.calls == []


async def test_the_unknown_ids_are_the_only_ones_named(api: ModuleType) -> None:
    """One trip through the form should not need one round trip per mistake."""
    session = FakeSession(known_tool_ids=[TOOL_ID])

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents",
            json={**PAYLOAD, "tool_ids": [str(TOOL_ID), str(MISSING_TOOL_ID)]},
        )

    detail = response.json()["detail"]
    assert str(MISSING_TOOL_ID) in detail
    assert str(TOOL_ID) not in detail


async def test_a_malformed_tool_id_is_a_422_and_reaches_no_session(api: ModuleType) -> None:
    """``tool_ids: list[uuid.UUID]``, so the conversion happens before the handler runs.

    Converted inside the handler it would sit in the ``try`` that only knows about database
    errors, and ``ValueError`` would leave as a 500 naming nothing.
    """
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/agents", json={**PAYLOAD, "tool_ids": ["nonsense"]})

    assert response.status_code == 422
    assert response.json()["detail"][0]["loc"] == ["body", "tool_ids", 0]
    assert session.calls == []


async def test_a_provider_param_the_adapter_would_refuse_never_reaches_the_database(
    api: ModuleType,
) -> None:
    """``base_url`` is the parameter that redirects the deployment's own key to another host.

    ``build_chat_model`` refuses it, but it runs in the worker — so without the check on
    ``AgentCreate`` the operator is told 201 and finds out from a run that failed minutes
    later, with the row already stored.
    """
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents",
            json={**PAYLOAD, "provider_params": {"base_url": "https://attacker.example"}},
        )

    assert response.status_code == 422
    assert "base_url" in str(response.json()["detail"])
    assert session.added == []


async def test_an_unsupported_provider_never_reaches_the_database(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/agents", json={**PAYLOAD, "provider": "openai"})

    assert response.status_code == 422
    assert session.added == []


# --- Running ---


async def test_running_an_agent_records_the_run_and_queues_it(
    api: ModuleType, queue: list[str]
) -> None:
    session = FakeSession(found=make_agent_row())

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "where is 42"})

    body = response.json()
    assert response.status_code == 202
    assert body["status"] == "pending"
    assert body["input"] == "where is 42"
    assert body["agent_id"] == str(AGENT_ID)
    assert queue == [body["id"]]
    assert isinstance(session.added[0], RunRow)


async def test_the_run_is_committed_before_it_is_published(
    api: ModuleType, queue: list[str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A worker can claim a run before the route's transaction closes.

    Published first, the worker's ``load`` looks for a run that is not committed yet and
    raises ``LookupError`` on a run that exists — recorded as a failure of a run nobody ran.
    The enqueue records into the session's own call list so the ordering across the two
    systems is one assertion.
    """
    session = FakeSession(found=make_agent_row())
    monkeypatch.setattr(routes, "enqueue_run", lambda run_id: session.calls.append("enqueue"))

    async with client(api, session) as http:
        await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "go"})

    assert session.calls == ["flush", "commit", "enqueue"]


async def test_the_publish_does_not_happen_on_the_event_loop(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """``delay`` is a blocking call, and Celery retries a failed publish with sleeps.

    Left on the loop, an unreachable broker stops this process — every request in flight,
    including the health check that would say why — for as long as the retry policy takes.
    """
    threads: list[int] = []
    monkeypatch.setattr(routes, "enqueue_run", lambda run_id: threads.append(get_ident()))

    async with client(api, FakeSession(found=make_agent_row())) as http:
        await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "go"})

    assert threads and threads[0] != get_ident()


@pytest.mark.parametrize("agent_status", ["paused", "archived"])
async def test_an_agent_that_is_not_active_does_not_run(
    api: ModuleType, queue: list[str], agent_status: str
) -> None:
    """``!= "active"``, not ``== "paused"``, and matching ``RunExecutor`` exactly.

    Read as an equality this gate starts running the agents it was written to stop the day a
    third status arrives, and the route and the executor then disagree about the same agent:
    one accepts the request, the other fails the run it created.
    """
    session = FakeSession(found=make_agent_row(status=agent_status))

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "go"})

    assert response.status_code == 409
    # One code for the gate, and a word that follows the status. The code is what the
    # interface translates and it is the same refusal either way; the sentence is what an
    # operator searches a log for, and "agent_paused" on an archived agent would send them
    # looking for a pause nobody applied.
    assert response.json()["code"] == "agent_not_active"
    assert response.json()["detail"] == (
        "agent_archived" if agent_status == "archived" else "agent_paused"
    )
    assert queue == []
    assert session.added == []


async def test_running_an_agent_that_is_not_there_is_a_404(
    api: ModuleType, queue: list[str]
) -> None:
    session = FakeSession(found=None)

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "go"})

    assert response.status_code == 404
    assert queue == []


async def test_an_empty_input_never_reaches_the_session(api: ModuleType) -> None:
    session = FakeSession(found=make_agent_row())

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": ""})

    assert response.status_code == 422
    assert session.calls == []


async def test_a_run_that_could_not_be_queued_is_failed_rather_than_left_pending(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The row is committed before the publish, so a broker outage strands it.

    Nothing else would ever end it: no worker was told about the run, and Phase 1 has no
    sweep over stale rows — and ``pending`` is also what a run merely waiting for a busy
    worker looks like, so it is not even visible as a fault. The 503 is what says the queue
    is the part that is down.
    """
    session = FakeSession(found=make_agent_row())
    failing_queue(monkeypatch, OSError("connection refused"))

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "go"})

    assert response.status_code == 503
    assert response.json()["detail"] == routes.RUN_NOT_QUEUED
    assert response.json()["code"] == "run_not_queued"
    assert session.calls == ["flush", "commit", "abandon", "commit"]


async def test_a_run_a_worker_already_took_is_reported_as_accepted(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A publish can reach the broker and the call still raise afterwards.

    The recovery is therefore conditional on the run still being pending — the same
    ``WHERE`` that stops two deliveries executing one run. Here it matches nothing, which
    can only mean somebody started the run: the message went out and the failure came after
    it. Answering 503 then sends the operator to resubmit work that is already running, and
    the provider is paid for it twice.
    """
    session = FakeSession(found=make_agent_row(), abandoned=False)
    failing_queue(monkeypatch, OSError("connection refused"))

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "go"})

    assert response.status_code == 202
    # One conditional statement and nothing else: no second attempt at writing anyway.
    assert session.calls == ["flush", "commit", "abandon", "commit"]


async def test_the_stored_error_is_the_sentence_the_caller_was_given(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The run row is where an operator looks afterwards; it should not say something else."""
    session = FakeSession(found=make_agent_row())
    failing_queue(monkeypatch, OSError("connection refused"))

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/agents/{AGENT_ID}/run", json={"input": "go"})

    assert response.json()["detail"] == routes.RUN_NOT_QUEUED
    assert "could not be queued" in routes.RUN_NOT_QUEUED


def test_the_route_reaches_celery_through_one_replaceable_function() -> None:
    """The import is inside ``enqueue_run``, and that is load-bearing.

    ``enxame.tasks.runs`` is the worker's composition root: importing it builds LangGraph,
    the Redis bus and the HTTP executor inside whatever process asked. The consequence is
    asserted in a clean interpreter by ``test_api_app``; the shape that produces it is
    asserted here, and it is the same shape every test above replaces.
    """
    assert not hasattr(routes, "execute_run")
    assert callable(routes.enqueue_run)


def test_the_task_is_published_under_the_run_s_own_id(monkeypatch: pytest.MonkeyPatch) -> None:
    """What makes a run cancellable, and the one thing about the publish that is not local.

    ``POST /runs/{id}/cancel`` revokes by task id and derives it from the run's id, so a
    publish that let Celery generate one would leave a run nobody can stop: the row would
    move to ``cancelled`` while its worker carried on. The two are a pair, and nothing else
    would notice them coming apart — the cancel route would succeed, revoke an id belonging
    to no task, and report success.

    Stubbed through ``sys.modules`` rather than by importing the real task, for the reason
    the test above states: importing ``enxame.tasks.runs`` builds the whole worker runtime.
    """
    published: dict[str, Any] = {}

    class FakeTask:
        @staticmethod
        def apply_async(args: list[str], task_id: str) -> None:
            published["args"] = args
            published["task_id"] = task_id

        @staticmethod
        def delay(run_id: str) -> None:  # pragma: no cover - the shape this must not use
            published["delay"] = run_id

    module = ModuleType("enxame.tasks.runs")
    module.execute_run = FakeTask  # type: ignore[attr-defined]
    monkeypatch.setitem(sys.modules, "enxame.tasks.runs", module)

    routes.enqueue_run("0192f0c0-0000-7000-8000-0000000000e1")

    assert published["args"] == ["0192f0c0-0000-7000-8000-0000000000e1"]
    assert published["task_id"] == "0192f0c0-0000-7000-8000-0000000000e1"
    assert "delay" not in published


async def test_a_link_row_is_written_per_distinct_tool(api: ModuleType) -> None:
    """A client naming the same tool twice would otherwise break the link table's key."""
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/agents", json={**PAYLOAD, "tool_ids": [str(TOOL_ID), str(TOOL_ID)]}
        )

    assert response.status_code == 201
    assert [type(row) for row in session.added] == [AgentRow, AgentToolRow]


async def test_an_agent_can_be_paused_and_let_run_again(api: ModuleType) -> None:
    """The gate Phase 1 implemented on both sides and left unreachable.

    ``agents.status`` and ``paused_reason`` were changeable only by SQL until this route: the
    refusal was tested, worked, and the integration test had to write the column directly to
    reach it.
    """
    row = make_agent_row()
    async with client(api, FakeSession(found=row)) as http:
        paused = await http.patch(
            f"/api/v1/agents/{AGENT_ID}",
            json={"status": "paused", "paused_reason": "spending too much"},
        )
        row.status, row.paused_reason = "paused", "spending too much"
        resumed = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"status": "active"})

    assert paused.status_code == 200
    assert paused.json()["status"] == "paused"
    assert resumed.json()["status"] == "active"
    # Only ``status`` was sent the second time, so the reason is left as it was rather than
    # cleared. That distinction is the whole difference between a PATCH and a PUT.
    assert row.paused_reason == "spending too much"


async def test_a_patch_may_clear_a_field_by_sending_null(api: ModuleType) -> None:
    row = make_agent_row()
    row.paused_reason = "spending too much"
    async with client(api, FakeSession(found=row)) as http:
        await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"paused_reason": None})

    assert row.paused_reason is None


async def test_a_patch_may_not_invent_a_status(api: ModuleType) -> None:
    """The refusal gates read ``!= "active"``, so an unknown status would stop every run of
    this agent with no way to say why. The literal is what keeps it to the three it knows.

    ``archived`` joined the two in Phase 4 and is asserted in
    ``TestArchivingAndDeletingAnAgent``; what is refused here is anything outside the set.
    """
    async with client(api, FakeSession(found=make_agent_row())) as http:
        response = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"status": "retired"})

    assert response.status_code == 422


async def test_memory_can_be_reset_from_the_interface(api: ModuleType) -> None:
    """§5.3's reinitialisation, and the only repair for a summary that went wrong.

    A memory is read on every call of every run, so a bad one is not a bad run — it is a bad
    agent until somebody clears it. Without this route the repair is a `psql` session.
    """
    row = make_agent_row()
    row.memory_summary, row.memory_summary_runs = "a confident falsehood", 7

    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"memory_summary": None})

    assert response.status_code == 200
    assert row.memory_summary is None
    # The count goes with it: it records how many runs the stored summary was built from, and
    # after a reset that number is zero. Left at 7 it would still lock correctly and would
    # report a summary of seven runs where there is none.
    assert row.memory_summary_runs == 0
    assert row.memory_updated_at is None


async def test_memory_can_be_switched_off_without_being_cleared(api: ModuleType) -> None:
    """Two different intentions: stop learning, and forget what was learned.

    The switch also stops the stored summary being *read* — see ``Agent.system_prompt`` —
    so keeping the text is not the same as keeping it in front of the model.
    """
    row = make_agent_row()
    row.memory_summary = "The customer prefers email."

    async with client(api, FakeSession(found=row)) as http:
        await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"memory_enabled": False})

    assert row.memory_enabled is False
    assert row.memory_summary == "The customer prefers email."


async def test_the_agent_page_shows_what_it_has_learned(api: ModuleType) -> None:
    """The summary is prompt content the operator never wrote and cannot otherwise see.

    Hidden, an agent that learned something wrong behaves oddly for a reason nothing on its
    page explains.
    """
    row = make_agent_row()
    row.memory_summary, row.memory_summary_runs = "The customer prefers email.", 3

    async with client(api, FakeSession(found=row)) as http:
        response = await http.get(f"/api/v1/agents/{AGENT_ID}")

    assert response.json()["memory_summary"] == "The customer prefers email."
    assert response.json()["memory_summary_runs"] == 3
    assert response.json()["memory_enabled"] is True


async def test_patching_an_unknown_agent_is_a_404(api: ModuleType) -> None:
    async with client(api, FakeSession(found=None)) as http:
        response = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"status": "paused"})

    assert response.status_code == 404


class TestEditingAnAgent:
    """`PATCH /agents/{id}` on the fields that were unreachable until this phase.

    Phase 1 shipped no `PATCH` at all; Phase 2 opened `status` and `paused_reason` so the
    pause gate could be reached, and left the rest with the versioning question attached. The
    decision recorded in the phase 4 plan (D3) is to edit now and version later: a run from
    yesterday is read under today's configuration, which is stated in the route's docstring
    and on the screen rather than solved here.

    What is *not* deferred is validating the edit as hard as the create. The interesting case
    is the third test: a patch naming only the provider has to be checked against the model
    already stored, because the pair is what decides whether a run can happen at all.
    """

    async def test_the_objective_can_be_rewritten(self, api: ModuleType) -> None:
        row = make_agent_row()
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(
                f"/api/v1/agents/{AGENT_ID}", json={"objective": "Answer about refunds."}
            )

        assert response.status_code == 200
        assert response.json()["objective"] == "Answer about refunds."
        assert row.objective == "Answer about refunds."

    async def test_an_untouched_field_is_left_alone(self, api: ModuleType) -> None:
        """`exclude_unset` is what makes this a partial update rather than a replacement."""
        row = make_agent_row(guidance="Be brief.")
        async with client(api, FakeSession(found=row)) as http:
            await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"name": "renamed"})

        assert row.name == "renamed"
        assert row.guidance == "Be brief."

    async def test_changing_the_provider_revalidates_the_model_already_stored(
        self, api: ModuleType
    ) -> None:
        """The case a field-by-field validator cannot see.

        The row holds `anthropic/claude-opus-5`. A patch naming only `google` leaves a pair
        no provider serves, and the run would fail minutes later with the vendor's own 404 —
        the exact failure the catalogue was built to remove. So the handler validates the
        *merged* agent, not the fields that arrived.
        """
        row = make_agent_row(provider="anthropic", model="claude-opus-5")
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"provider": "google"})

        assert response.status_code == 422
        assert response.json()["code"] == "agent_invalid"
        assert "claude-opus-5" in response.json()["detail"]
        # Nothing was written: a refused edit must not leave the row half-changed.
        assert row.provider == "anthropic"

    async def test_the_provider_and_model_can_be_changed_together(self, api: ModuleType) -> None:
        row = make_agent_row(provider="anthropic", model="claude-opus-5")
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(
                f"/api/v1/agents/{AGENT_ID}",
                json={"provider": "google", "model": "gemini-3.5-flash"},
            )

        assert response.status_code == 200
        assert row.provider == "google"
        assert row.model == "gemini-3.5-flash"

    async def test_a_model_the_provider_does_not_serve_is_refused(self, api: ModuleType) -> None:
        row = make_agent_row()
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(
                f"/api/v1/agents/{AGENT_ID}", json={"model": "gemini-3.5-flash"}
            )

        assert response.status_code == 422
        assert response.json()["code"] == "agent_invalid"

    async def test_the_tool_list_is_replaced_rather_than_added_to(self, api: ModuleType) -> None:
        row = make_agent_row(tools=[make_tool_row()])
        session = FakeSession(found=row, known_tool_ids=[TOOL_ID])

        async with client(api, session) as http:
            response = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"tool_ids": []})

        assert response.status_code == 200
        # The old links are removed before the new ones are written. Diffing would keep an
        # order the operator did not choose, and detaching a tool is the whole point of
        # sending a shorter list.
        assert "delete-links" in session.calls

    async def test_naming_a_tool_that_is_not_registered_is_refused_by_id(
        self, api: ModuleType
    ) -> None:
        row = make_agent_row()
        session = FakeSession(found=row, known_tool_ids=[TOOL_ID])

        async with client(api, session) as http:
            response = await http.patch(
                f"/api/v1/agents/{AGENT_ID}", json={"tool_ids": [str(MISSING_TOOL_ID)]}
            )

        assert response.status_code == 422
        assert response.json()["code"] == "unknown_tool_ids"
        assert str(MISSING_TOOL_ID) in response.json()["detail"]
        assert "delete-links" not in session.calls

    async def test_a_name_another_agent_holds_is_a_conflict(self, api: ModuleType) -> None:
        session = FakeSession(found=make_agent_row(), raises=integrity_error())

        async with client(api, session) as http:
            response = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"name": "taken"})

        assert response.status_code == 409
        assert response.json()["code"] == "agent_name_taken"
        assert session.calls[-1] == "rollback"

    async def test_pausing_still_works_and_needs_no_revalidation(self, api: ModuleType) -> None:
        """The Phase 2 behaviour, unchanged: a patch carrying only state touches no validator."""
        row = make_agent_row()
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(
                f"/api/v1/agents/{AGENT_ID}",
                json={"status": "paused", "paused_reason": "too chatty"},
            )

        assert response.status_code == 200
        assert row.status == "paused"
        assert row.paused_reason == "too chatty"


class TestArchivingAndDeletingAnAgent:
    """Removing an agent without removing what it did.

    `runs.agent_id` is `ON DELETE CASCADE`, so a plain delete takes the agent's whole history
    of runs, steps and cost with it — and the agent somebody wants to delete is usually the
    one that spent too much, which is exactly the record worth keeping. So `DELETE` passes
    only for an agent that has never run, and everything else archives.
    """

    async def test_an_agent_that_never_ran_can_be_deleted(self, api: ModuleType) -> None:
        row = make_agent_row()
        session = FakeSession(found=row, run_count=0)

        async with client(api, session) as http:
            response = await http.delete(f"/api/v1/agents/{AGENT_ID}")

        assert response.status_code == 204
        assert session.deleted == [row]

    async def test_an_agent_with_history_is_refused_and_told_what_to_do(
        self, api: ModuleType
    ) -> None:
        session = FakeSession(found=make_agent_row(), run_count=7)

        async with client(api, session) as http:
            response = await http.delete(f"/api/v1/agents/{AGENT_ID}")

        assert response.status_code == 409
        assert response.json()["code"] == "agent_has_runs"
        # The refusal names the alternative. A 409 that only says no sends the operator to
        # delete the runs, which is the record they were trying not to lose.
        assert "archive" in response.json()["detail"]
        assert session.deleted == []

    async def test_deleting_an_agent_that_is_not_there_is_a_404(self, api: ModuleType) -> None:
        async with client(api, FakeSession(found=None)) as http:
            response = await http.delete(f"/api/v1/agents/{AGENT_ID}")

        assert response.status_code == 404
        assert response.json()["code"] == "agent_not_found"

    async def test_an_agent_can_be_archived(self, api: ModuleType) -> None:
        row = make_agent_row()
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(f"/api/v1/agents/{AGENT_ID}", json={"status": "archived"})

        assert response.status_code == 200
        assert row.status == "archived"

    async def test_the_list_asks_the_database_to_leave_archived_agents_out(
        self, api: ModuleType
    ) -> None:
        """The catalogue is what can be *used*, and an archived agent refuses every run.

        Asserted on the statement rather than on the rows, because the double answers every
        select with whatever it was given — a filter it cannot apply is a filter it cannot
        demonstrate. That Postgres honours the clause is the integration suite's claim.
        """
        session = FakeSession(rows=[make_agent_row()])

        async with client(api, session) as http:
            await http.get("/api/v1/agents")

        assert "status !=" in str(session.selects[0])

    async def test_asking_for_them_includes_them(self, api: ModuleType) -> None:
        """Their runs link to them, and a timeline whose agent cannot be read is a hole."""
        session = FakeSession(rows=[make_agent_row()])

        async with client(api, session) as http:
            await http.get("/api/v1/agents?include_archived=true")

        assert "status !=" not in str(session.selects[0])


class TestTheMonthlyCeiling:
    """The cap on the agent, and the one route that undoes what it did.

    The arithmetic lives in `domain.governance` and the writing in `services.cost_ceiling`;
    what these cover is the shape at the edge — that the number can be set and read back, and
    that resuming records the override without which the next run would repause the agent.
    """

    async def test_a_ceiling_can_be_set_at_registration(self, api: ModuleType) -> None:
        session = FakeSession()

        async with client(api, session) as http:
            response = await http.post(
                "/api/v1/agents", json={**PAYLOAD, "monthly_cap_cents": "250.5"}
            )

        assert response.status_code == 201
        # A string on the wire, like `runs.cost_cents`: the column is NUMERIC and a JSON
        # number would round a figure that is exact on both sides. Compared as a number
        # rather than by its text, because how many trailing zeroes a NUMERIC(12,4) comes
        # back with is Postgres's answer and this session is a double.
        assert Decimal(response.json()["monthly_cap_cents"]) == Decimal("250.5")

    async def test_no_ceiling_is_the_default(self, api: ModuleType) -> None:
        async with client(api, FakeSession()) as http:
            response = await http.post("/api/v1/agents", json=PAYLOAD)

        # Null, not zero. Zero is a ceiling of zero, which is a different and legitimate
        # thing — and a default of zero would stop every agent on its first run.
        assert response.json()["monthly_cap_cents"] is None

    async def test_a_negative_ceiling_is_refused(self, api: ModuleType) -> None:
        async with client(api, FakeSession()) as http:
            response = await http.post(
                "/api/v1/agents", json={**PAYLOAD, "monthly_cap_cents": "-1"}
            )

        assert response.status_code == 422

    async def test_the_ceiling_can_be_changed_later(self, api: ModuleType) -> None:
        row = make_agent_row()
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(
                f"/api/v1/agents/{AGENT_ID}", json={"monthly_cap_cents": "50"}
            )

        assert response.status_code == 200
        assert row.monthly_cap_cents == Decimal(50)

    async def test_the_ceiling_can_be_removed(self, api: ModuleType) -> None:
        """`null` is how an operator says "no ceiling", and it has to be distinguishable from
        not mentioning the field at all — which is what `exclude_unset` is for."""
        row = make_agent_row(monthly_cap_cents=Decimal(50))
        async with client(api, FakeSession(found=row)) as http:
            response = await http.patch(
                f"/api/v1/agents/{AGENT_ID}", json={"monthly_cap_cents": None}
            )

        assert response.status_code == 200
        assert row.monthly_cap_cents is None

    async def test_resuming_a_cost_pause_records_the_override(self, api: ModuleType) -> None:
        """D2 of the phase 4 plan, and the reason this route exists at all.

        The month's spend does not go down when an agent is resumed — those runs happened. So
        without a mark the next run ends, the service sums the same month, finds the same
        excess and pauses the agent again: the operator's decision would last exactly one run
        and the button would be decorative.
        """
        row = make_agent_row(status="paused", paused_reason="monthly_cost_cap")

        async with client(api, FakeSession(found=row)) as http:
            response = await http.post(f"/api/v1/agents/{AGENT_ID}/resume")

        assert response.status_code == 200
        assert row.status == "active"
        assert row.paused_reason is None
        assert row.cap_override_month is not None

    async def test_resuming_an_ordinary_pause_records_no_override(self, api: ModuleType) -> None:
        """An agent paused by hand has nothing to override: the ceiling never stopped it, and
        writing a mark would silently switch off a ceiling nobody was near."""
        row = make_agent_row(status="paused", paused_reason="too chatty")

        async with client(api, FakeSession(found=row)) as http:
            await http.post(f"/api/v1/agents/{AGENT_ID}/resume")

        assert row.status == "active"
        assert row.cap_override_month is None

    async def test_resuming_an_active_agent_changes_nothing(self, api: ModuleType) -> None:
        """Idempotent on purpose: two clicks, a stale page, a retried request. Answering 409
        would make the second one look like a fault when the agent is in the state asked for.
        """
        row = make_agent_row(status="active")

        async with client(api, FakeSession(found=row)) as http:
            response = await http.post(f"/api/v1/agents/{AGENT_ID}/resume")

        assert response.status_code == 200
        assert row.cap_override_month is None

    async def test_resuming_an_archived_agent_is_refused(self, api: ModuleType) -> None:
        """Archiving is a decision somebody made about an agent they finished with, not a
        stop to be lifted by the button that lifts pauses. Bringing one back is an edit."""
        row = make_agent_row(status="archived")

        async with client(api, FakeSession(found=row)) as http:
            response = await http.post(f"/api/v1/agents/{AGENT_ID}/resume")

        assert response.status_code == 409
        assert response.json()["code"] == "agent_archived"
        assert row.status == "archived"

    async def test_resuming_an_agent_that_is_not_there_is_a_404(self, api: ModuleType) -> None:
        async with client(api, FakeSession(found=None)) as http:
            response = await http.post(f"/api/v1/agents/{AGENT_ID}/resume")

        assert response.status_code == 404


# --- the catalogue against the key ---


async def test_a_model_the_key_cannot_reach_is_refused_at_registration(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The fault that cost a live run in three phases running, refused where it is cheap.

    ``PROVIDERS`` is hand-kept and says what the *code* can ask for; what a particular key is
    entitled to is a question only the vendor answers. Stored unchecked, the answer arrives as
    a 404 inside a worker, minutes later, in the vendor's words — and the Phase 4 verification
    found exactly that: ``gemini-2.5-flash`` sits in the catalogue, the form offers it, and the
    key is refused with "no longer available to new users".
    """

    async def refuses(provider: str, model: str) -> None:
        raise RuntimeError("404 NOT_FOUND: this model is no longer available to new users")

    monkeypatch.setattr(routes, "probe_model", refuses)
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/agents", json={**PAYLOAD, "model": "gemini-2.5-flash"})

    assert response.status_code == 422
    assert response.json()["code"] == "model_unreachable"
    # Refused before anything is written: the point of checking here rather than at run time.
    assert session.added == []


async def test_registration_asks_about_the_pair_it_is_about_to_store(
    api: ModuleType, reachable: list[tuple[str, str]]
) -> None:
    async with client(api, FakeSession()) as http:
        response = await http.post(
            "/api/v1/agents", json={**PAYLOAD, "provider": "google", "model": "gemini-3.5-flash"}
        )

    assert response.status_code == 201
    assert reachable == [("google", "gemini-3.5-flash")]


async def test_an_edit_that_names_no_model_spends_no_probe(
    api: ModuleType, reachable: list[tuple[str, str]]
) -> None:
    """A probe is a paid request. Renaming an agent is not a reason to make one."""
    row = make_agent_row()

    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/agents/{AGENT_ID}", json={"guidance": "Answer in one sentence."}
        )

    assert response.status_code == 200
    assert reachable == []


async def test_an_edit_that_names_a_model_is_checked_like_a_registration(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The pair is what is checked, not the field that changed — an edit naming only the
    model is stored beside a provider the agent already had."""

    async def refuses(provider: str, model: str) -> None:
        raise RuntimeError("404 NOT_FOUND")

    monkeypatch.setattr(routes, "probe_model", refuses)
    row = make_agent_row()

    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/agents/{AGENT_ID}", json={"model": "claude-haiku-4-5"}
        )

    assert response.status_code == 422
    assert response.json()["code"] == "model_unreachable"
    assert row.model != "claude-haiku-4-5"

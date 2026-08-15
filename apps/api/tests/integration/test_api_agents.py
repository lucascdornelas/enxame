"""Agent registration and manual runs against a real Postgres and a real Redis.

Everything decidable without a server is in ``tests/unit/test_api_agent_routes.py`` — which
status each refusal becomes, the order of the writes, the validation rules. What is left
here is what only the real thing can answer:

* that ``AgentRepository.create`` really produces an agent whose tools come back attached,
  which depends on a refresh the async session cannot perform lazily;
* that a duplicate name really is an ``IntegrityError`` and not something else;
* that the foreign key on ``agent_tools`` is what the route's pre-check stands in front of;
* that ``delay`` against a live broker returns rather than raising — the unit suite can only
  say what happens when it raises;
* and that the conditional UPDATE recovering a run that could not be queued really matches
  the row the route just committed.

No worker is running, so a queued run stays ``pending``. That is deliberate: this file is
about the API's half of the handoff.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import func, select
from sqlalchemy.exc import IntegrityError

from enxame.api.main import create_app
from enxame.api.routes import agents as routes
from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, AgentSubagentRow, KnowledgeBaseRow, RunRow
from enxame.db.repositories import AgentRepository, SubagentLink

pytestmark = pytest.mark.integration

TOOL: dict[str, Any] = {
    "kind": "http",
    "name": "get_order",
    "description": "Look up an order. Use it when the user quotes an order number.",
    "input_schema": {"type": "object", "properties": {"order_id": {"type": "string"}}},
    "config": {"method": "GET", "url_template": "https://api.example.com/orders/{order_id}"},
}


def unique(prefix: str) -> str:
    """A name no earlier run of this suite has taken; both tables enforce uniqueness."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def agent_body(name: str, **overrides: Any) -> dict[str, Any]:
    return {"name": name, "objective": "Answer questions about orders."} | overrides


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


async def runs_of(agent_id: str) -> list[RunRow]:
    async with get_session_factory()() as session:
        result = await session.execute(select(RunRow).where(RunRow.agent_id == uuid.UUID(agent_id)))
        return list(result.scalars())


def refuse_to_queue(run_id: str) -> None:
    raise OSError("connection refused")


async def test_create_then_read_an_agent_with_a_tool_attached() -> None:
    async with await client() as http:
        tool = await http.post("/api/v1/tools", json={**TOOL, "name": unique("t")})
        tool_id = tool.json()["id"]

        created = await http.post(
            "/api/v1/agents", json=agent_body(unique("agent"), tool_ids=[tool_id])
        )
        assert created.status_code == 201
        # The link rows are written as rows rather than through the relationship, so this
        # comes back populated only because ``create`` refreshes the instance. Without it
        # the response reports an agent with no tools immediately after creating one with
        # tools.
        assert created.json()["tool_ids"] == [tool_id]
        # A server default, readable after the commit only if it was fetched with the
        # INSERT; a lazy refresh here would raise ``MissingGreenlet`` under asyncio.
        assert created.json()["created_at"]

        fetched = await http.get(f"/api/v1/agents/{created.json()['id']}")

    assert fetched.json()["tool_ids"] == [tool_id]
    assert fetched.json()["status"] == "active"


async def a_base(model: str = "a-model", dim: int = 384) -> uuid.UUID:
    """A knowledge base written directly: its route is Task 11's, this needs only the row."""
    async with get_session_factory()() as session:
        base = KnowledgeBaseRow(
            name=unique("base"),
            description="Operational runbooks.",
            embedding_provider="fastembed",
            embedding_model=model,
            embedding_dim=dim,
        )
        session.add(base)
        await session.commit()
        return base.id


async def test_an_agent_comes_back_holding_the_bases_it_was_created_with() -> None:
    """The same refresh the tools depend on, over the second relationship.

    Both are loaded ``selectin`` for the worker's sake — it builds a graph from an agent long
    after the session is gone — so this is also where that eager load is exercised end to end.
    """
    base_id = str(await a_base())

    async with await client() as http:
        created = await http.post(
            "/api/v1/agents", json=agent_body(unique("agent"), knowledge_base_ids=[base_id])
        )
        assert created.status_code == 201
        assert created.json()["knowledge_base_ids"] == [base_id]

        fetched = await http.get(f"/api/v1/agents/{created.json()['id']}")

    assert fetched.json()["knowledge_base_ids"] == [base_id]


async def test_an_agent_loaded_for_a_run_carries_its_bases() -> None:
    """``to_agent`` is what the worker builds a graph from, and the search tool comes from
    ``agent.knowledge_bases``. A relationship that did not load leaves an agent that quietly
    has no search tool — a capability missing with nothing reporting it."""
    base_id = await a_base()

    async with await client() as http:
        created = await http.post(
            "/api/v1/agents", json=agent_body(unique("agent"), knowledge_base_ids=[str(base_id)])
        )

    async with get_session_factory()() as session:
        agent = await AgentRepository(session).get_domain(uuid.UUID(created.json()["id"]))

    assert agent is not None
    assert [base.id for base in agent.knowledge_bases] == [str(base_id)]
    assert agent.knowledge_bases[0].embedding_dim == 384


async def test_two_bases_on_different_models_leave_no_agent_behind() -> None:
    """§4.5 refused against the real rows, and refused *before* anything is written.

    Registering the same name afterwards is how "wrote nothing" is observed at all.
    """
    name = unique("agent")
    first = str(await a_base(model="a-model"))
    second = str(await a_base(model="another-model", dim=384))

    async with await client() as http:
        refused = await http.post(
            "/api/v1/agents", json=agent_body(name, knowledge_base_ids=[first, second])
        )
        retried = await http.post("/api/v1/agents", json=agent_body(name))

    assert refused.status_code == 422
    assert "same embedding model" in refused.json()["detail"]
    assert retried.status_code == 201


async def test_a_repeated_name_is_a_conflict() -> None:
    """The unique constraint is the database's, and the 409 is this route reading it."""
    body = agent_body(unique("agent"))

    async with await client() as http:
        first = await http.post("/api/v1/agents", json=body)
        second = await http.post("/api/v1/agents", json=body)

    assert first.status_code == 201
    assert second.status_code == 409


async def test_naming_a_tool_that_does_not_exist_writes_nothing() -> None:
    """The pre-check is what keeps the foreign key's refusal from reading as a name clash.

    Against the real schema, because the claim it rests on is about the real schema:
    ``agent_tools.tool_id`` references ``tools.id``, so without the check this body reaches
    the flush and comes back as a 409 about a name nobody had taken. Registering the same
    name afterwards is how "wrote nothing" is observed at all.
    """
    name = unique("agent")

    async with await client() as http:
        refused = await http.post(
            "/api/v1/agents", json=agent_body(name, tool_ids=[str(uuid.uuid4())])
        )
        retried = await http.post("/api/v1/agents", json=agent_body(name))

    assert refused.status_code == 422
    assert retried.status_code == 201


async def test_running_an_agent_queues_it_against_a_live_broker() -> None:
    """``delay`` publishes for real here. Nothing consumes it, so the run stays pending."""
    async with await client() as http:
        agent = await http.post("/api/v1/agents", json=agent_body(unique("agent")))
        response = await http.post(
            f"/api/v1/agents/{agent.json()['id']}/run", json={"input": "where is order 42"}
        )

    assert response.status_code == 202
    assert response.json()["status"] == "pending"

    rows = await runs_of(agent.json()["id"])
    assert [row.status for row in rows] == ["pending"]
    assert rows[0].input == "where is order 42"


async def test_a_run_that_could_not_be_queued_is_failed_in_the_database(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """The recovery is a conditional UPDATE, and this is where it meets a real row.

    The unit suite asserts that the route issues it and respects its answer; what a session
    double cannot show is that ``WHERE status = 'pending'`` matches the row the route
    committed a moment earlier. If it did not, the run would sit in ``pending`` for ever
    with no worker that will ever claim it — indistinguishable from one merely waiting.
    """
    monkeypatch.setattr(routes, "enqueue_run", refuse_to_queue)

    async with await client() as http:
        agent = await http.post("/api/v1/agents", json=agent_body(unique("agent")))
        response = await http.post(f"/api/v1/agents/{agent.json()['id']}/run", json={"input": "go"})

    assert response.status_code == 503

    # The 503 carries no run id, so the row is found through the agent it belongs to.
    rows = await runs_of(agent.json()["id"])
    assert [row.status for row in rows] == ["failed"]
    assert rows[0].error == routes.RUN_NOT_QUEUED
    assert rows[0].finished_at is not None
    # It never started, so nothing pretends it did.
    assert rows[0].started_at is None


async def test_a_paused_agent_is_refused_before_a_run_row_exists() -> None:
    """Phase 1 has no route that pauses an agent, so the column is written directly."""
    async with await client() as http:
        created = await http.post("/api/v1/agents", json=agent_body(unique("agent")))
    agent_id = created.json()["id"]

    async with get_session_factory()() as session:
        row = await session.get(AgentRow, uuid.UUID(agent_id))
        assert row is not None
        row.status = "paused"
        await session.commit()

    async with await client() as http:
        response = await http.post(f"/api/v1/agents/{agent_id}/run", json={"input": "go"})

    assert response.status_code == 409
    assert response.json()["detail"] == "agent_paused"

    async with get_session_factory()() as session:
        queued = await session.scalar(
            select(func.count()).select_from(RunRow).where(RunRow.agent_id == uuid.UUID(agent_id))
        )

    assert queued == 0


# --- delegation links, which only Postgres can answer for ---


async def make_agent(name: str) -> AgentRow:
    async with get_session_factory()() as session:
        row = await AgentRepository(session).create(tool_ids=[], name=unique(name), objective="x")
        await session.commit()
        return row


async def test_a_coordinator_comes_back_holding_the_agent_it_delegates_to() -> None:
    """The link, the alias and the hint survive a round trip, and so does the far agent.

    ``selectin`` on both relationships is what makes this true outside a request — the run
    executor loads an agent from a session it then closes, so a lazy load here would raise
    ``MissingGreenlet`` inside a worker, naming nothing that leads back to the model.
    """
    coordinator = await make_agent("coord")
    sub = await make_agent("sub")

    async with get_session_factory()() as session:
        repo = AgentRepository(session)
        row = await repo.get_row(coordinator.id)
        assert row is not None
        await repo.replace_links(
            row,
            subagents=[
                SubagentLink(subagent_id=sub.id, alias="pesquisa", task_hint="Looks things up.")
            ],
        )
        await session.commit()

    async with get_session_factory()() as session:
        agent = await AgentRepository(session).get_domain(coordinator.id)

    assert agent is not None
    assert [s.alias for s in agent.subagents] == ["pesquisa"]
    assert agent.subagents[0].agent.id == str(sub.id)
    # Depth 1: the agent on the far side has none of its own, which is what stops the
    # recursion in ``to_agent``.
    assert agent.subagents[0].agent.subagents == []


async def test_an_empty_list_detaches_every_subagent() -> None:
    """``[]`` means "delegate to nobody" and ``None`` means "not mentioned in this patch".

    Truthiness cannot tell those apart, and the first is a legitimate edit — a coordinator
    that should stop handing work out.
    """
    coordinator = await make_agent("coord")
    sub = await make_agent("sub")

    async with get_session_factory()() as session:
        repo = AgentRepository(session)
        row = await repo.get_row(coordinator.id)
        assert row is not None
        await repo.replace_links(
            row, subagents=[SubagentLink(subagent_id=sub.id, alias="a", task_hint="h")]
        )
        await session.commit()

    async with get_session_factory()() as session:
        repo = AgentRepository(session)
        row = await repo.get_row(coordinator.id)
        assert row is not None
        await repo.replace_links(row, subagents=[])
        await session.commit()

    async with get_session_factory()() as session:
        agent = await AgentRepository(session).get_domain(coordinator.id)

    assert agent is not None
    assert agent.subagents == []


async def test_deleting_an_agent_another_one_delegates_to_is_refused() -> None:
    """``ON DELETE RESTRICT``, asserted against the database that enforces it.

    A double would report this as held while testing nothing. What it protects is a
    coordinator silently losing a capability it still lists — the same failure ``tool_in_use``
    refuses from the other side.
    """
    coordinator = await make_agent("coord")
    sub = await make_agent("sub")

    async with get_session_factory()() as session:
        repo = AgentRepository(session)
        row = await repo.get_row(coordinator.id)
        assert row is not None
        await repo.replace_links(
            row, subagents=[SubagentLink(subagent_id=sub.id, alias="a", task_hint="h")]
        )
        await session.commit()

    async with get_session_factory()() as session:
        repo = AgentRepository(session)
        doomed = await repo.get_row(sub.id)
        assert doomed is not None
        await repo.delete(doomed)
        with pytest.raises(IntegrityError):
            await session.commit()


async def test_deleting_a_coordinator_takes_its_delegation_configuration_with_it() -> None:
    """``ON DELETE CASCADE`` on the other column, and the asymmetry is the design: the
    configuration is a property of the coordinator, and the agent it points at is not."""
    coordinator = await make_agent("coord")
    sub = await make_agent("sub")

    async with get_session_factory()() as session:
        repo = AgentRepository(session)
        row = await repo.get_row(coordinator.id)
        assert row is not None
        await repo.replace_links(
            row, subagents=[SubagentLink(subagent_id=sub.id, alias="a", task_hint="h")]
        )
        await session.commit()

    async with get_session_factory()() as session:
        repo = AgentRepository(session)
        row = await repo.get_row(coordinator.id)
        assert row is not None
        await repo.delete(row)
        await session.commit()

    async with get_session_factory()() as session:
        left = await session.execute(
            select(func.count())
            .select_from(AgentSubagentRow)
            .where(AgentSubagentRow.coordinator_id == coordinator.id)
        )
        assert left.scalar_one() == 0
        # The subagent itself is untouched: it was never the coordinator's to delete.
        assert await AgentRepository(session).get_row(sub.id) is not None


# --- what the registration route refuses, against the rows it reads them from ---


async def created(body: dict[str, Any]) -> tuple[int, dict[str, Any]]:
    async with await client() as http:
        response = await http.post("/api/v1/agents", json=body)
    return response.status_code, response.json()


async def test_a_coordinator_can_be_registered_with_its_subagents() -> None:
    sub = await make_agent("sub")

    status, body = await created(
        agent_body(
            unique("coord"),
            subagents=[
                {"subagent_id": str(sub.id), "alias": "pesquisa", "task_hint": "Looks things up."}
            ],
        )
    )

    assert status == 201
    assert body["subagents"] == [
        {"subagent_id": str(sub.id), "alias": "pesquisa", "task_hint": "Looks things up."}
    ]


async def test_an_agent_that_does_not_exist_cannot_be_delegated_to() -> None:
    status, body = await created(
        agent_body(
            unique("coord"),
            subagents=[
                {"subagent_id": str(uuid.uuid4()), "alias": "ghost", "task_hint": "nothing"}
            ],
        )
    )

    assert status == 422
    assert body["code"] == "unknown_subagents"


async def test_an_archived_agent_cannot_be_delegated_to() -> None:
    """It refuses every run, so a coordinator holding one has a tool that always fails.

    Refused at registration rather than found mid-run, which is the argument the whole
    validation block in this route rests on.
    """
    sub = await make_agent("sub")
    async with get_session_factory()() as session:
        row = await AgentRepository(session).get_row(sub.id)
        assert row is not None
        row.status = "archived"
        await session.commit()

    status, body = await created(
        agent_body(
            unique("coord"),
            subagents=[{"subagent_id": str(sub.id), "alias": "put_away", "task_hint": "x"}],
        )
    )

    assert status == 422
    assert body["code"] == "subagent_not_active"


async def test_delegation_does_not_go_two_levels_deep() -> None:
    """A coordinator may not be somebody else's subagent, in either order of editing."""
    leaf = await make_agent("leaf")
    _, middle = await created(
        agent_body(
            unique("middle"),
            subagents=[{"subagent_id": str(leaf.id), "alias": "leaf", "task_hint": "x"}],
        )
    )

    # Downwards: pointing at an agent that already delegates.
    status, body = await created(
        agent_body(
            unique("top"),
            subagents=[{"subagent_id": middle["id"], "alias": "middle", "task_hint": "x"}],
        )
    )
    assert status == 422
    assert body["code"] == "subagent_depth_exceeded"

    # Upwards: giving subagents to an agent that is already one. Same rule, other direction,
    # and checking only the first would leave this order as the way to build it.
    another = await make_agent("another")
    async with await client() as http:
        response = await http.patch(
            f"/api/v1/agents/{leaf.id}",
            json={
                "subagents": [
                    {"subagent_id": str(another.id), "alias": "another", "task_hint": "x"}
                ]
            },
        )
    assert response.status_code == 422
    assert response.json()["code"] == "subagent_depth_exceeded"


async def test_an_agent_cannot_delegate_to_itself() -> None:
    coordinator = await make_agent("coord")

    async with await client() as http:
        response = await http.patch(
            f"/api/v1/agents/{coordinator.id}",
            json={
                "subagents": [{"subagent_id": str(coordinator.id), "alias": "me", "task_hint": "x"}]
            },
        )

    assert response.status_code == 422
    assert response.json()["code"] == "subagent_is_self"


async def test_an_edit_that_names_no_subagents_leaves_them_alone() -> None:
    """``None`` is "not mentioned", and only ``[]`` detaches. A rename must not silently
    strip a coordinator of everything it delegates to."""
    sub = await make_agent("sub")
    _, coordinator = await created(
        agent_body(
            unique("coord"),
            subagents=[{"subagent_id": str(sub.id), "alias": "keep", "task_hint": "x"}],
        )
    )

    async with await client() as http:
        response = await http.patch(
            f"/api/v1/agents/{coordinator['id']}", json={"guidance": "Be brief."}
        )

    assert response.status_code == 200
    assert [entry["alias"] for entry in response.json()["subagents"]] == ["keep"]


async def test_deleting_an_agent_that_is_delegated_to_is_a_conflict() -> None:
    """The 409 the ``RESTRICT`` produces, named rather than surfaced as a 500."""
    sub = await make_agent("sub")
    await created(
        agent_body(
            unique("coord"),
            subagents=[{"subagent_id": str(sub.id), "alias": "held", "task_hint": "x"}],
        )
    )

    async with await client() as http:
        response = await http.delete(f"/api/v1/agents/{sub.id}")

    assert response.status_code == 409
    assert response.json()["code"] == "subagent_in_use"

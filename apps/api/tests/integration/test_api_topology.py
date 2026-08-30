"""``GET /topology`` against a real Postgres — the graph as the stored rows describe it.

Everything decidable without a server is in
``tests/unit/test_api_topology_routes.py``: the shape of a node, how a trigger becomes an
edge, and the assembly rules. What is left here is that a real read produces it — that the
eager loads ``AgentRepository.list`` depends on come back populated outside a double, and
that a scenario registered through the ordinary routes (subagents, a cron trigger, a cycle of
``agent_completion`` triggers) reads back as the topology it describes.

The graph has no filter, so every assertion here is a membership check against the whole
response rather than an equality on it — other data in this shared database is not this
suite's to assume away.
"""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.db.base import get_session_factory
from enxame.db.models import TriggerRow

pytestmark = pytest.mark.integration


def unique(prefix: str) -> str:
    """A name no earlier run of this suite has taken; the agents table enforces uniqueness."""
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


def agent_body(name: str, **overrides: Any) -> dict[str, Any]:
    return {"name": name, "objective": "Do something useful."} | overrides


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


async def topology() -> dict[str, Any]:
    async with await client() as http:
        response = await http.get("/api/v1/topology")
    assert response.status_code == 200
    return response.json()


async def create_agent(http: AsyncClient, name: str, **overrides: Any) -> dict[str, Any]:
    response = await http.post("/api/v1/agents", json=agent_body(name, **overrides))
    assert response.status_code == 201
    return response.json()


async def add_agent_completion_trigger(
    source_id: str, target_id: str, name: str, *, enabled: bool = True
) -> None:
    """Written directly to the table, like ``tests/integration/test_chaining.py`` does: there
    is no route test for trigger creation in this suite to reuse, and this type needs only the
    row to exist for the topology route to read."""
    async with get_session_factory()() as session:
        session.add(
            TriggerRow(
                name=name,
                type="agent_completion",
                agent_id=uuid.UUID(target_id),
                source_agent_id=uuid.UUID(source_id),
                on_status=["succeeded"],
                input_template="{{ source.output }}",
                enabled=enabled,
            )
        )
        await session.commit()


async def test_a_coordinator_and_subagent_read_back_as_a_delegation_edge() -> None:
    async with await client() as http:
        subagent = await create_agent(http, unique("sub"))
        coordinator = await create_agent(
            http,
            unique("coord"),
            subagents=[
                {"subagent_id": subagent["id"], "alias": "helper", "task_hint": "Helps out."}
            ],
        )

    body = await topology()
    node_ids = {node["id"] for node in body["nodes"]}
    assert coordinator["id"] in node_ids
    assert subagent["id"] in node_ids
    assert {
        "from_id": coordinator["id"],
        "to_id": subagent["id"],
        "kind": "delegation",
        "enabled": True,
    } in body["edges"]

    coordinator_node = next(n for n in body["nodes"] if n["id"] == coordinator["id"])
    assert coordinator_node["subagent_count"] == 1


async def test_a_cron_trigger_reads_back_as_a_node_and_an_edge() -> None:
    async with await client() as http:
        agent = await create_agent(http, unique("scheduled"))
        created = await http.post(
            "/api/v1/triggers",
            json={
                "name": unique("daily"),
                "type": "cron",
                "agent_id": agent["id"],
                "input_template": "Run the daily job.",
                "cron_expression": "0 8 * * *",
                "timezone": "America/Sao_Paulo",
            },
        )
        assert created.status_code == 201
        trigger_id = created.json()["id"]

    body = await topology()
    trigger_node = next(n for n in body["nodes"] if n["id"] == trigger_id)
    assert trigger_node["kind"] == "trigger"
    assert trigger_node["type"] == "cron"
    assert trigger_node["cron_expression"] == "0 8 * * *"
    assert {
        "from_id": trigger_id,
        "to_id": agent["id"],
        "kind": "trigger",
        "enabled": True,
    } in body["edges"]


async def test_a_chaining_cycle_reads_back_without_a_trigger_node_for_either_side() -> None:
    async with await client() as http:
        first = await create_agent(http, unique("a"))
        second = await create_agent(http, unique("b"))

    await add_agent_completion_trigger(first["id"], second["id"], unique("a-to-b"))
    await add_agent_completion_trigger(second["id"], first["id"], unique("b-to-a"))

    body = await topology()
    trigger_node_ids = {n["id"] for n in body["nodes"] if n["kind"] == "trigger"}
    # Neither trigger row became a node: an ``agent_completion`` row is folded into an edge.
    assert trigger_node_ids.isdisjoint({first["id"], second["id"]})
    agent_node_ids = {n["id"] for n in body["nodes"] if n["kind"] == "agent"}
    assert {first["id"], second["id"]} <= agent_node_ids

    edges = {(edge["from_id"], edge["to_id"], edge["kind"]) for edge in body["edges"]}
    assert (first["id"], second["id"], "chaining") in edges
    assert (second["id"], first["id"], "chaining") in edges


async def test_a_disabled_chaining_trigger_reads_back_as_a_disabled_edge() -> None:
    async with await client() as http:
        source = await create_agent(http, unique("src"))
        target = await create_agent(http, unique("dst"))

    await add_agent_completion_trigger(source["id"], target["id"], unique("off"), enabled=False)

    body = await topology()
    edge = next(
        e
        for e in body["edges"]
        if e["from_id"] == source["id"] and e["to_id"] == target["id"] and e["kind"] == "chaining"
    )
    assert edge["enabled"] is False


async def test_an_orphan_agent_still_appears_in_the_graph() -> None:
    async with await client() as http:
        lonely = await create_agent(http, unique("lonely"))

    body = await topology()
    assert lonely["id"] in {node["id"] for node in body["nodes"]}


async def test_an_archived_agent_still_appears_in_the_graph() -> None:
    async with await client() as http:
        agent = await create_agent(http, unique("archived"))
        patched = await http.patch(f"/api/v1/agents/{agent['id']}", json={"status": "archived"})
        assert patched.status_code == 200

    body = await topology()
    node = next(n for n in body["nodes"] if n["id"] == agent["id"])
    assert node["status"] == "archived"

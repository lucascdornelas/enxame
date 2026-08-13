"""End-to-end tool registration against a real Postgres and a real Redis.

Everything that can be decided without a server is asserted in ``tests/unit`` — the
validation rules, the status a refused write becomes, the CORS policy, and that ``/health``
reports an outage rather than becoming one. What is left here is what only a database can
answer: that a row written by ``create_tool`` comes back readable, that ``created_at``
arrives with the INSERT rather than needing a lazy refresh the async session cannot
perform, and that the health probes have a true branch at all.
"""

from __future__ import annotations

import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app

pytestmark = pytest.mark.integration


def unique(prefix: str) -> str:
    """A tool name no earlier run of this suite has taken.

    ``tools.name`` is unique and the compose volume outlives the suite, so a fixed name
    passes once against an empty database and answers 409 on every run after — a failure
    that says "conflict" about a test asserting the absence of one, and that disappears the
    moment anyone drops the volume to investigate.
    """
    return f"{prefix}_{uuid.uuid4().hex[:10]}"


PAYLOAD = {
    "kind": "http",
    "name": "get_order",
    "description": "Look up an order. Use it when the user quotes an order number.",
    "input_schema": {
        "type": "object",
        "properties": {"order_id": {"type": "string"}},
        "required": ["order_id"],
    },
    "config": {"method": "GET", "url_template": "https://api.example.com/orders/{order_id}"},
}


async def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


async def test_create_then_list_tool() -> None:
    name = unique("get_order")
    async with await client() as http:
        created = await http.post("/api/v1/tools", json={**PAYLOAD, "name": name})
        assert created.status_code == 201
        assert created.json()["name"] == name
        # The row's ``created_at`` is a server default. Reading it after the commit is
        # only safe if SQLAlchemy fetched it back with the INSERT; if it did not, the
        # access is a lazy refresh, which raises ``MissingGreenlet`` under asyncio and
        # turns a successful write into a 500. This assertion is where that is settled.
        assert created.json()["created_at"]

        listed = await http.get("/api/v1/tools")
        assert any(item["name"] == name for item in listed.json()["items"])


async def test_a_repeated_name_is_a_conflict() -> None:
    """The unique constraint is the database's, and the 409 is this route reading it."""
    async with await client() as http:
        taken = unique("unique_probe")
        first = await http.post("/api/v1/tools", json={**PAYLOAD, "name": taken})
        second = await http.post("/api/v1/tools", json={**PAYLOAD, "name": taken})

    assert first.status_code == 201
    assert second.status_code == 409


async def test_rejects_a_plaintext_url() -> None:
    async with await client() as http:
        bad = {
            **PAYLOAD,
            "name": "insecure",
            "config": {**PAYLOAD["config"], "url_template": "http://api.example.com/x"},
        }
        response = await http.post("/api/v1/tools", json=bad)

    assert response.status_code == 422


async def test_rejects_an_input_schema_that_is_not_an_object() -> None:
    async with await client() as http:
        bad = {**PAYLOAD, "name": "bad_schema", "input_schema": {"type": "string"}}
        response = await http.post("/api/v1/tools", json=bad)

    assert response.status_code == 422


async def test_health_reports_dependencies() -> None:
    async with await client() as http:
        response = await http.get("/health")

    assert response.status_code == 200
    assert response.json() == {"postgres": True, "redis": True}

"""The webhook ingress against a real Postgres — the claim the unique index makes.

Everything decidable without a database is in ``tests/unit/test_api_hook_routes.py``. What is
left here is the one thing a session double cannot say: that two deliveries of the same body,
*in flight at the same time*, produce one run and not two. That is not an edge of idempotency
— it is the case idempotency exists for, and it is exactly the case a ``SELECT`` before the
``INSERT`` would get wrong while appearing to work in every sequential test.

The publisher is replaced so no broker is needed; nothing here executes a run.
"""

from __future__ import annotations

import asyncio
import uuid

import pytest
from httpx import ASGITransport, AsyncClient

from enxame.api.main import create_app
from enxame.api.routes import hooks as routes
from enxame.db.base import get_session_factory
from enxame.db.models import AgentRow, TriggerRow
from enxame.db.repositories import RunRepository
from enxame.domain.models import new_webhook_token

pytestmark = pytest.mark.integration


@pytest.fixture(autouse=True)
def no_broker(monkeypatch: pytest.MonkeyPatch) -> list[str]:
    published: list[str] = []

    async def publish(run_id: str) -> None:
        published.append(run_id)

    monkeypatch.setattr(routes, "publish", publish)
    return published


async def make_webhook_trigger(status: str = "active") -> tuple[uuid.UUID, str]:
    token = new_webhook_token()
    async with get_session_factory()() as session:
        agent = AgentRow(
            name=f"hooked_{uuid.uuid4().hex[:10]}",
            objective="React to orders.",
            status=status,
        )
        session.add(agent)
        await session.flush()
        session.add(
            TriggerRow(
                name="order created",
                type="webhook",
                agent_id=agent.id,
                input_template="New order {{ payload.id }}",
                webhook_token=token,
                enabled=True,
            )
        )
        await session.commit()
        return agent.id, token


def client() -> AsyncClient:
    return AsyncClient(transport=ASGITransport(app=create_app()), base_url="http://test")


async def test_two_simultaneous_deliveries_of_one_body_create_one_run(
    no_broker: list[str],
) -> None:
    agent_id, token = await make_webhook_trigger()

    async with client() as http:
        first, second = await asyncio.gather(
            http.post(f"/hooks/{token}", json={"id": "A-1"}),
            http.post(f"/hooks/{token}", json={"id": "A-1"}),
        )

    # One of them made the run and one of them found it. Which is which is the database's to
    # decide, so the assertion is on the pair.
    assert sorted((first.status_code, second.status_code)) == [200, 202]
    assert first.json()["run_id"] == second.json()["run_id"]
    assert len(no_broker) == 1

    async with get_session_factory()() as session:
        runs = (await RunRepository(session).list(agent_id)).rows
    assert len(runs) == 1
    assert runs[0].input == "New order A-1"
    assert runs[0].idempotency_key is not None


async def test_a_later_resend_answers_with_the_same_run(no_broker: list[str]) -> None:
    agent_id, token = await make_webhook_trigger()

    async with client() as http:
        first = await http.post(f"/hooks/{token}", json={"id": "A-2"})
        second = await http.post(f"/hooks/{token}", json={"id": "A-2"})

    assert first.status_code == 202
    assert second.status_code == 200
    assert first.json()["run_id"] == second.json()["run_id"]

    async with get_session_factory()() as session:
        runs = (await RunRepository(session).list(agent_id)).rows
    assert len(runs) == 1


async def test_a_different_body_is_a_different_delivery(no_broker: list[str]) -> None:
    agent_id, token = await make_webhook_trigger()

    async with client() as http:
        await http.post(f"/hooks/{token}", json={"id": "A-3"})
        await http.post(f"/hooks/{token}", json={"id": "A-4"})

    async with get_session_factory()() as session:
        runs = (await RunRepository(session).list(agent_id)).rows
    assert sorted(run.input for run in runs) == ["New order A-3", "New order A-4"]


async def test_the_sender_can_separate_two_identical_bodies_with_a_header(
    no_broker: list[str],
) -> None:
    # The escape hatch for the one cost of hashing the body: a legitimate retry of the same
    # event would otherwise be swallowed. A sender that needs a second run says so.
    agent_id, token = await make_webhook_trigger()

    async with client() as http:
        first = await http.post(
            f"/hooks/{token}", json={"id": "A-5"}, headers={"Idempotency-Key": "attempt-1"}
        )
        second = await http.post(
            f"/hooks/{token}", json={"id": "A-5"}, headers={"Idempotency-Key": "attempt-2"}
        )

    assert first.status_code == second.status_code == 202
    assert first.json()["run_id"] != second.json()["run_id"]

    async with get_session_factory()() as session:
        runs = (await RunRepository(session).list(agent_id)).rows
    assert len(runs) == 2


async def test_the_run_records_the_payload_it_was_fired_with(no_broker: list[str]) -> None:
    _, token = await make_webhook_trigger()

    async with client() as http:
        response = await http.post(f"/hooks/{token}", json={"id": "A-6", "note": "hello"})

    run_id = uuid.UUID(response.json()["run_id"])
    async with get_session_factory()() as session:
        steps = await RunRepository(session).list_steps(run_id)

    (note,) = steps
    assert note.type == "note"
    assert note.payload["context"] == {"payload": {"id": "A-6", "note": "hello"}}


async def test_a_paused_agent_is_refused_and_leaves_no_run(no_broker: list[str]) -> None:
    agent_id, token = await make_webhook_trigger(status="paused")

    async with client() as http:
        response = await http.post(f"/hooks/{token}", json={"id": "A-7"})

    assert response.status_code == 409
    async with get_session_factory()() as session:
        assert (await RunRepository(session).list(agent_id)).rows == []

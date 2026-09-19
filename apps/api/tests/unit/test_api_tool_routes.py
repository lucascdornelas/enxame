"""Tests for the tool routes, against a session that is a double rather than a database.

What a handler owns is narrow: it decides which HTTP status a database's refusal deserves,
which body a row becomes, and what a missing row means. All three are reachable with a
session that answers the four calls the repository makes of it, and none of them needs
Postgres — so they are asserted here rather than deferred to a suite that is deselected by
default.

The double is not a stand-in for the database's *behaviour*. That an ``IntegrityError``
is what a duplicate name and a restricted delete actually produce is a claim about
Postgres, and it belongs to the integration suite; what is claimed here is only that the
handler answers 409 when one arrives.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from enxame.adapters.http_tool import ExecutionResult
from enxame.api import main
from enxame.api.deps import get_session
from enxame.config import get_settings
from enxame.db.models import ToolRow
from enxame.domain.models import Tool, ToolKind

CONFIG: dict[str, Any] = {
    "method": "GET",
    "url_template": "https://api.example.com/orders/{order_id}",
    "headers": {},
    "body_template": None,
    "auth": {"type": "none", "secret_env": None, "param": None},
    "response_path": None,
    "timeout_seconds": 30,
}

PAYLOAD: dict[str, Any] = {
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

TOOL_ID = uuid.UUID("11111111-1111-1111-1111-111111111111")


def make_row(**overrides: Any) -> ToolRow:
    row = ToolRow(
        id=TOOL_ID,
        kind="http",
        name="get_order",
        description="Look up an order.",
        input_schema=PAYLOAD["input_schema"],
        config=CONFIG,
        enabled=True,
    )
    row.created_at = datetime(2026, 8, 12, tzinfo=UTC)
    for field, value in overrides.items():
        setattr(row, field, value)
    return row


def integrity_error() -> IntegrityError:
    return IntegrityError("INSERT INTO tools", {}, Exception("duplicate key"))


class FakeResult:
    def __init__(self, rows: list[ToolRow]) -> None:
        self._rows = rows

    def scalars(self) -> list[ToolRow]:
        return self._rows


class FakeSession:
    """The four calls ``ToolRepository`` makes, and a record of what was asked of them.

    ``flush`` stamps ``created_at`` because Postgres does: the column carries a server
    default, and on asyncpg SQLAlchemy fetches it back with the INSERT. That the real
    database does so is the one thing this double asserts on faith — see the Task 20 notes.
    """

    def __init__(
        self,
        *,
        rows: list[ToolRow] | None = None,
        found: ToolRow | None = None,
        raises: Exception | None = None,
    ) -> None:
        self._rows = rows or []
        self.found = found
        self._raises = raises
        self.added: list[ToolRow] = []
        self.deleted: list[ToolRow] = []
        self.calls: list[str] = []

    async def execute(self, statement: Any) -> FakeResult:
        return FakeResult(self._rows)

    async def get(self, entity: Any, identity: Any, **_: Any) -> ToolRow | None:
        return self.found

    def add(self, row: ToolRow) -> None:
        self.added.append(row)

    async def delete(self, row: ToolRow) -> None:
        self.deleted.append(row)

    async def flush(self) -> None:
        self.calls.append("flush")
        if self._raises is not None:
            raise self._raises
        for row in self.added:
            if row.id is None:
                row.id = uuid.uuid4()
            row.created_at = datetime(2026, 8, 12, tzinfo=UTC)

    async def commit(self) -> None:
        self.calls.append("commit")
        if self._raises is not None:
            raise self._raises

    async def rollback(self) -> None:
        self.calls.append("rollback")


@pytest.fixture
def api(monkeypatch: pytest.MonkeyPatch) -> ModuleType:
    """The application module, with the environment ``create_app`` needs. See ``test_api_app``.

    ``HttpToolExecutor`` reads its limits from the same settings when the tool-test route
    builds one, so the environment is required even though nothing here opens a socket.
    """
    monkeypatch.setenv("ANTHROPIC_API_KEY", "sk-test")
    monkeypatch.setenv("DATABASE_URL", "postgresql+asyncpg://u:p@127.0.0.1:1/enxame")
    monkeypatch.setenv("REDIS_URL", "redis://127.0.0.1:1/0")
    monkeypatch.delenv("CORS_ORIGINS", raising=False)

    get_settings.cache_clear()
    return main


def client(api: ModuleType, session: FakeSession) -> AsyncClient:
    app = api.create_app()
    # Overridden rather than monkeypatched onto the module: this is the seam FastAPI
    # offers, and it leaves the routing, the response models and the middleware real.
    app.dependency_overrides[get_session] = lambda: session
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_listing_returns_every_registered_tool(api: ModuleType) -> None:
    async with client(api, FakeSession(rows=[make_row()])) as http:
        response = await http.get("/api/v1/tools")

    assert response.status_code == 200
    assert [item["name"] for item in response.json()["items"]] == ["get_order"]
    assert response.json()["items"][0]["config"]["timeout_seconds"] == 30


async def test_creating_a_tool_writes_the_parsed_config(api: ModuleType) -> None:
    """The row carries the config with its defaults filled in, not the body as sent."""
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post("/api/v1/tools", json=PAYLOAD)

    assert response.status_code == 201
    assert response.json()["name"] == "get_order"
    assert session.added[0].config == CONFIG
    assert session.calls == ["flush", "commit"]


async def test_creating_a_tool_never_takes_a_column_from_the_body(api: ModuleType) -> None:
    """``ToolCreate`` has no ``id`` and no ``created_at``, and the handler names each column.

    Both halves are needed: the repository splats whatever it is given onto the ORM
    constructor, so a handler that forwarded the body would hand the client the whole row.
    """
    session = FakeSession()
    forged = uuid.UUID("22222222-2222-2222-2222-222222222222")

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/tools", json={**PAYLOAD, "id": str(forged), "enabled": False}
        )

    assert response.status_code == 201
    assert session.added[0].id != forged
    # ``enabled`` is a real field, so it is honoured; ``id`` is not, and is ignored.
    assert session.added[0].enabled is False


async def test_a_duplicate_name_is_a_conflict(api: ModuleType) -> None:
    """The name is the handle an agent's tool list is written against, so it is unique."""
    session = FakeSession(raises=integrity_error())

    async with client(api, session) as http:
        response = await http.post("/api/v1/tools", json=PAYLOAD)

    assert response.status_code == 409
    assert response.json()["detail"] == "a tool with that name already exists"
    # The code beside it is what the interface translates. Asserted next to the sentence
    # rather than instead of it: the sentence is still the API's answer to a human reading a
    # response by hand, and a route that stopped sending one would pass a code-only check.
    assert response.json()["code"] == "tool_name_taken"
    assert session.calls[-1] == "rollback"


async def test_a_body_that_was_refused_never_reaches_the_session(api: ModuleType) -> None:
    """Validation happens before the handler, so a bad registration opens no transaction."""
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.post(
            "/api/v1/tools",
            json={**PAYLOAD, "config": {**PAYLOAD["config"], "url_template": "http://x.example"}},
        )

    assert response.status_code == 422
    assert session.calls == []
    assert session.added == []


async def test_deleting_a_tool_reports_no_content(api: ModuleType) -> None:
    session = FakeSession(found=make_row())

    async with client(api, session) as http:
        response = await http.delete(f"/api/v1/tools/{TOOL_ID}")

    assert response.status_code == 204
    assert session.deleted == [session.found]


async def test_deleting_a_tool_that_is_not_there_is_a_404(api: ModuleType) -> None:
    session = FakeSession(found=None)

    async with client(api, session) as http:
        response = await http.delete(f"/api/v1/tools/{TOOL_ID}")

    assert response.status_code == 404
    assert response.json()["detail"] == "tool not found"
    assert response.json()["code"] == "tool_not_found"


async def test_deleting_a_tool_an_agent_holds_is_a_conflict(api: ModuleType) -> None:
    """``agent_tools`` references the tool with ON DELETE RESTRICT.

    The database refusing is the point: the alternative is stripping a capability from
    every agent that holds the tool, at the moment someone tidies up the catalogue.
    """
    session = FakeSession(found=make_row(), raises=integrity_error())

    async with client(api, session) as http:
        response = await http.delete(f"/api/v1/tools/{TOOL_ID}")

    assert response.status_code == 409
    assert response.json()["detail"] == "the tool is in use by an agent"
    assert response.json()["code"] == "tool_in_use"
    assert session.calls[-1] == "rollback"


async def test_an_id_that_is_not_a_uuid_never_reaches_the_session(api: ModuleType) -> None:
    session = FakeSession()

    async with client(api, session) as http:
        response = await http.delete("/api/v1/tools/not-a-uuid")

    assert response.status_code == 422
    assert session.deleted == []


async def test_testing_a_tool_that_is_not_there_is_a_404(api: ModuleType) -> None:
    session = FakeSession(found=None)

    async with client(api, session) as http:
        response = await http.post(f"/api/v1/tools/{TOOL_ID}/test", json={"input": {}})

    assert response.status_code == 404


async def test_testing_a_tool_hands_the_dispatcher_the_translated_row(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The dispatcher is given a domain ``Tool``, built by the same function the run path uses.

    Passing the row itself would work until a disabled tool or a second kind had to be
    reasoned about, and would then diverge from what an agent actually calls.
    """
    from enxame.api.routes import tools as routes

    seen: list[Any] = []

    class FakeDispatcher:
        def __init__(self, executors: dict[Any, Any]) -> None:
            seen.append(executors)

        async def execute(
            self, tool: Any, payload: dict[str, Any], context: Any
        ) -> ExecutionResult:
            seen.append((tool, payload, context))
            return ExecutionResult(content="order 42 is shipped", is_error=False, status_code=200)

    monkeypatch.setattr(routes, "build_dispatcher", lambda steps: FakeDispatcher({}))
    session = FakeSession(found=make_row())

    async with client(api, session) as http:
        response = await http.post(
            f"/api/v1/tools/{TOOL_ID}/test", json={"input": {"order_id": "42"}}
        )

    tool, sent, context = seen[1]
    assert response.json() == {
        "content": "order 42 is shipped",
        "is_error": False,
        "status_code": 200,
    }
    # A ``ToolRow`` carries a ``name`` and a ``config`` too, so asserting on those alone
    # would pass for a handler that never translated anything. What only the domain object
    # has is the type itself and a ``kind`` that is a ``ToolKind`` — and the executor
    # compares that one with ``is``, so a row reaching it is refused as the wrong kind.
    assert isinstance(tool, Tool)
    assert tool.kind is ToolKind.HTTP
    assert tool.id == str(TOOL_ID)
    assert tool.config == CONFIG
    assert sent == {"order_id": "42"}
    # No run id, because there is no run: this route calls a tool on its own. It is the
    # only caller in the system entitled to the empty context, and pinning it here is what
    # stops a later edit from inventing one — a fabricated id would let a ``transform``
    # tested from this page read another run's steps.
    assert context.run_id is None


async def test_a_tool_that_failed_is_still_a_successful_test(
    api: ModuleType, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The operator asked what happens when this tool is called.

    "It answers 500" is that answer, not a failure to answer — and the dispatcher's
    contract is to report rather than raise, so an error status here would be this route
    inventing a failure of its own.
    """
    from enxame.api.routes import tools as routes

    class FailingDispatcher:
        def __init__(self, executors: dict[Any, Any]) -> None:
            pass

        async def execute(
            self, tool: Any, payload: dict[str, Any], context: Any
        ) -> ExecutionResult:
            return ExecutionResult(content="The tool responded 500", is_error=True, status_code=500)

    monkeypatch.setattr(routes, "build_dispatcher", lambda steps: FailingDispatcher({}))

    async with client(api, FakeSession(found=make_row())) as http:
        response = await http.post(f"/api/v1/tools/{TOOL_ID}/test", json={})

    assert response.status_code == 200
    assert response.json()["is_error"] is True
    assert response.json()["status_code"] == 500


async def test_a_tool_can_be_switched_off_after_registration(api: ModuleType) -> None:
    """The operator's kill switch, which Phase 1 shipped without a way to reach.

    ``to_agent`` drops a disabled tool before any agent's model is bound, so this is what
    stops every agent calling it on the next run. Until this route the only lever on a live
    tool was ``DELETE``, which the foreign key refuses with a 409 precisely when the tool is
    in use — which is exactly when disabling is what one wants.
    """
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(f"/api/v1/tools/{TOOL_ID}", json={"enabled": False})

    assert response.status_code == 200
    assert response.json()["enabled"] is False
    assert row.enabled is False


async def test_a_tool_can_be_renamed(api: ModuleType) -> None:
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(f"/api/v1/tools/{TOOL_ID}", json={"name": "fetch_order"})

    assert response.status_code == 200
    assert row.name == "fetch_order"


async def test_editing_the_config_stores_it_parsed_by_the_kind(api: ModuleType) -> None:
    """The same parse a registration gets, so an edit cannot store a shape a create refuses.

    What comes back is the config with its defaults filled in — an HTTP tool stored without
    ``timeout_seconds`` would depend on every later reader applying the same default, which
    is the reason `create_tool` stores the parsed form rather than the body.
    """
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/tools/{TOOL_ID}",
            json={"config": {"method": "POST", "url_template": "https://api.example.com/v2"}},
        )

    assert response.status_code == 200
    assert row.config["method"] == "POST"
    assert row.config["timeout_seconds"] == 30


async def test_an_edit_is_refused_by_the_same_rules_a_registration_is(api: ModuleType) -> None:
    """`http` refuses a plaintext URL at registration; it has to refuse one at edit too, or
    the SSRF guard is a rule about how a tool was first written down."""
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/tools/{TOOL_ID}",
            json={"config": {"method": "GET", "url_template": "http://api.example.com/x"}},
        )

    assert response.status_code == 422
    assert response.json()["code"] == "tool_invalid"
    assert row.config["url_template"] == CONFIG["url_template"]


async def test_the_kind_cannot_be_changed(api: ModuleType) -> None:
    """A kind is what the config, the input schema and every caller were written against.

    Changing it in place would leave a row whose `config` belongs to the old kind and whose
    executor is chosen by the new one. Delete and register again is the honest way.
    """
    row = make_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(f"/api/v1/tools/{TOOL_ID}", json={"kind": "transform"})

    assert response.status_code == 422
    assert row.kind == "http"


async def test_editing_a_transform_regenerates_its_calling_convention(api: ModuleType) -> None:
    """The platform owns a `transform`'s input schema (§4.2.3), at edit as at registration."""
    row = make_row(
        kind="transform",
        config={"expression": "data.total", "max_output_bytes": 262144},
        input_schema={"type": "object", "properties": {"stale": {"type": "string"}}},
    )
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/tools/{TOOL_ID}", json={"config": {"expression": "data.count"}}
        )

    assert response.status_code == 200
    assert row.config["expression"] == "data.count"
    assert "stale" not in row.input_schema["properties"]


async def test_a_transform_expression_is_compiled_at_edit(api: ModuleType) -> None:
    """Phase 3 established that an expression is validated when it is registered rather than
    on the first call. An edit that skipped the check would put that back."""
    row = make_row(kind="transform", config={"expression": "data.total"})
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/tools/{TOOL_ID}", json={"config": {"expression": "data[?"}}
        )

    assert response.status_code == 422
    assert response.json()["code"] == "tool_invalid"


async def test_a_name_another_tool_holds_is_a_conflict(api: ModuleType) -> None:
    session = FakeSession(found=make_row(), raises=integrity_error())

    async with client(api, session) as http:
        response = await http.patch(f"/api/v1/tools/{TOOL_ID}", json={"name": "taken"})

    assert response.status_code == 409
    assert response.json()["code"] == "tool_name_taken"
    assert session.calls[-1] == "rollback"


async def test_patching_an_unknown_tool_is_a_404(api: ModuleType) -> None:
    async with client(api, FakeSession(found=None)) as http:
        response = await http.patch(f"/api/v1/tools/{TOOL_ID}", json={"enabled": False})

    assert response.status_code == 404


async def test_tool_sensitive_config_encrypted_in_db_and_masked_in_api(api: ModuleType) -> None:
    session = FakeSession()
    payload = {
        "kind": "mcp",
        "name": "custom_mcp_tool",
        "description": "Call secure MCP server",
        "input_schema": {"type": "object", "properties": {}},
        "config": {
            "server_url": "https://mcp.example.com/sse",
            "tool_name": "secure_query",
            "auth_header": "Bearer secret_mcp_jwt_token_12345",
        },
    }

    async with client(api, session) as http:
        response = await http.post("/api/v1/tools", json=payload)

    assert response.status_code == 201
    out = response.json()
    assert out["config"]["auth_header"] == "********"

    # Verify that in session.added ToolRow, the auth_header is encrypted
    added_tool = session.added[0]
    assert added_tool.config["auth_header"].startswith("enc:v1:")
    assert "secret_mcp_jwt_token" not in added_tool.config["auth_header"]

    # Verify that to_tool decrypts for runtime execution
    from enxame.db.repositories import to_tool
    tool_domain = to_tool(added_tool)
    assert tool_domain.config["auth_header"] == "Bearer secret_mcp_jwt_token_12345"


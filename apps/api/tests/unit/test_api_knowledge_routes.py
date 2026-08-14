"""Tests for the knowledge base routes, against a session that is a double.

The same seam the tool and agent route suites use, and it did not exist for this router
until Phase 4: everything about `/knowledge-bases` was asserted through
`tests/integration/test_api_knowledge.py`, which is deselected by default and needs Postgres
and a file volume. That is the right place for the claims that are *about* Postgres — the
cascade to chunks, the uniqueness of a name — and the wrong place for the ones about which
status a handler answers with, which is what this file covers.

Only the routes that need no storage and no worker are here. An upload writes a file and
publishes a task; that stays in the integration suite.
"""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from types import ModuleType
from typing import Any

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy.exc import IntegrityError

from enxame.api import main
from enxame.api.deps import get_session
from enxame.config import get_settings
from enxame.db.models import KnowledgeBaseRow

BASE_ID = uuid.UUID("0192f0c0-0000-7000-8000-0000000000d1")


def make_base_row(**overrides: Any) -> KnowledgeBaseRow:
    row = KnowledgeBaseRow(
        id=BASE_ID,
        name="runbooks",
        description="Operational runbooks.",
        embedding_provider="fastembed",
        embedding_model="sentence-transformers/paraphrase-multilingual-MiniLM-L12-v2",
        embedding_dim=384,
    )
    row.created_at = datetime(2026, 8, 14, tzinfo=UTC)
    for field, value in overrides.items():
        setattr(row, field, value)
    return row


def integrity_error() -> IntegrityError:
    return IntegrityError("UPDATE knowledge_bases", {}, Exception("duplicate key"))


class FakeSession:
    def __init__(
        self, *, found: KnowledgeBaseRow | None = None, raises: Exception | None = None
    ) -> None:
        self.found = found
        self._raises = raises
        self.calls: list[str] = []

    async def get(self, entity: Any, identity: Any) -> KnowledgeBaseRow | None:
        return self.found

    async def execute(self, statement: Any) -> Any:
        # The document count the response carries. A rename re-reads it because
        # `KnowledgeBaseOut` publishes it and the client re-renders the whole row.
        class Result:
            def scalar_one(self) -> int:
                return 3

        return Result()

    async def commit(self) -> None:
        self.calls.append("commit")
        if self._raises is not None:
            raise self._raises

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


def client(api: ModuleType, session: FakeSession) -> AsyncClient:
    app = api.create_app()
    app.dependency_overrides[get_session] = lambda: session
    return AsyncClient(transport=ASGITransport(app=app), base_url="http://test")


async def test_a_base_can_be_renamed(api: ModuleType) -> None:
    """The gap Phase 3 left. There was no `PATCH` at all, so a base registered under a
    typo could only be corrected by deleting it — which takes every document and every
    vector with it, and means uploading the lot again."""
    row = make_base_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/knowledge-bases/{BASE_ID}", json={"name": "runbooks-ops"}
        )

    assert response.status_code == 200
    assert response.json()["name"] == "runbooks-ops"
    assert row.name == "runbooks-ops"


async def test_the_description_can_be_rewritten(api: ModuleType) -> None:
    """It is read by the agent when deciding whether to search at all, so it is the field
    most likely to need a second draft — and the one whose wording changes behaviour."""
    row = make_base_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/knowledge-bases/{BASE_ID}",
            json={"description": "How each operational process is meant to go."},
        )

    assert response.status_code == 200
    assert row.description == "How each operational process is meant to go."


async def test_an_untouched_field_is_left_alone(api: ModuleType) -> None:
    row = make_base_row()
    async with client(api, FakeSession(found=row)) as http:
        await http.patch(f"/api/v1/knowledge-bases/{BASE_ID}", json={"name": "renamed"})

    assert row.description == "Operational runbooks."


async def test_the_embedding_model_is_refused_rather_than_ignored(api: ModuleType) -> None:
    """Phase 3's D4, now with a sentence attached.

    Every vector in the base was computed by this model, and scores from two models are not
    comparable — so changing it would silently degrade every search rather than fail. The
    repair is to delete the base and upload again, and the refusal says so instead of the
    route simply not existing, which is what Phase 3 shipped.
    """
    row = make_base_row()
    async with client(api, FakeSession(found=row)) as http:
        response = await http.patch(
            f"/api/v1/knowledge-bases/{BASE_ID}",
            json={"embedding_model": "BAAI/bge-small-en-v1.5"},
        )

    assert response.status_code == 422
    assert response.json()["code"] == "embedding_model_immutable"
    # The refusal names the only repair there is, rather than only saying no.
    assert "delete the base" in response.json()["detail"].lower()
    assert row.embedding_model.endswith("MiniLM-L12-v2")


async def test_the_dimension_cannot_be_set_either(api: ModuleType) -> None:
    """It selects the chunk table. A base whose width disagrees with its vectors is a
    `CHECK` violation at best and a silent mismatch at worst."""
    async with client(api, FakeSession(found=make_base_row())) as http:
        response = await http.patch(
            f"/api/v1/knowledge-bases/{BASE_ID}", json={"embedding_dim": 1536}
        )

    assert response.status_code == 422


async def test_patching_a_base_that_is_not_there_is_a_404(api: ModuleType) -> None:
    async with client(api, FakeSession(found=None)) as http:
        response = await http.patch(f"/api/v1/knowledge-bases/{BASE_ID}", json={"name": "x"})

    assert response.status_code == 404
    assert response.json()["code"] == "base_not_found"


async def test_a_name_another_base_holds_is_a_conflict(api: ModuleType) -> None:
    session = FakeSession(found=make_base_row(), raises=integrity_error())

    async with client(api, session) as http:
        response = await http.patch(f"/api/v1/knowledge-bases/{BASE_ID}", json={"name": "taken"})

    assert response.status_code == 409
    assert response.json()["code"] == "base_name_taken"
    assert session.calls[-1] == "rollback"

"""Unit tests for ContactMemory domain models, ORM mappings, and repository queries."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError
from sqlalchemy.dialects import postgresql

from enxame.db.models import ContactMemoryRow
from enxame.db.repositories import ContactMemoryRepository, to_contact_memory
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    ContactMemory,
    ContactMemoryCategory,
)

NOW = datetime(2026, 9, 13, 14, 0, 0, tzinfo=UTC)


def test_contact_memory_category_values() -> None:
    assert ContactMemoryCategory.PREFERENCE == "preference"
    assert ContactMemoryCategory.CONTEXT == "context"
    assert ContactMemoryCategory.CONSTRAINT == "constraint"
    assert set(ContactMemoryCategory) == {"preference", "context", "constraint"}


def test_contact_memory_domain_valid() -> None:
    mem_id = uuid.uuid4()
    channel_id = uuid.uuid4()
    run_id = uuid.uuid4()
    mem = ContactMemory(
        id=mem_id,
        workspace_id=DEFAULT_WORKSPACE_ID,
        external_contact_id="user_123",
        channel_id=channel_id,
        fact="Prefers email communication over phone calls",
        category=ContactMemoryCategory.PREFERENCE,
        source_run_id=run_id,
        created_at=NOW,
        updated_at=NOW,
    )
    assert mem.id == mem_id
    assert mem.workspace_id == DEFAULT_WORKSPACE_ID
    assert mem.external_contact_id == "user_123"
    assert mem.channel_id == channel_id
    assert mem.fact == "Prefers email communication over phone calls"
    assert mem.category == ContactMemoryCategory.PREFERENCE
    assert mem.source_run_id == run_id


def test_contact_memory_category_validation() -> None:
    with pytest.raises(ValidationError):
        ContactMemory(
            id=uuid.uuid4(),
            workspace_id=DEFAULT_WORKSPACE_ID,
            external_contact_id="user_123",
            fact="Fact",
            category="invalid_category",  # type: ignore[arg-type]
            created_at=NOW,
            updated_at=NOW,
        )


def test_contact_memory_to_domain() -> None:
    row = ContactMemoryRow(
        id=uuid.uuid4(),
        workspace_id=DEFAULT_WORKSPACE_ID,
        external_contact_id="+5511999999999",
        channel_id=None,
        fact="Customer has 5 seats on enterprise plan",
        category="context",
        source_run_id=None,
        created_at=NOW,
        updated_at=NOW,
    )
    domain = to_contact_memory(row)
    assert domain.id == row.id
    assert domain.workspace_id == row.workspace_id
    assert domain.external_contact_id == "+5511999999999"
    assert domain.channel_id is None
    assert domain.fact == "Customer has 5 seats on enterprise plan"
    assert domain.category == ContactMemoryCategory.CONTEXT
    assert domain.source_run_id is None
    assert domain.created_at == NOW
    assert domain.updated_at == NOW


def test_contact_memory_row_table_and_indexes() -> None:
    assert ContactMemoryRow.__tablename__ == "contact_memories"
    index_names = {idx.name for idx in ContactMemoryRow.__table__.indexes}
    assert "ix_contact_memories_workspace_contact" in index_names


def test_purge_statement_filters_on_workspace_and_contact() -> None:
    class DummySession:
        pass

    repo = ContactMemoryRepository(DummySession())  # type: ignore[arg-type]
    ws_id = uuid.uuid4()
    contact_id = "target_contact"

    stmt = repo._purge_statement(workspace_id=ws_id, external_contact_id=contact_id)
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled)

    assert "DELETE FROM contact_memories" in sql
    assert "contact_memories.workspace_id = %(workspace_id" in sql
    assert "contact_memories.external_contact_id = %(external_contact_id" in sql


def test_contact_memory_repository_list_order_and_pagination() -> None:
    class DummySession:
        pass

    repo = ContactMemoryRepository(DummySession())  # type: ignore[arg-type]
    ws_id = uuid.uuid4()
    contact_id = "contact_page"
    after = (NOW, uuid.uuid4())

    stmt = repo._list_statement(
        workspace_id=ws_id,
        external_contact_id=contact_id,
        category="preference",
        after=after,
        limit=10,
    )
    compiled = stmt.compile(dialect=postgresql.dialect())
    sql = str(compiled)

    assert "FROM contact_memories" in sql
    assert "contact_memories.category = %(category" in sql
    assert "ORDER BY contact_memories.created_at DESC, contact_memories.id DESC" in sql
    assert "LIMIT %(param" in sql


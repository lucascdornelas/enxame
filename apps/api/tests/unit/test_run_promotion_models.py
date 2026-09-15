"""Unit tests for run promotion schema attributes on RunRow, DocumentRow, and repositories."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime
from typing import Any

import pytest

from enxame.db.models import DocumentRow, RunRow
from enxame.db.repositories import RunRepository

RUN_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000001")
WS_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000002")
KB_ID = uuid.UUID("0192f0c0-0000-7000-8000-000000000003")


def test_run_row_has_promoted_to_knowledge_at_field() -> None:
    now = datetime.now(UTC)
    row = RunRow(
        id=RUN_ID,
        workspace_id=WS_ID,
        agent_id=uuid.uuid4(),
        input="Test question",
        promoted_to_knowledge_at=now,
    )
    assert row.promoted_to_knowledge_at == now


def test_document_row_has_source_run_id_field() -> None:
    doc = DocumentRow(
        id=uuid.uuid4(),
        workspace_id=WS_ID,
        knowledge_base_id=KB_ID,
        filename="case.md",
        content_type="text/markdown",
        size_bytes=100,
        storage_path="/tmp/case.md",
        source_run_id=RUN_ID,
    )
    assert doc.source_run_id == RUN_ID


@pytest.mark.asyncio
async def test_run_repository_mark_promoted_to_knowledge() -> None:
    class FakeSession:
        def __init__(self) -> None:
            self.executed_statements: list[Any] = []
            self.flushed = False

        async def execute(self, stmt: Any) -> Any:
            self.executed_statements.append(stmt)
            return None

        async def flush(self) -> None:
            self.flushed = True

    session = FakeSession()
    repo = RunRepository(session)  # type: ignore[arg-type]
    now = datetime(2026, 9, 14, 12, 0, 0, tzinfo=UTC)

    await repo.mark_promoted_to_knowledge(RUN_ID, promoted_at=now)

    assert session.flushed is True
    assert len(session.executed_statements) == 1
    compiled = session.executed_statements[0].compile()
    assert "promoted_to_knowledge_at" in compiled.params
    assert compiled.params["promoted_to_knowledge_at"] == now

"""Unit tests for RunFeedbackRow and RunFeedbackRepository."""

from __future__ import annotations

import uuid
from typing import Any

import pytest
from sqlalchemy import UniqueConstraint

from enxame.db.models import RunFeedbackRow
from enxame.db.repositories import RunFeedbackRepository
from enxame.domain.models import RunFeedbackRating

WS_ALPHA = uuid.UUID("0192f0c0-0000-7000-8000-0000000000a1")
WS_BETA = uuid.UUID("0192f0c0-0000-7000-8000-0000000000b1")
RUN_ALPHA = uuid.UUID("0192f0c0-0000-7000-8000-000000000001")
RUN_BETA = uuid.UUID("0192f0c0-0000-7000-8000-000000000002")


class FakeFeedbackSession:
    def __init__(self) -> None:
        self.feedbacks: dict[uuid.UUID, RunFeedbackRow] = {}
        self.added: list[Any] = []
        self.flushed = False

    def add(self, obj: Any) -> None:
        self.added.append(obj)
        if isinstance(obj, RunFeedbackRow):
            if not getattr(obj, "id", None):
                obj.id = uuid.uuid4()
            self.feedbacks[obj.id] = obj

    async def flush(self) -> None:
        self.flushed = True

    async def execute(self, stmt: Any) -> Any:
        compiled = stmt.compile()
        params = compiled.params

        run_id = params.get("run_id") or params.get("run_id_1")
        workspace_id = params.get("workspace_id") or params.get("workspace_id_1")

        matches: list[RunFeedbackRow] = []
        for fb in self.feedbacks.values():
            if run_id is not None and fb.run_id != run_id:
                continue
            if workspace_id is not None and fb.workspace_id != workspace_id:
                continue
            matches.append(fb)

        class FakeResult:
            def scalars(self) -> FakeResult:
                return self

            def first(self) -> RunFeedbackRow | None:
                return matches[0] if matches else None

            def all(self) -> list[RunFeedbackRow]:
                return matches

        return FakeResult()


def test_run_feedback_row_schema_constraints() -> None:
    assert RunFeedbackRow.__tablename__ == "run_feedbacks"
    table_args = RunFeedbackRow.__table_args__
    has_unique = any(
        isinstance(arg, UniqueConstraint)
        and "run_id" in [c.name if hasattr(c, "name") else c for c in arg.columns]
        for arg in table_args
    )
    assert has_unique, "run_feedbacks must have a UniqueConstraint on run_id"


@pytest.mark.asyncio
async def test_feedback_repository_upsert_creates_new() -> None:
    session = FakeFeedbackSession()
    repo = RunFeedbackRepository(session)

    fb = await repo.upsert(
        run_id=RUN_ALPHA,
        workspace_id=WS_ALPHA,
        rating=RunFeedbackRating.POSITIVE,
        corrected_output="Ideal output",
        operator_notes="Good run",
    )

    assert fb.run_id == RUN_ALPHA
    assert fb.workspace_id == WS_ALPHA
    assert fb.rating == "positive"
    assert fb.corrected_output == "Ideal output"
    assert fb.operator_notes == "Good run"
    assert session.flushed is True


@pytest.mark.asyncio
async def test_feedback_repository_upsert_updates_existing() -> None:
    session = FakeFeedbackSession()
    repo = RunFeedbackRepository(session)

    initial = await repo.upsert(
        run_id=RUN_ALPHA,
        workspace_id=WS_ALPHA,
        rating=RunFeedbackRating.NEGATIVE,
        corrected_output="First output",
        operator_notes="Issue found",
    )

    updated = await repo.upsert(
        run_id=RUN_ALPHA,
        workspace_id=WS_ALPHA,
        rating=RunFeedbackRating.POSITIVE,
        corrected_output="Corrected output",
        operator_notes="Fixed after review",
    )

    assert updated.id == initial.id
    assert updated.rating == "positive"
    assert updated.corrected_output == "Corrected output"
    assert updated.operator_notes == "Fixed after review"


@pytest.mark.asyncio
async def test_feedback_repository_get_by_run_id_isolation() -> None:
    session = FakeFeedbackSession()
    repo = RunFeedbackRepository(session)

    await repo.upsert(
        run_id=RUN_ALPHA,
        workspace_id=WS_ALPHA,
        rating=RunFeedbackRating.POSITIVE,
    )

    # Found in alpha
    found_alpha = await repo.get_by_run_id(RUN_ALPHA, workspace_id=WS_ALPHA)
    assert found_alpha is not None
    assert found_alpha.run_id == RUN_ALPHA

    # Not found in beta (workspace isolation)
    found_beta = await repo.get_by_run_id(RUN_ALPHA, workspace_id=WS_BETA)
    assert found_beta is None

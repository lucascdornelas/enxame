"""What a route asks FastAPI for, and who closes it afterwards.

Both dependencies hand over something that owns a connection, and both are written as
generators so the closing is FastAPI's job rather than each handler's. A session that is
not returned to the pool and a Redis client that is not closed cost one connection per
request, and neither failure is visible until the pool is empty.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.redis_bus import RedisEventBus
from enxame.api.errors import ApiError
from enxame.db.base import get_session_factory
from enxame.db.repositories import WorkspaceRepository
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    Workspace,
    WorkspaceStatus,
)


async def get_session() -> AsyncIterator[AsyncSession]:
    """One session per request, as the unit of work the repositories borrow.

    Nothing commits here. A handler that writes more than one table has to decide where
    its transaction ends, and a dependency that committed on the way out would end it for
    them — after the response body had already been built.
    """
    async with get_session_factory()() as session:
        yield session


async def get_bus() -> AsyncIterator[RedisEventBus]:
    """A bus for the duration of one request, closed even if the handler raises.

    Per request rather than a shared module-level client: the only consumer is the SSE
    stream, whose request lasts as long as the run it is watching, so the pool this opens
    is held exactly while it is being used. That stops being the right trade the moment a
    short request depends on it — see the Task 20 notes.
    """
    bus = RedisEventBus()
    try:
        yield bus
    finally:
        await bus.close()


# Annotated aliases rather than ``= Depends(...)`` in each signature: a call in an argument
# default is evaluated once at import and shared by every request, which is harmless for
# ``Depends`` and a bug for anything else — so the linter refuses the whole shape, and this
# is the spelling FastAPI documents for saying the same thing once.
SessionDep = Annotated[AsyncSession, Depends(get_session)]
BusDep = Annotated[RedisEventBus, Depends(get_bus)]


async def get_current_workspace(
    request: Request,
    session: SessionDep,
    x_workspace_id: Annotated[str | None, Header(alias="X-Workspace-ID")] = None,
) -> Workspace:
    """Resolve the active workspace from header or fall back to default."""
    if not x_workspace_id or x_workspace_id.strip() == "":
        ws = Workspace(
            id=DEFAULT_WORKSPACE_ID,
            slug=DEFAULT_WORKSPACE_SLUG,
            name="Default Workspace",
            status=WorkspaceStatus.ACTIVE,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        request.state.workspace = ws
        return ws

    repo = WorkspaceRepository(session)
    try:
        ws_id = uuid.UUID(x_workspace_id)
        ws = await repo.get(ws_id)
    except ValueError:
        ws = await repo.get_by_slug(x_workspace_id)

    if ws is None:
        raise ApiError(
            status_code=404,
            message=f"Workspace '{x_workspace_id}' not found",
            code="workspace_not_found",
        )
    if ws.status == WorkspaceStatus.SUSPENDED:
        raise ApiError(
            status_code=403,
            message=f"Workspace '{ws.slug}' is suspended",
            code="workspace_suspended",
        )
    request.state.workspace = ws
    return ws


WorkspaceDep = Annotated[Workspace, Depends(get_current_workspace)]

"""Thread routes: list conversation threads and turns."""

from __future__ import annotations

import json
import uuid
from collections.abc import AsyncIterator
from typing import Annotated

import structlog
from fastapi import APIRouter, Query, Request, status
from sse_starlette.sse import EventSourceResponse

from enxame.adapters.redis_bus import publish_workspace_thread_event
from enxame.api.deps import BusDep, SessionDep, WorkspaceDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    ThreadList,
    ThreadMessageList,
    ThreadMessageOut,
    ThreadOut,
    ThreadStatusUpdate,
)
from enxame.db.models import ThreadMessageRow, ThreadRow
from enxame.db.repositories import ThreadRepository
from enxame.domain.events import ThreadEvent, ThreadEventType
from enxame.domain.protocols import EventBus

logger = structlog.get_logger(__name__)

router = APIRouter(prefix="/threads", tags=["threads"])


async def threads_event_stream(
    workspace_id: uuid.UUID | str,
    bus: EventBus,
    request: Request,
) -> AsyncIterator[dict[str, str]]:
    """Yield live events for a workspace's threads from Redis Pub/Sub."""
    async with bus.thread_subscription(workspace_id) as stream:
        yield {"event": "ping", "data": "connected"}
        while not await request.is_disconnected():
            event = await stream.next_event(timeout=2.0)
            if event is not None:
                payload = (
                    event.model_dump_json()
                    if hasattr(event, "model_dump_json")
                    else json.dumps(event, default=str)
                )
                yield {
                    "event": str(getattr(event, "type", "message_created")),
                    "data": payload,
                }


@router.get("/stream")
async def stream_threads(
    request: Request,
    workspace: WorkspaceDep,
    bus: BusDep,
) -> EventSourceResponse:
    """Stream live thread and message updates for the authenticated workspace."""
    return EventSourceResponse(
        threads_event_stream(workspace.id, bus, request),
        ping=15,
    )


def _out_thread(row: ThreadRow) -> ThreadOut:
    return ThreadOut(
        id=str(row.id),
        workspace_id=str(row.workspace_id),
        channel_id=str(row.channel_id),
        external_contact_id=row.external_contact_id,
        contact_metadata=row.contact_metadata or {},
        status=row.status,
        last_message_at=row.last_message_at,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _out_message(row: ThreadMessageRow) -> ThreadMessageOut:
    return ThreadMessageOut(
        id=str(row.id),
        thread_id=str(row.thread_id),
        workspace_id=str(row.workspace_id),
        channel_id=str(row.channel_id),
        direction=row.direction,
        external_message_id=row.external_message_id,
        role=row.role,
        content=row.content,
        media_urls=row.media_urls or [],
        run_id=str(row.run_id) if row.run_id else None,
        created_at=row.created_at,
    )


@router.get("", response_model=ThreadList)
async def list_threads(
    session: SessionDep,
    workspace: WorkspaceDep,
    channel_id: Annotated[uuid.UUID | None, Query()] = None,
    status: Annotated[str | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=200)] = 100,
) -> ThreadList:
    repo = ThreadRepository(session)
    rows = await repo.list_threads(
        workspace_id=workspace.id,
        channel_id=channel_id,
        status=status,
        limit=limit,
    )
    return ThreadList(items=[_out_thread(r) for r in rows])


@router.get("/{thread_id}", response_model=ThreadOut)
async def get_thread(
    thread_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
) -> ThreadOut:
    repo = ThreadRepository(session)
    row = await repo.get(thread_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            ErrorCode.THREAD_NOT_FOUND
            if hasattr(ErrorCode, "THREAD_NOT_FOUND")
            else "thread_not_found",
            "thread not found",
        )
    return _out_thread(row)


@router.get("/{thread_id}/messages", response_model=ThreadMessageList)
async def list_thread_messages(
    thread_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    limit: Annotated[int, Query(ge=1, le=200)] = 50,
) -> ThreadMessageList:
    repo = ThreadRepository(session)
    thread = await repo.get(thread_id, workspace_id=workspace.id)
    if thread is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            ErrorCode.THREAD_NOT_FOUND
            if hasattr(ErrorCode, "THREAD_NOT_FOUND")
            else "thread_not_found",
            "thread not found",
        )
    messages = await repo.list_messages(thread_id, limit=limit)
    return ThreadMessageList(items=[_out_message(m) for m in messages])


@router.patch("/{thread_id}/status", response_model=ThreadOut)
async def update_thread_status(
    thread_id: uuid.UUID,
    body: ThreadStatusUpdate,
    session: SessionDep,
    workspace: WorkspaceDep,
    bus: BusDep,
) -> ThreadOut:
    repo = ThreadRepository(session)
    row = await repo.update_status(thread_id, workspace_id=workspace.id, status=body.status)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            ErrorCode.THREAD_NOT_FOUND
            if hasattr(ErrorCode, "THREAD_NOT_FOUND")
            else "thread_not_found",
            "thread not found",
        )
    await session.commit()
    try:
        await publish_workspace_thread_event(
            workspace.id,
            ThreadEvent(
                type=ThreadEventType.THREAD_UPDATED,
                workspace_id=str(workspace.id),
                thread_id=str(row.id),
                channel_id=str(row.channel_id),
                status=row.status,
                external_contact_id=row.external_contact_id,
                created_at=row.updated_at.isoformat() if row.updated_at else None,
            ),
            bus=bus,
        )
    except Exception as exc:  # noqa: BLE001
        logger.warning("thread.status_event_failed", thread_id=str(thread_id), error=str(exc))
    return _out_thread(row)

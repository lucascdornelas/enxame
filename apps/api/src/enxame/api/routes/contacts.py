"""Contact routes: list, create, update, delete memories, and LGPD purge."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Query, status

from enxame.api.deps import (
    RequireOperatorDep,
    RequireViewerDep,
    SessionDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.pagination import decode_cursor, encode_cursor
from enxame.api.schemas import (
    ContactMemoryCreate,
    ContactMemoryList,
    ContactMemoryOut,
    ContactMemoryUpdate,
    ContactPurgeOut,
)
from enxame.db.models import ContactMemoryRow
from enxame.db.repositories import ContactMemoryRepository
from enxame.domain.models import ContactMemoryCategory

router = APIRouter(prefix="/contacts", tags=["contacts"])


def _out(row: ContactMemoryRow) -> ContactMemoryOut:
    return ContactMemoryOut(
        id=str(row.id),
        workspace_id=str(row.workspace_id),
        external_contact_id=row.external_contact_id,
        channel_id=str(row.channel_id) if row.channel_id else None,
        fact=row.fact,
        category=ContactMemoryCategory(row.category),
        source_run_id=str(row.source_run_id) if row.source_run_id else None,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("/{contact_id}/memories", response_model=ContactMemoryList)
async def list_contact_memories(
    contact_id: str,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireViewerDep,
    category: ContactMemoryCategory | None = None,
    cursor: str | None = None,
    limit: int = Query(default=50, ge=1, le=100),
) -> ContactMemoryList:
    """List stored facts and preferences for a contact within the current workspace."""
    after = None
    if cursor is not None:
        after = decode_cursor(cursor)
        if after is None:
            raise ApiError(
                status.HTTP_400_BAD_REQUEST,
                ErrorCode.CURSOR_INVALID,
                "cursor is not one this API issued",
            )

    repo = ContactMemoryRepository(session)
    page = await repo.list(
        external_contact_id=contact_id,
        workspace_id=workspace.id,
        category=category.value if category else None,
        after=after,
        limit=limit,
    )
    next_cursor = (
        encode_cursor(page.rows[-1].created_at, page.rows[-1].id)
        if page.has_more and page.rows
        else None
    )
    return ContactMemoryList(
        items=[_out(r) for r in page.rows],
        next_cursor=next_cursor,
        has_more=page.has_more,
    )


@router.post(
    "/{contact_id}/memories",
    response_model=ContactMemoryOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_contact_memory(
    contact_id: str,
    payload: ContactMemoryCreate,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireOperatorDep,
) -> ContactMemoryOut:
    """Manually add a memory or fact for an external contact."""
    repo = ContactMemoryRepository(session)
    row = await repo.create(
        workspace_id=workspace.id,
        external_contact_id=contact_id,
        fact=payload.fact,
        category=payload.category.value,
        channel_id=payload.channel_id,
        source_run_id=payload.source_run_id,
    )
    return _out(row)


@router.patch("/{contact_id}/memories/{memory_id}", response_model=ContactMemoryOut)
@router.put("/{contact_id}/memories/{memory_id}", response_model=ContactMemoryOut)
async def update_contact_memory(
    contact_id: str,
    memory_id: uuid.UUID,
    payload: ContactMemoryUpdate,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireOperatorDep,
) -> ContactMemoryOut:
    """Edit an existing contact memory's fact or category."""
    repo = ContactMemoryRepository(session)
    row = await repo.get(
        memory_id=memory_id,
        workspace_id=workspace.id,
        external_contact_id=contact_id,
    )
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            ErrorCode.MEMORY_NOT_FOUND,
            f"Memory '{memory_id}' not found for contact '{contact_id}'",
        )

    updated_row = await repo.update(
        row,
        fact=payload.fact,
        category=payload.category.value if payload.category else None,
    )
    return _out(updated_row)


@router.delete("/{contact_id}/memories/{memory_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_contact_memory(
    contact_id: str,
    memory_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireOperatorDep,
) -> None:
    """Delete a single fact from a contact's memory."""
    repo = ContactMemoryRepository(session)
    row = await repo.get(
        memory_id=memory_id,
        workspace_id=workspace.id,
        external_contact_id=contact_id,
    )
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND,
            ErrorCode.MEMORY_NOT_FOUND,
            f"Memory '{memory_id}' not found for contact '{contact_id}'",
        )

    await repo.delete(row)


@router.delete(
    "/{contact_id}/memories",
    response_model=ContactPurgeOut,
    status_code=status.HTTP_200_OK,
)
async def purge_contact_memories(
    contact_id: str,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireOperatorDep,
) -> ContactPurgeOut:
    """LGPD total purge: delete all facts associated with a contact in this workspace."""
    repo = ContactMemoryRepository(session)
    purged_count = await repo.delete_all_for_contact(
        workspace_id=workspace.id, external_contact_id=contact_id
    )
    return ContactPurgeOut(purged_count=purged_count, external_contact_id=contact_id)

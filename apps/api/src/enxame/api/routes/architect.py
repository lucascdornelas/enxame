"""Architect session routes: create, list, inspect, edit, and discard a design draft.

This module is the CRUD half of the Solution Architect (§ADR-0002). It owns none of the
reasoning: a session here is a title, a turn history, and a Blueprint draft, and nothing on
this router calls a model. The chat endpoint that actually talks to the architect and
writes new turns is a later ticket (02) — what exists here is the shelf a conversation
sits on, so a developer can list, resume, or discard a design without it.

Every route is ``RequireBuilderDep``: the spec (§Governance RBAC) restricts the whole
surface to `builder` and `admin`, unlike the knowledge and contact routes next to it, which
let a `viewer` read. A design draft is not customer-facing data an operator needs to see —
it is the architecture of the platform itself, and the same role gate that governs `/tools`
and `/agents` governs the sessions that plan them.
"""

from __future__ import annotations

import uuid
from typing import TYPE_CHECKING, Annotated

from fastapi import APIRouter, Depends, status

from enxame.api.deps import (
    DEV_USER_ID,
    RequireBuilderDep,
    SessionDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    DEFAULT_ARCHITECT_SESSION_TITLE,
    ArchitectChatRequest,
    ArchitectChatResponse,
    ArchitectMessageOut,
    ArchitectSessionCreate,
    ArchitectSessionDetailOut,
    ArchitectSessionList,
    ArchitectSessionOut,
    ArchitectSessionPatch,
)
from enxame.db.models import ArchitectSessionRow
from enxame.db.repositories import ArchitectSessionRepository

if TYPE_CHECKING:
    from enxame.services.architect import SolutionArchitectService

router = APIRouter(prefix="/architect/sessions", tags=["architect"])

SESSION_NOT_FOUND = "architect session not found"


def get_architect_service(session: SessionDep) -> SolutionArchitectService:
    from enxame.services.architect import SolutionArchitectService

    return SolutionArchitectService(session)


ArchitectServiceDep = Annotated["SolutionArchitectService", Depends(get_architect_service)]


def _out(row: ArchitectSessionRow) -> ArchitectSessionOut:
    return ArchitectSessionOut(
        id=str(row.id),
        workspace_id=str(row.workspace_id),
        title=row.title,
        draft_yaml=row.draft_yaml,
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


def _detail_out(row: ArchitectSessionRow) -> ArchitectSessionDetailOut:
    return ArchitectSessionDetailOut(
        **_out(row).model_dump(),
        messages=[ArchitectMessageOut(**m) for m in row.messages or []],
    )


async def _require(
    session: SessionDep, session_id: uuid.UUID, workspace_id: uuid.UUID
) -> ArchitectSessionRow:
    row = await ArchitectSessionRepository(session).get(session_id, workspace_id=workspace_id)
    if row is None:
        raise ApiError(
            status.HTTP_404_NOT_FOUND, ErrorCode.ARCHITECT_SESSION_NOT_FOUND, SESSION_NOT_FOUND
        )
    return row


@router.get("", response_model=ArchitectSessionList)
async def list_sessions(
    session: SessionDep, workspace: WorkspaceDep, _auth: RequireBuilderDep
) -> ArchitectSessionList:
    """Every design draft in the workspace, most recently touched first."""
    rows = await ArchitectSessionRepository(session).list_for_workspace(workspace.id)
    return ArchitectSessionList(items=[_out(row) for row in rows])


@router.post("", response_model=ArchitectSessionOut, status_code=status.HTTP_201_CREATED)
async def create_session(
    payload: ArchitectSessionCreate,
    session: SessionDep,
    workspace: WorkspaceDep,
    auth: RequireBuilderDep,
) -> ArchitectSessionOut:
    """Start a new design. Empty until the chat endpoint (Ticket 02) writes to it."""
    # Synthetic in-memory dev user (AUTH_DISABLED=true) does not exist in users table
    user_id = None if auth.user.id == DEV_USER_ID else auth.user.id
    row = await ArchitectSessionRepository(session).create(
        workspace_id=workspace.id,
        title=payload.title or DEFAULT_ARCHITECT_SESSION_TITLE,
        user_id=user_id,
    )
    await session.commit()
    return _out(row)


@router.get("/{session_id}", response_model=ArchitectSessionDetailOut)
async def get_session(
    session_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> ArchitectSessionDetailOut:
    """The session with its full turn history and the current Blueprint draft."""
    row = await _require(session, session_id, workspace.id)
    return _detail_out(row)


@router.patch("/{session_id}", response_model=ArchitectSessionOut)
async def patch_session(
    session_id: uuid.UUID,
    payload: ArchitectSessionPatch,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> ArchitectSessionOut:
    """Rename a session, or overwrite its draft YAML by hand.

    ``messages`` is not accepted here — ``ArchitectSessionPatch`` refuses it by name — so
    this can never race the chat endpoint's own append to the turn history.
    """
    row = await _require(session, session_id, workspace.id)
    changes = payload.model_dump(exclude_unset=True)
    row = await ArchitectSessionRepository(session).update(
        row,
        title=changes.get("title"),
        draft_yaml=changes.get("draft_yaml"),
    )
    await session.commit()
    return _out(row)


@router.delete("/{session_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_session(
    session_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> None:
    """Discard a draft. Nothing else in the platform references a session, so this is final."""
    row = await _require(session, session_id, workspace.id)
    await ArchitectSessionRepository(session).delete(row)
    await session.commit()


@router.post("/{session_id}/chat", response_model=ArchitectChatResponse)
async def chat_session(
    session_id: uuid.UUID,
    payload: ArchitectChatRequest,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
    service: ArchitectServiceDep,
) -> ArchitectChatResponse:
    """Execute a conversation turn with the Solution Architect.

    Feeds the user's prompt into the reasoning model with introspected workspace context,
    synthesizes or refines the Blueprint draft, validates it, and returns the response.
    """
    row = await _require(session, session_id, workspace.id)
    result = await service.chat(
        session_row=row,
        workspace_id=workspace.id,
        user_message=payload.message,
    )
    return ArchitectChatResponse(
        reply=result.reply,
        draft_yaml=result.draft_yaml,
        blueprint=result.blueprint,
    )

"""Channel routes: register, list, get, and delete communication channels."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, status
from pydantic import ValidationError

from enxame.api.deps import (
    RequireAdminDep,
    RequireViewerDep,
    SessionDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import ChannelCreate, ChannelList, ChannelOut, ChannelUpdate
from enxame.db.models import ChannelRow
from enxame.db.repositories import AgentRepository, ChannelRepository
from enxame.domain.models import CHANNEL_CREDENTIALS_MAP, ChannelMode, ChannelStatus, ChannelType
from enxame.security.crypto import decrypt_dict, mask_sensitive_dict

router = APIRouter(prefix="/channels", tags=["channels"])


def _mask_credentials(creds: dict[str, Any]) -> dict[str, Any]:
    """Every credential a channel holds, decrypted and replaced by a placeholder on the way out."""
    decrypted = decrypt_dict(creds)
    return mask_sensitive_dict(decrypted)


def _out(row: ChannelRow) -> ChannelOut:
    return ChannelOut(
        id=str(row.id),
        name=row.name,
        type=ChannelType(row.type),
        mode=ChannelMode(row.mode),
        agent_id=str(row.agent_id) if row.agent_id else None,
        credentials=_mask_credentials(row.credentials),
        status=ChannelStatus(row.status),
        is_sandbox=bool(getattr(row, "is_sandbox", False)),
        created_at=row.created_at,
        updated_at=row.updated_at,
    )


@router.get("", response_model=ChannelList)
async def list_channels(
    session: SessionDep, workspace: WorkspaceDep, _auth: RequireViewerDep
) -> ChannelList:
    repo = ChannelRepository(session)
    rows = await repo.list(workspace_id=workspace.id)
    return ChannelList(items=[_out(r) for r in rows])


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
async def create_channel(
    payload: ChannelCreate,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireAdminDep,
) -> ChannelOut:
    # 1. Validate credentials schema based on channel type (unless sandbox mode)
    if not payload.is_sandbox:
        validator_cls = CHANNEL_CREDENTIALS_MAP.get(payload.type)
        if validator_cls:
            try:
                validator_cls.model_validate(payload.credentials)
            except ValidationError as exc:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    ErrorCode.CHANNEL_INVALID,
                    f"Invalid credentials for {payload.type}: {exc}",
                ) from exc

    # 2. If agent_id is provided, verify it belongs to this workspace
    if payload.agent_id is not None:
        agent = await AgentRepository(session).get_row(payload.agent_id, workspace_id=workspace.id)
        if agent is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                ErrorCode.AGENT_NOT_FOUND,
                "agent not found in this workspace",
            )

    repo = ChannelRepository(session)
    row = await repo.create(
        workspace_id=workspace.id,
        name=payload.name,
        type=str(payload.type),
        mode=str(payload.mode),
        agent_id=payload.agent_id,
        credentials=payload.credentials,
        status=str(ChannelStatus.ACTIVE),
        is_sandbox=payload.is_sandbox,
    )
    await session.commit()
    return _out(row)


@router.patch("/{channel_id}", response_model=ChannelOut)
async def update_channel(
    channel_id: uuid.UUID,
    payload: ChannelUpdate,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireAdminDep,
) -> ChannelOut:
    repo = ChannelRepository(session)
    row = await repo.get(channel_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.CHANNEL_NOT_FOUND, "channel not found")

    updates = payload.model_dump(exclude_unset=True)
    if "agent_id" in updates and updates["agent_id"] is not None:
        agent = await AgentRepository(session).get_row(
            updates["agent_id"], workspace_id=workspace.id
        )
        if agent is None:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                ErrorCode.AGENT_NOT_FOUND,
                "agent not found in this workspace",
            )

    target_is_sandbox = updates.get("is_sandbox", getattr(row, "is_sandbox", False))
    if "credentials" in updates and isinstance(updates["credentials"], dict):
        current_creds = decrypt_dict(row.credentials or {})
        merged_creds = dict(current_creds)
        for k, v in updates["credentials"].items():
            if v != "********" or k not in current_creds:
                merged_creds[k] = v
        updates["credentials"] = merged_creds

    if "credentials" in updates and not target_is_sandbox:
        validator_cls = CHANNEL_CREDENTIALS_MAP.get(ChannelType(row.type))
        if validator_cls:
            try:
                validator_cls.model_validate(updates["credentials"])
            except ValidationError as exc:
                raise ApiError(
                    status.HTTP_422_UNPROCESSABLE_CONTENT,
                    ErrorCode.CHANNEL_INVALID,
                    f"Invalid credentials for {row.type}: {exc}",
                ) from exc

    if "mode" in updates and updates["mode"] is not None:
        updates["mode"] = str(updates["mode"])
    if "status" in updates and updates["status"] is not None:
        updates["status"] = str(updates["status"])

    row = await repo.update(row, **updates)
    await session.commit()
    return _out(row)


@router.get("/{channel_id}", response_model=ChannelOut)
async def get_channel(
    channel_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireViewerDep,
) -> ChannelOut:
    repo = ChannelRepository(session)
    row = await repo.get(channel_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.CHANNEL_NOT_FOUND, "channel not found")
    return _out(row)


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_channel(
    channel_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireAdminDep,
) -> None:
    repo = ChannelRepository(session)
    row = await repo.get(channel_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.CHANNEL_NOT_FOUND, "channel not found")
    await repo.delete(row)
    await session.commit()

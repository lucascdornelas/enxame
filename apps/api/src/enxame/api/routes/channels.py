"""Channel routes: register, list, get, and delete communication channels."""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, status
from pydantic import ValidationError

from enxame.api.deps import SessionDep, WorkspaceDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import ChannelCreate, ChannelList, ChannelOut, ChannelUpdate
from enxame.db.models import ChannelRow
from enxame.db.repositories import AgentRepository, ChannelRepository
from enxame.domain.models import CHANNEL_CREDENTIALS_MAP, ChannelMode, ChannelStatus, ChannelType

router = APIRouter(prefix="/channels", tags=["channels"])


def _mask_credentials(creds: dict[str, Any]) -> dict[str, Any]:
    """Every credential a channel holds, replaced by a placeholder on the way out.

    A denylist rather than an allowlist of safe fields, which is the weaker shape and worth
    knowing about: a credential added to ``CHANNEL_CREDENTIALS_MAP`` without being added here
    is served in cleartext. ``test_api_channels`` pins each name, so the failure is at least
    a test away rather than a leak away.
    """
    masked = dict(creds)
    for secret_key in (
        "access_token",
        "api_token",
        # The Meta app secret and Telegram's shared token authenticate *inbound* webhooks
        # rather than outbound calls, which is exactly why they are easy to forget here and
        # exactly why leaking one is worse: it lets anybody forge a delivery.
        "app_secret",
        "bot_token",
        "client_secret",
        "secret_token",
        "webhook_signing_secret",
        "verify_token",
    ):
        if masked.get(secret_key):
            masked[secret_key] = "********"
    return masked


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
async def list_channels(session: SessionDep, workspace: WorkspaceDep) -> ChannelList:
    repo = ChannelRepository(session)
    rows = await repo.list(workspace_id=workspace.id)
    return ChannelList(items=[_out(r) for r in rows])


@router.post("", response_model=ChannelOut, status_code=status.HTTP_201_CREATED)
async def create_channel(
    payload: ChannelCreate, session: SessionDep, workspace: WorkspaceDep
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
    channel_id: uuid.UUID, session: SessionDep, workspace: WorkspaceDep
) -> ChannelOut:
    repo = ChannelRepository(session)
    row = await repo.get(channel_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.CHANNEL_NOT_FOUND, "channel not found")
    return _out(row)


@router.delete("/{channel_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_channel(
    channel_id: uuid.UUID, session: SessionDep, workspace: WorkspaceDep
) -> None:
    repo = ChannelRepository(session)
    row = await repo.get(channel_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.CHANNEL_NOT_FOUND, "channel not found")
    await repo.delete(row)
    await session.commit()

"""The tool catalogue: register, list, remove, and try one out.

The handlers are thin because the decisions are elsewhere. What a valid registration is
belongs to ``ToolCreate``, so a bad body is a 422 with the offending field named before
any handler runs; what a stored row *means* belongs to ``db.repositories.to_tool``, which
is the same translation the run executor uses; and what happens when a tool is called
belongs to the dispatcher. Left here is the mapping from a database's refusal to an HTTP
status, which is the one thing only this layer knows.
"""

from __future__ import annotations

import uuid
from typing import Any

from fastapi import APIRouter, status
from pydantic import ValidationError
from sqlalchemy.exc import IntegrityError

from enxame.adapters.tool_dispatch import build_dispatcher
from enxame.api.deps import (
    RequireBuilderDep,
    RequireViewerDep,
    SessionDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    TOOL_WRITE_FIELDS,
    ToolCreate,
    ToolList,
    ToolOut,
    ToolPatch,
    ToolTestRequest,
    ToolTestResponse,
    ToolWrite,
)
from enxame.db.base import get_session_factory
from enxame.db.models import ToolRow
from enxame.db.repositories import ToolRepository, to_tool
from enxame.domain.protocols import ToolContext
from enxame.security.crypto import (
    DEFAULT_SENSITIVE_KEYS,
    decrypt_dict,
    encrypt_dict,
    mask_sensitive_dict,
)
from enxame.services.db_step_reader import DbStepReader

router = APIRouter(prefix="/tools", tags=["tools"])

TOOL_NOT_FOUND = "tool not found"


def _readable(error: Any) -> str:
    """One of Pydantic's errors as a sentence naming the field it is about.

    The same helper ``routes.agents`` carries, and duplicated rather than shared: three lines
    against a module both would have to import, for a rendering each route is entitled to
    change on its own.
    """
    where = ".".join(str(part) for part in error.get("loc", ()))
    why = error.get("msg", "is invalid")
    return f"{where}: {why}" if where else str(why)


def _out(row: ToolRow) -> ToolOut:
    decrypted_config = decrypt_dict(row.config)
    masked_config = mask_sensitive_dict(decrypted_config)
    return ToolOut(
        id=str(row.id),
        kind=row.kind,
        name=row.name,
        description=row.description,
        input_schema=row.input_schema,
        config=masked_config,
        enabled=row.enabled,
        created_at=row.created_at,
    )


@router.get("", response_model=ToolList)
async def list_tools(
    session: SessionDep, workspace: WorkspaceDep, _auth: RequireViewerDep
) -> ToolList:
    """Every registered tool, newest first and unpaginated.

    Uncapped where ``RunRepository.list`` caps at 50, and deliberately: runs accumulate on
    their own, one row per execution for ever, while the catalogue only grows when a human
    registers something. A cap without a cursor would silently hide the oldest tools from
    the page an operator uses to find them.
    """
    rows = await ToolRepository(session).list(workspace_id=workspace.id)
    return ToolList(items=[_out(row) for row in rows])


@router.post("", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def create_tool(
    payload: ToolCreate,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> ToolOut:
    """Register a tool. ``payload.config`` arrives already parsed by its kind's model."""
    try:
        row = await ToolRepository(session).create(
            workspace_id=workspace.id,
            kind=str(payload.kind),
            name=payload.name,
            description=payload.description,
            input_schema=payload.input_schema,
            config=payload.config,
            enabled=payload.enabled,
        )
        await session.commit()
    except IntegrityError as exc:
        # The only unique constraint on the table is (workspace_id, name), and the name is the handle
        # an agent's tool list is written against — so a collision is a client error to
        # correct, not a failure to report.
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.TOOL_NAME_TAKEN,
            "a tool with that name already exists",
        ) from exc

    return _out(row)


@router.patch("/{tool_id}", response_model=ToolOut)
async def patch_tool(
    tool_id: uuid.UUID,
    payload: ToolPatch,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> ToolOut:
    """Edit a registration, or switch the tool off.

    **Validated by merging, not by field.** A body naming only ``config`` has to be parsed by
    the ``kind`` already stored, and a body naming only ``name`` must not re-run a config
    check against nothing. So the stored row is overlaid with what arrived and the result
    goes through ``ToolWrite`` — the same model a registration passes, which is what keeps an
    edit from reaching a state a create is refused for: a plaintext URL past the SSRF guard,
    or a JMESPath expression nobody compiled.

    **The kind is refused rather than ignored.** Changing it in place would leave a config
    belonging to one kind and an executor chosen by another; ignoring the field silently
    would leave an operator believing it worked.

    ``enabled`` is not part of the registration and needs no revalidation — it is the kill
    switch ``to_agent`` reads to drop a tool before any agent's model is bound.
    """
    repo = ToolRepository(session)
    row = await repo.get(tool_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TOOL_NOT_FOUND, TOOL_NOT_FOUND)

    fields = payload.model_dump(exclude_unset=True)
    written = {field: value for field, value in fields.items() if field in TOOL_WRITE_FIELDS}

    if written:
        current = {
            "kind": row.kind,
            "name": row.name,
            "description": row.description,
            "input_schema": row.input_schema,
            "config": decrypt_dict(row.config),
            "enabled": row.enabled,
        }
        try:
            merged = ToolWrite.model_validate({**current, **written})
        except ValidationError as exc:
            raise ApiError(
                status.HTTP_422_UNPROCESSABLE_CONTENT,
                ErrorCode.TOOL_INVALID,
                "; ".join(_readable(error) for error in exc.errors()),
            ) from exc

        row.name = merged.name
        row.description = merged.description
        # The parsed forms, not what arrived: the config carries its defaults filled in, and
        # a ``transform``'s input schema is the one the platform generates (§4.2.3) rather
        # than whatever the row held from an earlier kind of edit.
        row.config = encrypt_dict(merged.config, keys=DEFAULT_SENSITIVE_KEYS)
        row.input_schema = merged.input_schema or row.input_schema

    if "enabled" in fields:
        row.enabled = fields["enabled"]

    try:
        await session.commit()
    except IntegrityError as exc:
        # The name is unique per workspace.
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT,
            ErrorCode.TOOL_NAME_TAKEN,
            "a tool with that name already exists",
        ) from exc

    return _out(row)


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(
    tool_id: uuid.UUID,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> None:
    repo = ToolRepository(session)
    row = await repo.get(tool_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TOOL_NOT_FOUND, TOOL_NOT_FOUND)
    try:
        await repo.delete(row)
        await session.commit()
    except IntegrityError as exc:
        # ``agent_tools`` references the tool with ON DELETE RESTRICT, so the database
        # refuses rather than quietly stripping a capability from every agent holding it.
        await session.rollback()
        raise ApiError(
            status.HTTP_409_CONFLICT, ErrorCode.TOOL_IN_USE, "the tool is in use by an agent"
        ) from exc


@router.post("/{tool_id}/test", response_model=ToolTestResponse)
async def test_tool(
    tool_id: uuid.UUID,
    payload: ToolTestRequest,
    session: SessionDep,
    workspace: WorkspaceDep,
    _auth: RequireBuilderDep,
) -> ToolTestResponse:
    """Run the tool on its own. This is the main path for debugging a registration."""
    row = await ToolRepository(session).get(tool_id, workspace_id=workspace.id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TOOL_NOT_FOUND, TOOL_NOT_FOUND)

    dispatcher = build_dispatcher(DbStepReader(get_session_factory()))
    result = await dispatcher.execute(to_tool(row), payload.input, ToolContext())
    return ToolTestResponse(
        content=result.content, is_error=result.is_error, status_code=result.status_code
    )

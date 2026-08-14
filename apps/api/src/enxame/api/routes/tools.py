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

from fastapi import APIRouter, status
from sqlalchemy.exc import IntegrityError

from enxame.adapters.tool_dispatch import build_dispatcher
from enxame.api.deps import SessionDep
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    ToolCreate,
    ToolList,
    ToolOut,
    ToolPatch,
    ToolTestRequest,
    ToolTestResponse,
)
from enxame.db.base import get_session_factory
from enxame.db.models import ToolRow
from enxame.db.repositories import ToolRepository, to_tool
from enxame.domain.protocols import ToolContext
from enxame.services.db_step_reader import DbStepReader

router = APIRouter(prefix="/tools", tags=["tools"])

TOOL_NOT_FOUND = "tool not found"


def _out(row: ToolRow) -> ToolOut:
    return ToolOut(
        id=str(row.id),
        kind=row.kind,
        name=row.name,
        description=row.description,
        input_schema=row.input_schema,
        config=row.config,
        enabled=row.enabled,
        created_at=row.created_at,
    )


@router.get("", response_model=ToolList)
async def list_tools(session: SessionDep) -> ToolList:
    """Every registered tool, newest first and unpaginated.

    Uncapped where ``RunRepository.list`` caps at 50, and deliberately: runs accumulate on
    their own, one row per execution for ever, while the catalogue only grows when a human
    registers something. A cap without a cursor would silently hide the oldest tools from
    the page an operator uses to find them.
    """
    rows = await ToolRepository(session).list()
    return ToolList(items=[_out(row) for row in rows])


@router.post("", response_model=ToolOut, status_code=status.HTTP_201_CREATED)
async def create_tool(payload: ToolCreate, session: SessionDep) -> ToolOut:
    """Register a tool. ``payload.config`` arrives already parsed by its kind's model."""
    try:
        row = await ToolRepository(session).create(
            kind=str(payload.kind),
            name=payload.name,
            description=payload.description,
            input_schema=payload.input_schema,
            config=payload.config,
            enabled=payload.enabled,
        )
        await session.commit()
    except IntegrityError as exc:
        # The only unique constraint on the table is the name, and the name is the handle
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
async def patch_tool(tool_id: uuid.UUID, payload: ToolPatch, session: SessionDep) -> ToolOut:
    """Switch a tool off, or back on.

    ``enabled`` is described throughout as the operator's kill switch — ``to_agent`` drops a
    disabled tool before any agent's model is bound, so switching it off stops every agent
    calling it on the next run, without editing the tool list of each one. Until this route
    there was no way to do it after registration: the only lever on a live tool was
    ``DELETE``, which the foreign key refuses with a 409 precisely when the tool is in use —
    which is exactly when disabling is what one wants.

    The registration itself is not editable here. A tool's config is what its input schema
    and its callers were written against, and changing it under a running agent is a larger
    question than this route.
    """
    repo = ToolRepository(session)
    row = await repo.get(tool_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TOOL_NOT_FOUND, TOOL_NOT_FOUND)

    for field, value in payload.model_dump(exclude_unset=True).items():
        setattr(row, field, value)
    await session.commit()
    return _out(row)


@router.delete("/{tool_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_tool(tool_id: uuid.UUID, session: SessionDep) -> None:
    repo = ToolRepository(session)
    row = await repo.get(tool_id)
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
) -> ToolTestResponse:
    """Run the tool on its own. This is the main path for debugging a registration.

    A failed call is a 200 carrying ``is_error``, not an HTTP failure: the dispatcher's
    contract is that it reports rather than raises, and the operator asked what happens
    when this tool is called — "it answers 500" is the answer, not an error in answering.

    The context is the empty one, and this is the only caller entitled to it: there is no
    run here. A ``transform`` tested through this route can therefore only be given inline
    data — ``source_step`` has no history to point into — and it says so rather than
    resolving against some other run's steps.
    """
    row = await ToolRepository(session).get(tool_id)
    if row is None:
        raise ApiError(status.HTTP_404_NOT_FOUND, ErrorCode.TOOL_NOT_FOUND, TOOL_NOT_FOUND)

    dispatcher = build_dispatcher(DbStepReader(get_session_factory()))
    result = await dispatcher.execute(to_tool(row), payload.input, ToolContext())
    return ToolTestResponse(
        content=result.content, is_error=result.is_error, status_code=result.status_code
    )

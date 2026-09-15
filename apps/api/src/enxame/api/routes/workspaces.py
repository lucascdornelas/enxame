"""Workspace routes: register, list, and retrieve workspaces."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status
from sqlalchemy.exc import IntegrityError

from enxame.api.deps import SessionDep, WorkspaceDep
from enxame.api.errors import ApiError
from enxame.api.schemas import WorkspaceCreate, WorkspaceResponse
from enxame.db.repositories import WorkspaceRepository
from enxame.services.blueprint_exporter import (
    export_workspace_to_blueprint,
    serialize_blueprint_to_yaml,
)

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace(body: WorkspaceCreate, session: SessionDep) -> WorkspaceResponse:
    repo = WorkspaceRepository(session)
    existing = await repo.get_by_slug(body.slug)
    if existing is not None:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            message=f"Workspace slug '{body.slug}' is already in use",
            code="slug_in_use",
        )
    try:
        ws = await repo.create(slug=body.slug, name=body.name)
        await session.commit()
    except IntegrityError as exc:
        await session.rollback()
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            message=f"Workspace slug '{body.slug}' is already in use",
            code="slug_in_use",
        ) from exc
    return WorkspaceResponse.model_validate(ws.model_dump())


@router.get("", response_model=list[WorkspaceResponse])
async def list_workspaces(session: SessionDep) -> list[WorkspaceResponse]:
    repo = WorkspaceRepository(session)
    workspaces = await repo.list()
    return [WorkspaceResponse.model_validate(w.model_dump()) for w in workspaces]


@router.get("/current", response_model=WorkspaceResponse)
async def get_current_workspace_info(workspace: WorkspaceDep) -> WorkspaceResponse:
    return WorkspaceResponse.model_validate(workspace.model_dump())


@router.get("/export-blueprint")
async def export_blueprint(
    workspace: WorkspaceDep,
    session: SessionDep,
) -> Response:
    """Export active workspace topology as declarative Blueprint YAML with sanitized secrets."""
    blueprint = await export_workspace_to_blueprint(session=session, workspace=workspace)
    yaml_text = serialize_blueprint_to_yaml(blueprint)
    filename = f"blueprint-{workspace.slug}.yaml"
    return Response(
        content=yaml_text,
        media_type="application/x-yaml",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )


@router.get("/{id_or_slug}", response_model=WorkspaceResponse)
async def get_workspace(id_or_slug: str, session: SessionDep) -> WorkspaceResponse:
    repo = WorkspaceRepository(session)
    try:
        ws_id = uuid.UUID(id_or_slug)
        ws = await repo.get(ws_id)
    except ValueError:
        ws = await repo.get_by_slug(id_or_slug)
    if ws is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            message=f"Workspace '{id_or_slug}' not found",
            code="workspace_not_found",
        )
    return WorkspaceResponse.model_validate(ws.model_dump())

"""Workspace routes: register, list, and retrieve workspaces."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status
from sqlalchemy.exc import IntegrityError

from enxame.api.deps import (
    RequireBuilderDep,
    RequireViewerDep,
    SessionDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    BlueprintImportRequest,
    BlueprintImportResponse,
    WorkspaceCreate,
    WorkspaceResponse,
)
from enxame.blueprints.catalog import (
    TemplateNotFoundError,
    get_official_template,
)
from enxame.db.repositories import WorkspaceRepository
from enxame.services.blueprint_exporter import (
    export_workspace_to_blueprint,
    serialize_blueprint_to_yaml,
)
from enxame.services.blueprint_importer import (
    BlueprintValidationError,
    import_blueprint,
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
async def get_current_workspace_info(
    workspace: WorkspaceDep, _auth: RequireViewerDep
) -> WorkspaceResponse:
    return WorkspaceResponse.model_validate(workspace.model_dump())


@router.get("/export-blueprint")
async def export_blueprint(
    workspace: WorkspaceDep,
    session: SessionDep,
    _auth: RequireBuilderDep,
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


@router.post(
    "/import-blueprint",
    response_model=BlueprintImportResponse,
    status_code=status.HTTP_201_CREATED,
)
async def import_workspace_blueprint(
    body: BlueprintImportRequest,
    workspace: WorkspaceDep,
    session: SessionDep,
    _auth: RequireBuilderDep,
) -> BlueprintImportResponse:
    """Import and provision a declarative Blueprint YAML into the active workspace."""
    blueprint_yaml = body.yaml
    if not blueprint_yaml and body.template_slug:
        try:
            template = get_official_template(body.template_slug)
            blueprint_yaml = template.raw_yaml
        except TemplateNotFoundError as exc:
            raise ApiError(
                status_code=status.HTTP_404_NOT_FOUND,
                code=ErrorCode.TEMPLATE_NOT_FOUND,
                message=f"Template '{body.template_slug}' not found",
            ) from exc

    if not blueprint_yaml:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.TEMPLATE_NOT_FOUND,
            message=f"Template '{body.template_slug}' not found",
        )

    try:
        result = await import_blueprint(
            session=session,
            workspace=workspace,
            blueprint_yaml=blueprint_yaml,
            variable_values=body.variable_values,
        )
        await session.commit()
    except BlueprintValidationError as exc:
        await session.rollback()
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=ErrorCode.BLUEPRINT_VALIDATION_FAILED,
            message=str(exc),
        ) from exc
    except Exception:
        await session.rollback()
        raise

    return BlueprintImportResponse(
        workspace_id=result.workspace_id,
        tools_created=result.tools_created,
        knowledge_bases_created=result.knowledge_bases_created,
        agents_created=result.agents_created,
        delegations_created=result.delegations_created,
        triggers_created=result.triggers_created,
        channels_created=result.channels_created,
        agent_ids=result.agent_ids,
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

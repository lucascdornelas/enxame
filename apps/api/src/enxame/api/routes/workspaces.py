"""Workspace routes: register, list, and retrieve workspaces."""

from __future__ import annotations

import uuid

from fastapi import APIRouter, Response, status
from sqlalchemy.exc import IntegrityError

from enxame.api.deps import (
    DEV_USER,
    RequireAdminDep,
    RequireBuilderDep,
    RequireViewerDep,
    SessionDep,
    SettingsDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError, ErrorCode
from enxame.api.schemas import (
    BlueprintImportRequest,
    BlueprintImportResponse,
    WorkspaceCreate,
    WorkspaceMemberInviteRequest,
    WorkspaceMemberResponse,
    WorkspaceMemberUpdateRequest,
    WorkspaceResponse,
)
from enxame.blueprints.catalog import (
    TemplateNotFoundError,
    get_official_template,
)
from enxame.db.repositories import (
    UserRepository,
    WorkspaceMembershipRepository,
    WorkspaceRepository,
)
from enxame.domain.models import WorkspaceRole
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


@router.get("/{workspace_id}/members", response_model=list[WorkspaceMemberResponse])
async def list_workspace_members(
    workspace: WorkspaceDep,
    session: SessionDep,
    settings: SettingsDep,
    _auth: RequireViewerDep,
) -> list[WorkspaceMemberResponse]:
    """List active members of the workspace with their name, email, and role."""
    mem_repo = WorkspaceMembershipRepository(session)
    items = await mem_repo.list_for_workspace_with_users(workspace.id)
    if not items and settings.auth_disabled:
        return [
            WorkspaceMemberResponse(
                id=uuid.UUID("00000000-0000-0000-0000-000000000001"),
                user_id=DEV_USER.id,
                workspace_id=workspace.id,
                role=WorkspaceRole.ADMIN,
                name=DEV_USER.name,
                email=DEV_USER.email,
                avatar_url=DEV_USER.avatar_url,
                created_at=DEV_USER.created_at,
            )
        ]
    return [
        WorkspaceMemberResponse(
            id=m.id,
            user_id=u.id,
            workspace_id=m.workspace_id,
            role=m.role,
            name=u.name,
            email=u.email,
            avatar_url=u.avatar_url,
            created_at=m.created_at,
            updated_at=m.updated_at,
        )
        for m, u in items
    ]


@router.post(
    "/{workspace_id}/members/invite",
    response_model=WorkspaceMemberResponse,
    status_code=status.HTTP_201_CREATED,
)
async def invite_workspace_member(
    body: WorkspaceMemberInviteRequest,
    workspace: WorkspaceDep,
    session: SessionDep,
    _auth: RequireAdminDep,
) -> WorkspaceMemberResponse:
    """Invite a user by email to the workspace with an initial role."""
    clean_email = body.email.strip().lower()
    if not clean_email or "@" not in clean_email:
        raise ApiError(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            code=ErrorCode.MEMBER_INVALID,
            message="Valid email address is required",
        )

    user_repo = UserRepository(session)
    mem_repo = WorkspaceMembershipRepository(session)

    user = await user_repo.get_by_email(clean_email)
    if user is None:
        name_hint = clean_email.split("@")[0].replace(".", " ").replace("_", " ").title()
        user = await user_repo.create(email=clean_email, name=name_hint)

    existing_mem = await mem_repo.get(user.id, workspace.id)
    if existing_mem is not None:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            code=ErrorCode.MEMBER_ALREADY_EXISTS,
            message="User is already a member of this workspace",
        )

    membership = await mem_repo.create(
        user_id=user.id,
        workspace_id=workspace.id,
        role=body.role,
    )
    await session.commit()

    return WorkspaceMemberResponse(
        id=membership.id,
        user_id=user.id,
        workspace_id=workspace.id,
        role=membership.role,
        name=user.name,
        email=user.email,
        avatar_url=user.avatar_url,
        created_at=membership.created_at,
        updated_at=membership.updated_at,
    )


async def _ensure_not_last_admin(
    mem_repo: WorkspaceMembershipRepository,
    workspace_id: uuid.UUID,
    membership_role: WorkspaceRole,
    new_role: WorkspaceRole | None = None,
) -> None:
    if membership_role == WorkspaceRole.ADMIN and (
        new_role is None or new_role != WorkspaceRole.ADMIN
    ):
        admin_count = await mem_repo.count_admins(workspace_id)
        if admin_count <= 1:
            raise ApiError(
                status_code=status.HTTP_400_BAD_REQUEST,
                code=ErrorCode.CANNOT_REMOVE_LAST_ADMIN,
                message="Cannot remove or demote the last administrator of the workspace",
            )


@router.patch(
    "/{workspace_id}/members/{member_id}",
    response_model=WorkspaceMemberResponse,
)
async def update_workspace_member_role(
    member_id: uuid.UUID,
    body: WorkspaceMemberUpdateRequest,
    workspace: WorkspaceDep,
    session: SessionDep,
    _auth: RequireAdminDep,
) -> WorkspaceMemberResponse:
    """Update a workspace member's role (admin only). Protects last admin from demotion."""
    mem_repo = WorkspaceMembershipRepository(session)
    pair = await mem_repo.get_with_user(member_id, workspace_id=workspace.id)
    if pair is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.MEMBER_NOT_FOUND,
            message="Workspace member not found",
        )
    membership, user = pair

    await _ensure_not_last_admin(
        mem_repo,
        workspace_id=workspace.id,
        membership_role=membership.role,
        new_role=body.role,
    )

    updated_membership = await mem_repo.update_role(member_id, body.role)
    if updated_membership is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.MEMBER_NOT_FOUND,
            message="Workspace member not found",
        )
    await session.commit()

    return WorkspaceMemberResponse(
        id=updated_membership.id,
        user_id=user.id,
        workspace_id=workspace.id,
        role=updated_membership.role,
        name=user.name,
        email=user.email,
        avatar_url=user.avatar_url,
        created_at=updated_membership.created_at,
        updated_at=updated_membership.updated_at,
    )


@router.delete(
    "/{workspace_id}/members/{member_id}",
    status_code=status.HTTP_204_NO_CONTENT,
)
async def delete_workspace_member(
    member_id: uuid.UUID,
    workspace: WorkspaceDep,
    session: SessionDep,
    _auth: RequireAdminDep,
) -> Response:
    """Revoke a member's access to the workspace (admin only). Protects last admin from removal."""
    mem_repo = WorkspaceMembershipRepository(session)
    pair = await mem_repo.get_with_user(member_id, workspace_id=workspace.id)
    if pair is None:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.MEMBER_NOT_FOUND,
            message="Workspace member not found",
        )
    membership, _user = pair

    await _ensure_not_last_admin(
        mem_repo,
        workspace_id=workspace.id,
        membership_role=membership.role,
    )

    deleted = await mem_repo.delete(member_id)
    if not deleted:
        raise ApiError(
            status_code=status.HTTP_404_NOT_FOUND,
            code=ErrorCode.MEMBER_NOT_FOUND,
            message="Workspace member not found",
        )
    await session.commit()
    return Response(status_code=status.HTTP_204_NO_CONTENT)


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

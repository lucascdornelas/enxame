"""What a route asks FastAPI for, and who closes it afterwards.

Both dependencies hand over something that owns a connection, and both are written as
generators so the closing is FastAPI's job rather than each handler's. A session that is
not returned to the pool and a Redis client that is not closed cost one connection per
request, and neither failure is visible until the pool is empty.
"""

from __future__ import annotations

import uuid
from collections.abc import AsyncIterator
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Annotated

from fastapi import Depends, Header, Request
from sqlalchemy.ext.asyncio import AsyncSession

from enxame.adapters.redis_bus import RedisEventBus
from enxame.api.errors import ApiError, ErrorCode
from enxame.config import Settings, get_settings
from enxame.db.base import get_session_factory
from enxame.db.repositories import (
    UserRepository,
    WorkspaceMembershipRepository,
    WorkspaceRepository,
)
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    User,
    Workspace,
    WorkspaceRole,
    WorkspaceStatus,
)
from enxame.security.auth import (
    InvalidTokenError,
    TokenExpiredError,
    decode_access_token,
)

DEV_USER_ID = uuid.UUID("00000000-0000-0000-0000-000000000001")
DEV_USER = User(
    id=DEV_USER_ID,
    email="admin@enxame.local",
    name="Development Admin",
    created_at=datetime.fromtimestamp(0, UTC),
)


@dataclass(frozen=True)
class CurrentMember:
    user: User
    workspace: Workspace
    role: WorkspaceRole
    membership_id: uuid.UUID | None = None


async def get_session() -> AsyncIterator[AsyncSession]:
    """One session per request, as the unit of work the repositories borrow.

    Nothing commits here. A handler that writes more than one table has to decide where
    its transaction ends, and a dependency that committed on the way out would end it for
    them — after the response body had already been built.
    """
    async with get_session_factory()() as session:
        yield session


async def get_bus() -> AsyncIterator[RedisEventBus]:
    """A bus for the duration of one request, closed even if the handler raises.

    Per request rather than a shared module-level client: the only consumer is the SSE
    stream, whose request lasts as long as the run it is watching, so the pool this opens
    is held exactly while it is being used. That stops being the right trade the moment a
    short request depends on it — see the Task 20 notes.
    """
    bus = RedisEventBus()
    try:
        yield bus
    finally:
        await bus.close()


# Annotated aliases rather than ``= Depends(...)`` in each signature: a call in an argument
# default is evaluated once at import and shared by every request, which is harmless for
# ``Depends`` and a bug for anything else — so the linter refuses the whole shape, and this
# is the spelling FastAPI documents for saying the same thing once.
SessionDep = Annotated[AsyncSession, Depends(get_session)]
BusDep = Annotated[RedisEventBus, Depends(get_bus)]


async def get_current_workspace(
    request: Request,
    session: SessionDep,
    x_workspace_id: Annotated[str | None, Header(alias="X-Workspace-ID")] = None,
) -> Workspace:
    """Resolve the active workspace from path param, header or fall back to default."""
    target = request.path_params.get("workspace_id") or x_workspace_id
    if not target or target.strip() == "":
        ws = Workspace(
            id=DEFAULT_WORKSPACE_ID,
            slug=DEFAULT_WORKSPACE_SLUG,
            name="Default Workspace",
            status=WorkspaceStatus.ACTIVE,
            created_at=datetime.now(UTC),
            updated_at=datetime.now(UTC),
        )
        request.state.workspace = ws
        return ws

    repo = WorkspaceRepository(session)
    try:
        ws_id = uuid.UUID(target)
        ws = await repo.get(ws_id)
    except ValueError:
        ws = await repo.get_by_slug(target)

    if ws is None:
        raise ApiError(
            status_code=404,
            message=f"Workspace '{target}' not found",
            code="workspace_not_found",
        )
    if ws.status == WorkspaceStatus.SUSPENDED:
        raise ApiError(
            status_code=403,
            message=f"Workspace '{ws.slug}' is suspended",
            code="workspace_suspended",
        )
    request.state.workspace = ws
    return ws


WorkspaceDep = Annotated[Workspace, Depends(get_current_workspace)]
SettingsDep = Annotated[Settings, Depends(get_settings)]


async def get_current_user(
    request: Request,
    session: SessionDep,
    settings: SettingsDep,
    authorization: Annotated[str | None, Header()] = None,
) -> User:
    """Extract and validate the current authenticated user from Bearer JWT."""
    if settings.auth_disabled:
        request.state.user = DEV_USER
        return DEV_USER

    if not authorization or not authorization.startswith("Bearer "):
        raise ApiError(
            status_code=401,
            message="Missing or invalid Authorization header",
            code="not_authenticated",
        )

    token = authorization.removeprefix("Bearer ").strip()
    fallback_secrets: list[str] = []
    if settings.supabase_jwt_secret:
        fallback_secrets.append(settings.supabase_jwt_secret.get_secret_value())

    try:
        payload = decode_access_token(
            token,
            secret=settings.jwt_secret.get_secret_value(),
            fallback_secrets=fallback_secrets,
            algorithms=[settings.jwt_algorithm],
        )
    except TokenExpiredError as exc:
        raise ApiError(
            status_code=401,
            message="Access token has expired",
            code="token_expired",
        ) from exc
    except InvalidTokenError as exc:
        raise ApiError(
            status_code=401,
            message=f"Invalid access token: {exc}",
            code="invalid_token",
        ) from exc

    user_repo = UserRepository(session)
    user = await user_repo.get(payload.user_id)
    if user is None:
        # If token was signed with a federated/cloud secret (Supabase), JIT provision user
        if settings.supabase_jwt_secret:
            user = await user_repo.create(
                user_id=payload.user_id,
                email=payload.email,
            )
            await session.commit()
        else:
            raise ApiError(
                status_code=401,
                message="User not found",
                code="user_not_found",
            )

    request.state.user = user
    return user


CurrentUserDep = Annotated[User, Depends(get_current_user)]


async def get_current_member(
    request: Request,
    session: SessionDep,
    user: CurrentUserDep,
    workspace: WorkspaceDep,
    settings: SettingsDep,
) -> CurrentMember:
    """Resolve the active membership and role for the user in the active workspace."""
    if settings.auth_disabled:
        member = CurrentMember(
            user=user,
            workspace=workspace,
            role=WorkspaceRole.ADMIN,
        )
        request.state.member = member
        return member

    membership_repo = WorkspaceMembershipRepository(session)
    membership = await membership_repo.get(user.id, workspace.id)
    if membership is None:
        raise ApiError(
            status_code=403,
            message="User is not a member of this workspace",
            code="forbidden_workspace_access",
        )

    member = CurrentMember(
        user=user,
        workspace=workspace,
        role=membership.role,
        membership_id=membership.id,
    )
    request.state.member = member
    return member


CurrentMemberDep = Annotated[CurrentMember, Depends(get_current_member)]


class RequireRole:
    """FastAPI dependency to enforce role-based access control (RBAC)."""

    def __init__(self, *allowed_roles: WorkspaceRole | str) -> None:
        self.allowed_roles = {
            r if isinstance(r, WorkspaceRole) else WorkspaceRole(str(r))
            for r in allowed_roles
        }

    async def __call__(
        self, member: Annotated[CurrentMember, Depends(get_current_member)]
    ) -> CurrentMember:
        if member.role not in self.allowed_roles:
            raise ApiError(
                status_code=403,
                code=ErrorCode.INSUFFICIENT_PERMISSIONS,
                message=f"Insufficient permissions. Required role in: {', '.join(r.value for r in sorted(self.allowed_roles))}",
            )
        return member


RequireAdminDep = Annotated[CurrentMember, Depends(RequireRole(WorkspaceRole.ADMIN))]
RequireBuilderDep = Annotated[
    CurrentMember, Depends(RequireRole(WorkspaceRole.ADMIN, WorkspaceRole.BUILDER))
]
RequireOperatorDep = Annotated[
    CurrentMember,
    Depends(RequireRole(WorkspaceRole.ADMIN, WorkspaceRole.BUILDER, WorkspaceRole.OPERATOR)),
]
RequireViewerDep = Annotated[
    CurrentMember,
    Depends(
        RequireRole(
            WorkspaceRole.ADMIN,
            WorkspaceRole.BUILDER,
            WorkspaceRole.OPERATOR,
            WorkspaceRole.VIEWER,
        )
    ),
]


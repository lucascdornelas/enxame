"""Authentication endpoints: register, login, and me."""

from __future__ import annotations

from fastapi import APIRouter, status
from sqlalchemy.exc import IntegrityError

from enxame.api.deps import (
    CurrentUserDep,
    SessionDep,
    SettingsDep,
    WorkspaceDep,
)
from enxame.api.errors import ApiError
from enxame.api.schemas import (
    AuthTokenResponse,
    CurrentUserResponse,
    UserLoginRequest,
    UserRegisterRequest,
    UserResponse,
    WorkspaceMembershipSummary,
)
from enxame.db.repositories import (
    UserRepository,
    WorkspaceMembershipRepository,
    WorkspaceRepository,
)
from enxame.domain.models import (
    DEFAULT_WORKSPACE_ID,
    DEFAULT_WORKSPACE_SLUG,
    WorkspaceRole,
)
from enxame.security.auth import (
    create_access_token,
    hash_password,
    verify_password,
)

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=AuthTokenResponse, status_code=status.HTTP_201_CREATED)
async def register_user(
    body: UserRegisterRequest,
    session: SessionDep,
    settings: SettingsDep,
) -> AuthTokenResponse:

    user_repo = UserRepository(session)
    existing = await user_repo.get_by_email(body.email)
    if existing is not None:
        raise ApiError(
            status_code=status.HTTP_409_CONFLICT,
            message="An account with this email already exists",
            code="email_in_use",
        )

    hashed = hash_password(body.password)
    user = await user_repo.create(
        email=body.email,
        hashed_password=hashed,
        name=body.name,
    )

    # Ensure user is linked as admin to default workspace
    ws_repo = WorkspaceRepository(session)
    default_ws = await ws_repo.get(DEFAULT_WORKSPACE_ID)
    if default_ws is None:
        try:
            await ws_repo.create(
                slug=DEFAULT_WORKSPACE_SLUG,
                name="Default Workspace",
                workspace_id=DEFAULT_WORKSPACE_ID,
            )
        except IntegrityError:
            pass

    mem_repo = WorkspaceMembershipRepository(session)
    existing_mem = await mem_repo.get(user.id, DEFAULT_WORKSPACE_ID)
    if existing_mem is None:
        try:
            await mem_repo.create(
                user_id=user.id,
                workspace_id=DEFAULT_WORKSPACE_ID,
                role=WorkspaceRole.ADMIN,
            )
        except IntegrityError:
            pass

    await session.commit()

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        secret=settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    return AuthTokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            avatar_url=user.avatar_url,
            created_at=user.created_at,
        ),
    )


@router.post("/login", response_model=AuthTokenResponse, status_code=status.HTTP_200_OK)
async def login_user(
    body: UserLoginRequest,
    session: SessionDep,
    settings: SettingsDep,
) -> AuthTokenResponse:

    user_repo = UserRepository(session)
    user = await user_repo.get_by_email(body.email)
    if user is None or not user.hashed_password:
        raise ApiError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            message="Invalid email or password",
            code="invalid_credentials",
        )

    if not verify_password(body.password, user.hashed_password):
        raise ApiError(
            status_code=status.HTTP_401_UNAUTHORIZED,
            message="Invalid email or password",
            code="invalid_credentials",
        )

    token = create_access_token(
        user_id=user.id,
        email=user.email,
        secret=settings.jwt_secret.get_secret_value(),
        algorithm=settings.jwt_algorithm,
    )

    return AuthTokenResponse(
        access_token=token,
        token_type="bearer",
        user=UserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            avatar_url=user.avatar_url,
            created_at=user.created_at,
        ),
    )


@router.get("/me", response_model=CurrentUserResponse, status_code=status.HTTP_200_OK)
async def get_me(
    user: CurrentUserDep,
    workspace: WorkspaceDep,
    session: SessionDep,
    settings: SettingsDep,
) -> CurrentUserResponse:

    if settings.auth_disabled:
        return CurrentUserResponse(
            id=user.id,
            email=user.email,
            name=user.name,
            avatar_url=user.avatar_url,
            created_at=user.created_at,
            active_workspace_id=workspace.id,
            active_role=WorkspaceRole.ADMIN,
            memberships=[
                WorkspaceMembershipSummary(
                    workspace_id=workspace.id,
                    role=WorkspaceRole.ADMIN,
                )
            ],
        )

    mem_repo = WorkspaceMembershipRepository(session)
    user_memberships = await mem_repo.list_for_user(user.id)
    active_role = None
    for m in user_memberships:
        if m.workspace_id == workspace.id:
            active_role = m.role
            break

    return CurrentUserResponse(
        id=user.id,
        email=user.email,
        name=user.name,
        avatar_url=user.avatar_url,
        created_at=user.created_at,
        active_workspace_id=workspace.id,
        active_role=active_role,
        memberships=[
            WorkspaceMembershipSummary(
                workspace_id=m.workspace_id,
                role=m.role,
            )
            for m in user_memberships
        ],
    )

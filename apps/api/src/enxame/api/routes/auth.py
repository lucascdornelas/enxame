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
    AuthProviderConfigResponse,
    AuthTokenResponse,
    CurrentUserResponse,
    SocialAuthRequest,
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
from enxame.security.social import SocialAuthError, resolve_social_profile

router = APIRouter(prefix="/auth", tags=["auth"])


@router.get("/config", response_model=AuthProviderConfigResponse, status_code=status.HTTP_200_OK)
async def get_auth_config(settings: SettingsDep) -> AuthProviderConfigResponse:
    """Return configured authentication providers and client identifiers for the web interface."""
    return AuthProviderConfigResponse(
        provider=settings.auth_provider,
        auth_disabled=settings.auth_disabled,
        google_enabled=bool(settings.google_client_id),
        google_client_id=settings.google_client_id,
        github_enabled=bool(settings.github_client_id),
        github_client_id=settings.github_client_id,
        supabase_enabled=bool(settings.supabase_url or settings.supabase_jwt_secret),
    )


@router.post("/social", response_model=AuthTokenResponse, status_code=status.HTTP_200_OK)
async def social_login(
    body: SocialAuthRequest,
    session: SessionDep,
    settings: SettingsDep,
) -> AuthTokenResponse:
    """Exchange social credentials/tokens (Google, GitHub, Supabase, Firebase) for an Enxame session token.

    Performs Just-in-Time (JIT) provisioning for new users and assigns default or target workspace memberships.
    """
    google_secret_str = (
        settings.google_client_secret.get_secret_value()
        if settings.google_client_secret
        else None
    )
    github_secret_str = (
        settings.github_client_secret.get_secret_value()
        if settings.github_client_secret
        else None
    )
    supabase_secret_str = (
        settings.supabase_jwt_secret.get_secret_value()
        if settings.supabase_jwt_secret
        else None
    )

    try:
        profile = await resolve_social_profile(
            provider=body.provider,
            token=body.token,
            code=body.code,
            redirect_uri=body.redirect_uri,
            email=body.email,
            name=body.name,
            avatar_url=body.avatar_url,
            google_client_id=settings.google_client_id,
            google_client_secret=google_secret_str,
            github_client_id=settings.github_client_id,
            github_client_secret=github_secret_str,
            supabase_jwt_secret=supabase_secret_str,
        )
    except SocialAuthError as err:
        raise ApiError(
            status_code=status.HTTP_400_BAD_REQUEST,
            message=str(err),
            code="social_auth_failed",
        )

    user_repo = UserRepository(session)
    user = await user_repo.get_by_email(profile.email)
    if user is None:
        user = await user_repo.create(
            email=profile.email,
            hashed_password=None,
            name=profile.name,
            avatar_url=profile.avatar_url,
        )
    else:
        # Update name/avatar if new details provided
        updated_name = profile.name or user.name
        updated_avatar = profile.avatar_url or user.avatar_url
        if updated_name != user.name or updated_avatar != user.avatar_url:
            user = await user_repo.update(
                user_id=user.id,
                name=updated_name,
                avatar_url=updated_avatar,
            )

    ws_repo = WorkspaceRepository(session)
    mem_repo = WorkspaceMembershipRepository(session)

    # If explicit target workspace provided in invite/request
    if body.workspace_id:
        target_ws = await ws_repo.get(body.workspace_id)
        if target_ws is not None:
            existing_target_mem = await mem_repo.get(user.id, body.workspace_id)
            if existing_target_mem is None:
                try:
                    await mem_repo.create(
                        user_id=user.id,
                        workspace_id=body.workspace_id,
                        role=WorkspaceRole.BUILDER,
                    )
                except IntegrityError:
                    pass

    # Ensure default workspace membership exists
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

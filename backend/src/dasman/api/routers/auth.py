from datetime import UTC, datetime, timedelta
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select, text
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from dasman.api.deps import get_current_user
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.rbac import user_role_names
from dasman.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from dasman.db.models.enums import UserStatus
from dasman.db.models.organization import Organization
from dasman.db.models.user import Identity, RefreshToken, Role, User, UserRole
from dasman.db.session import get_db_session
from dasman.schemas.auth import (
    AuthTokens,
    LoginRequest,
    LogoutRequest,
    MeResponse,
    OrganizationOut,
    RefreshRequest,
    RegisterRequest,
    UserOut,
)

router = APIRouter(prefix="/auth", tags=["auth"])

DEFAULT_ORGANIZATION_NAME = "Diabetes AI Scientist Workstation"
DEFAULT_MEMBER_ROLE = "Researcher"
FIRST_USER_ROLE = "Admin"


def _normalize_email(email: str) -> str:
    return email.strip().lower()


def _token_expires_in(settings: Settings) -> int:
    return settings.jwt_access_token_expire_minutes * 60


def _user_out(user: User, roles: set[str] | None = None) -> UserOut:
    organization = (
        OrganizationOut.model_validate(user.organization) if user.organization is not None else None
    )
    return UserOut(
        id=user.id,
        email=user.email,
        display_name=user.display_name,
        status=user.status.value,
        organization=organization,
        roles=sorted(roles if roles is not None else user_role_names(user)),
        created_at=user.created_at,
    )


async def _get_role(db: AsyncSession, name: str) -> Role:
    result = await db.execute(select(Role).where(Role.name == name))
    role = result.scalar_one_or_none()
    if role is not None:
        return role

    role = Role(name=name, description=f"{name} role")
    db.add(role)
    await db.flush()
    return role


async def _organization_for_registration(
    db: AsyncSession,
    *,
    is_first_user: bool,
    organization_name: str | None,
) -> Organization:
    if is_first_user:
        name = organization_name or DEFAULT_ORGANIZATION_NAME
        organization = Organization(name=name)
        db.add(organization)
        await db.flush()
        return organization

    result = await db.execute(select(Organization).order_by(Organization.created_at.asc()).limit(1))
    organization = result.scalar_one_or_none()
    if organization is not None:
        return organization

    organization = Organization(name=organization_name or DEFAULT_ORGANIZATION_NAME)
    db.add(organization)
    await db.flush()
    return organization


async def _create_refresh_token_record(
    db: AsyncSession,
    *,
    user_id: UUID,
    token: str,
    settings: Settings,
) -> RefreshToken:
    refresh_token = RefreshToken(
        user_id=user_id,
        token_hash=hash_token(token),
        expires_at=datetime.now(UTC) + timedelta(days=settings.jwt_refresh_token_expire_days),
    )
    db.add(refresh_token)
    await db.flush()
    return refresh_token


async def _load_user_for_auth(db: AsyncSession, user_id: UUID) -> User | None:
    result = await db.execute(
        select(User)
        .where(User.id == user_id)
        .options(
            selectinload(User.organization),
            selectinload(User.user_roles).selectinload(UserRole.role),
        )
    )
    return result.scalar_one_or_none()


def _desktop_display_name(email: str) -> str:
    local_part = email.split("@", 1)[0].strip()
    return local_part or "Desktop user"


async def _create_first_desktop_user(
    db: AsyncSession,
    *,
    email: str,
    password: str,
) -> tuple[User, str]:
    user_count = await db.scalar(select(func.count()).select_from(User))
    if user_count != 0:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    organization = await _organization_for_registration(
        db,
        is_first_user=True,
        organization_name=None,
    )
    role_name = FIRST_USER_ROLE
    role = await _get_role(db, role_name)
    user = User(
        organization_id=organization.id,
        email=email,
        password_hash=hash_password(password),
        display_name=_desktop_display_name(email),
    )
    db.add(user)
    await db.flush()
    db.add(Identity(user_id=user.id, provider="local", subject=email, metadata_json={}))
    db.add(UserRole(user_id=user.id, role_id=role.id))
    user.organization = organization
    return user, role_name


@router.post("/register", response_model=AuthTokens, status_code=status.HTTP_201_CREATED)
async def register(
    payload: RegisterRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthTokens:
    email = _normalize_email(payload.email)

    # Serialize registration so only one transaction can observe an empty users table.
    if db.get_bind().dialect.name != "sqlite":
        await db.execute(text("LOCK TABLE users IN SHARE ROW EXCLUSIVE MODE"))

    existing_result = await db.execute(select(User).where(User.email == email))
    if existing_result.scalar_one_or_none() is not None:
        await write_audit_log(
            db,
            action="auth.register",
            actor_kind="anonymous",
            metadata={"email": email, "success": False, "reason": "email_exists"},
            request=request,
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_409_CONFLICT, detail="Email already registered")

    user_count = await db.scalar(select(func.count()).select_from(User))
    is_first_user = user_count == 0
    role_name = FIRST_USER_ROLE if is_first_user else DEFAULT_MEMBER_ROLE
    organization = await _organization_for_registration(
        db,
        is_first_user=is_first_user,
        organization_name=payload.organization_name,
    )
    role = await _get_role(db, role_name)

    user = User(
        organization_id=organization.id,
        email=email,
        password_hash=hash_password(payload.password),
        display_name=payload.display_name.strip(),
    )
    db.add(user)
    await db.flush()
    db.add(Identity(user_id=user.id, provider="local", subject=email, metadata_json={}))
    db.add(UserRole(user_id=user.id, role_id=role.id))

    access_token = create_access_token(user.id, settings)
    refresh_token = create_refresh_token(user.id, settings)
    await _create_refresh_token_record(db, user_id=user.id, token=refresh_token, settings=settings)
    await write_audit_log(
        db,
        action="auth.register",
        actor_kind="user",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        metadata={"email": email, "role": role_name, "success": True},
        request=request,
    )
    await db.commit()

    user.organization = organization
    return AuthTokens(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=_token_expires_in(settings),
        user=_user_out(user, {role_name}),
    )


@router.post("/login", response_model=AuthTokens)
async def login(
    payload: LoginRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthTokens:
    email = _normalize_email(payload.email)
    result = await db.execute(
        select(User)
        .where(User.email == email)
        .options(
            selectinload(User.organization),
            selectinload(User.user_roles).selectinload(UserRole.role),
        )
    )
    user = result.scalar_one_or_none()
    created_role_name: str | None = None

    if user is None and settings.app_env.lower() == "desktop":
        user, created_role_name = await _create_first_desktop_user(
            db,
            email=email,
            password=payload.password,
        )

    if (
        user is None
        or user.status != UserStatus.ACTIVE
        or not verify_password(payload.password, user.password_hash)
    ):
        await write_audit_log(
            db,
            action="auth.login.failure",
            actor_kind="anonymous",
            metadata={"email": email, "reason": "invalid_credentials"},
            request=request,
        )
        await db.commit()
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid credentials")

    access_token = create_access_token(user.id, settings)
    refresh_token = create_refresh_token(user.id, settings)
    await _create_refresh_token_record(db, user_id=user.id, token=refresh_token, settings=settings)
    await write_audit_log(
        db,
        action="auth.login.success",
        actor_kind="user",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        metadata={"email": email, "created_first_desktop_user": created_role_name is not None},
        request=request,
    )
    await db.commit()

    return AuthTokens(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=_token_expires_in(settings),
        user=_user_out(user, {created_role_name} if created_role_name else None),
    )


@router.post("/refresh", response_model=AuthTokens)
async def refresh(
    payload: RefreshRequest,
    request: Request,
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> AuthTokens:
    try:
        claims = decode_token(payload.refresh_token, settings)
        if claims.get("type") != "refresh":
            raise ValueError("Invalid token type")
        user_id = UUID(str(claims["sub"]))
    except (KeyError, ValueError):
        await write_audit_log(
            db,
            action="auth.refresh",
            actor_kind="anonymous",
            metadata={"success": False, "reason": "invalid_token"},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    token_hash = hash_token(payload.refresh_token)
    token_result = await db.execute(
        select(RefreshToken).where(
            RefreshToken.user_id == user_id,
            RefreshToken.token_hash == token_hash,
            RefreshToken.revoked_at.is_(None),
            RefreshToken.expires_at > datetime.now(UTC),
        )
    )
    token_record = token_result.scalar_one_or_none()
    user = await _load_user_for_auth(db, user_id)
    if token_record is None or user is None or user.status != UserStatus.ACTIVE:
        await write_audit_log(
            db,
            action="auth.refresh",
            actor_kind="anonymous",
            actor_user_id=user_id if user is not None else None,
            metadata={"success": False, "reason": "token_not_found_or_revoked"},
            request=request,
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid refresh token"
        )

    token_record.revoked_at = datetime.now(UTC)
    access_token = create_access_token(user.id, settings)
    refresh_token = create_refresh_token(user.id, settings)
    await _create_refresh_token_record(db, user_id=user.id, token=refresh_token, settings=settings)
    await write_audit_log(
        db,
        action="auth.refresh",
        actor_kind="user",
        actor_user_id=user.id,
        entity_type="user",
        entity_id=user.id,
        metadata={"success": True},
        request=request,
    )
    await db.commit()

    return AuthTokens(
        access_token=access_token,
        refresh_token=refresh_token,
        expires_in=_token_expires_in(settings),
        user=_user_out(user),
    )


@router.post("/logout")
async def logout(
    payload: LogoutRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    if payload.refresh_token:
        token_hash = hash_token(payload.refresh_token)
        token_result = await db.execute(
            select(RefreshToken).where(
                RefreshToken.user_id == current_user.id,
                RefreshToken.token_hash == token_hash,
                RefreshToken.revoked_at.is_(None),
            )
        )
        token_record = token_result.scalar_one_or_none()
        if token_record is not None:
            token_record.revoked_at = datetime.now(UTC)

    await write_audit_log(
        db,
        action="auth.logout",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="user",
        entity_id=current_user.id,
        metadata={},
        request=request,
    )
    await db.commit()
    return {"status": "ok"}


@router.get("/me", response_model=MeResponse)
async def me(current_user: User = Depends(get_current_user)) -> MeResponse:
    return MeResponse(user=_user_out(current_user))

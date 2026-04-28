from collections.abc import Callable
from uuid import UUID

from fastapi import Depends, HTTPException, status
from fastapi.security import OAuth2PasswordBearer
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import selectinload

from dasman.core.rbac import ensure_user_has_role
from dasman.core.security import decode_token
from dasman.db.models.enums import UserStatus
from dasman.db.models.user import User, UserRole
from dasman.db.session import get_db_session

oauth2_scheme = OAuth2PasswordBearer(tokenUrl="/api/auth/login")


async def get_current_user(
    token: str = Depends(oauth2_scheme),
    db: AsyncSession = Depends(get_db_session),
) -> User:
    credentials_error = HTTPException(
        status_code=status.HTTP_401_UNAUTHORIZED,
        detail="Invalid authentication credentials",
        headers={"WWW-Authenticate": "Bearer"},
    )

    try:
        payload = decode_token(token)
        if payload.get("type") != "access":
            raise ValueError("Invalid token type")
        user_id = UUID(str(payload["sub"]))
    except (KeyError, ValueError):
        raise credentials_error from None

    result = await db.execute(
        select(User)
        .where(User.id == user_id)
        .options(
            selectinload(User.organization),
            selectinload(User.user_roles).selectinload(UserRole.role),
        )
    )
    user = result.scalar_one_or_none()
    if user is None or user.status != UserStatus.ACTIVE:
        raise credentials_error

    return user


def require_roles(*allowed_roles: str) -> Callable:
    async def dependency(current_user: User = Depends(get_current_user)) -> User:
        ensure_user_has_role(current_user, allowed_roles)
        return current_user

    return dependency

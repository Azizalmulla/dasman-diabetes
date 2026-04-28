from collections.abc import Iterable

from fastapi import HTTPException, status

from dasman.db.models.user import User


def user_role_names(user: User) -> set[str]:
    return {user_role.role.name for user_role in user.user_roles if user_role.role is not None}


def ensure_user_has_role(user: User, allowed_roles: Iterable[str]) -> None:
    allowed = set(allowed_roles)
    if not user_role_names(user).intersection(allowed):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions",
        )

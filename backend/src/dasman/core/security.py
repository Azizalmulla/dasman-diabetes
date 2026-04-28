import hashlib
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from argon2 import PasswordHasher
from argon2.exceptions import InvalidHashError, VerificationError, VerifyMismatchError
from jose import JWTError, jwt

from dasman.config import Settings, get_settings

password_hasher = PasswordHasher()


def hash_password(password: str) -> str:
    return password_hasher.hash(password)


def verify_password(password: str, password_hash: str | None) -> bool:
    if not password_hash:
        return False

    try:
        return password_hasher.verify(password_hash, password)
    except (InvalidHashError, VerificationError, VerifyMismatchError):
        return False


def hash_token(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def _create_token(
    *,
    subject: str,
    token_type: str,
    expires_delta: timedelta,
    settings: Settings | None = None,
    extra_claims: dict[str, Any] | None = None,
) -> str:
    resolved_settings = settings or get_settings()
    now = datetime.now(UTC)
    payload: dict[str, Any] = {
        "sub": subject,
        "type": token_type,
        "iat": now,
        "exp": now + expires_delta,
    }
    if extra_claims:
        payload.update(extra_claims)

    return jwt.encode(
        payload,
        resolved_settings.jwt_secret_key,
        algorithm=resolved_settings.jwt_algorithm,
    )


def create_access_token(user_id: uuid.UUID, settings: Settings | None = None) -> str:
    resolved_settings = settings or get_settings()
    return _create_token(
        subject=str(user_id),
        token_type="access",
        expires_delta=timedelta(minutes=resolved_settings.jwt_access_token_expire_minutes),
        settings=resolved_settings,
    )


def create_refresh_token(user_id: uuid.UUID, settings: Settings | None = None) -> str:
    resolved_settings = settings or get_settings()
    return _create_token(
        subject=str(user_id),
        token_type="refresh",
        expires_delta=timedelta(days=resolved_settings.jwt_refresh_token_expire_days),
        settings=resolved_settings,
        extra_claims={"jti": str(uuid.uuid4())},
    )


def decode_token(token: str, settings: Settings | None = None) -> dict[str, Any]:
    resolved_settings = settings or get_settings()
    try:
        return jwt.decode(
            token,
            resolved_settings.jwt_secret_key,
            algorithms=[resolved_settings.jwt_algorithm],
        )
    except JWTError as exc:
        raise ValueError("Invalid token") from exc

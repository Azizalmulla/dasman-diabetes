from uuid import uuid4

import pytest

from dasman.config import Settings
from dasman.core.security import (
    create_access_token,
    create_refresh_token,
    decode_token,
    hash_password,
    hash_token,
    verify_password,
)
from dasman.main import create_app


def test_password_hash_and_verify() -> None:
    password_hash = hash_password("a-strong-password")

    assert password_hash != "a-strong-password"
    assert verify_password("a-strong-password", password_hash)
    assert not verify_password("wrong-password", password_hash)


def test_access_and_refresh_tokens_have_expected_types() -> None:
    user_id = uuid4()

    access_token = create_access_token(user_id)
    refresh_token = create_refresh_token(user_id)

    assert decode_token(access_token)["type"] == "access"
    assert decode_token(refresh_token)["type"] == "refresh"
    assert decode_token(access_token)["sub"] == str(user_id)


def test_hash_token_is_stable_and_not_plaintext() -> None:
    token = "sample-token"

    assert hash_token(token) == hash_token(token)
    assert hash_token(token) != token


def test_decode_token_rejects_invalid_tokens() -> None:
    with pytest.raises(ValueError):
        decode_token("not-a-jwt")


def test_production_rejects_default_jwt_secret() -> None:
    settings = Settings(app_env="production", jwt_secret_key="change-me-in-production")

    with pytest.raises(RuntimeError):
        create_app(settings)


def test_production_rejects_wildcard_cors() -> None:
    settings = Settings(app_env="production", jwt_secret_key="x" * 64, cors_origins="*")

    with pytest.raises(RuntimeError, match="CORS_ORIGINS"):
        create_app(settings)


def test_runtime_validation_requires_database_and_storage_config() -> None:
    settings = Settings(database_url="", local_storage_root="")

    with pytest.raises(RuntimeError, match="DATABASE_URL"):
        create_app(settings)


def test_runtime_validation_rejects_invalid_payload_limits() -> None:
    settings = Settings(max_agent_prompt_chars=0)

    with pytest.raises(RuntimeError, match="MAX_AGENT_PROMPT_CHARS"):
        create_app(settings)


def test_production_accepts_strong_jwt_secret() -> None:
    settings = Settings(app_env="production", jwt_secret_key="x" * 64)

    app = create_app(settings)

    assert app.title == settings.project_name

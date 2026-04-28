import os
from collections.abc import AsyncIterator
from datetime import UTC, datetime, timedelta

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from dasman.api.routers.auth import DEFAULT_MEMBER_ROLE, FIRST_USER_ROLE
from dasman.config import Settings
from dasman.core.security import hash_token
from dasman.db import models  # noqa: F401
from dasman.db.base import Base
from dasman.db.models.user import RefreshToken, Role
from dasman.db.session import get_db_session
from dasman.main import create_app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL to run auth integration tests against Postgres.",
)


@pytest.fixture
async def sessionmaker_fixture() -> AsyncIterator[async_sessionmaker]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    async with sessionmaker() as session:
        session.add_all(
            [
                Role(name="Admin", description="Admin role"),
                Role(name="Researcher", description="Researcher role"),
                Role(name="Clinician", description="Clinician role"),
                Role(name="Viewer", description="Viewer role"),
            ]
        )
        await session.commit()

    yield sessionmaker

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def client(sessionmaker_fixture: async_sessionmaker) -> AsyncIterator[AsyncClient]:
    settings = Settings(app_env="test", jwt_secret_key="test-secret-key-that-is-long-enough")
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as test_client:
        yield test_client


async def register_user(
    client: AsyncClient,
    *,
    email: str,
    password: str = "very-strong-password",
) -> dict:
    response = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": password,
            "display_name": email.split("@")[0],
            "organization_name": "Test Institute",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


@pytest.mark.asyncio
async def test_first_user_becomes_admin_and_second_user_researcher(client: AsyncClient) -> None:
    first = await register_user(client, email="admin@example.com")
    second = await register_user(client, email="researcher@example.com")
    third_attempt = await client.post(
        "/api/auth/register",
        json={
            "email": "third@example.com",
            "password": "very-strong-password",
            "display_name": "third",
            "role": "Admin",
        },
    )

    assert first["user"]["roles"] == [FIRST_USER_ROLE]
    assert second["user"]["roles"] == [DEFAULT_MEMBER_ROLE]
    assert third_attempt.status_code == 422


@pytest.mark.asyncio
async def test_login_success_and_failure(client: AsyncClient) -> None:
    await register_user(client, email="admin@example.com")

    success = await client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "very-strong-password"},
    )
    failure = await client.post(
        "/api/auth/login",
        json={"email": "admin@example.com", "password": "wrong-password"},
    )

    assert success.status_code == 200
    assert "access_token" in success.json()
    assert failure.status_code == 401


@pytest.mark.asyncio
async def test_refresh_rotates_token_and_reuse_fails(client: AsyncClient) -> None:
    registered = await register_user(client, email="admin@example.com")
    old_refresh = registered["refresh_token"]

    refreshed = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})

    assert refreshed.status_code == 200, refreshed.text
    new_refresh = refreshed.json()["refresh_token"]
    assert new_refresh != old_refresh

    reused = await client.post("/api/auth/refresh", json={"refresh_token": old_refresh})
    assert reused.status_code == 401


@pytest.mark.asyncio
async def test_expired_refresh_token_fails(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    registered = await register_user(client, email="admin@example.com")
    refresh_token = registered["refresh_token"]

    async with sessionmaker_fixture() as session:
        result = await session.execute(
            select(RefreshToken).where(RefreshToken.token_hash == hash_token(refresh_token))
        )
        token_record = result.scalar_one()
        token_record.expires_at = datetime.now(UTC) - timedelta(minutes=1)
        await session.commit()

    response = await client.post("/api/auth/refresh", json={"refresh_token": refresh_token})

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_logout_revokes_refresh_token(client: AsyncClient) -> None:
    registered = await register_user(client, email="admin@example.com")

    logout = await client.post(
        "/api/auth/logout",
        headers={"authorization": f"Bearer {registered['access_token']}"},
        json={"refresh_token": registered["refresh_token"]},
    )
    refresh_after_logout = await client.post(
        "/api/auth/refresh",
        json={"refresh_token": registered["refresh_token"]},
    )

    assert logout.status_code == 200
    assert refresh_after_logout.status_code == 401


@pytest.mark.asyncio
async def test_me_requires_auth(client: AsyncClient) -> None:
    anonymous = await client.get("/api/auth/me")
    registered = await register_user(client, email="admin@example.com")
    authenticated = await client.get(
        "/api/auth/me",
        headers={"authorization": f"Bearer {registered['access_token']}"},
    )

    assert anonymous.status_code == 401
    assert authenticated.status_code == 200
    assert authenticated.json()["user"]["email"] == "admin@example.com"

import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from dasman.config import Settings
from dasman.db import models  # noqa: F401
from dasman.db.base import Base
from dasman.db.models.enums import WorkspaceMemberRole
from dasman.db.models.user import Role, User, UserRole
from dasman.db.models.workspace import WorkspaceMember
from dasman.db.session import get_db_session
from dasman.main import create_app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL to run workspace integration tests against Postgres.",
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


async def register_user(client: AsyncClient, *, email: str) -> dict:
    response = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "very-strong-password",
            "display_name": email.split("@")[0],
            "organization_name": "Test Institute",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def auth_headers(auth_response: dict) -> dict[str, str]:
    return {"authorization": f"Bearer {auth_response['access_token']}"}


async def create_workspace(client: AsyncClient, auth_response: dict, *, name: str) -> dict:
    response = await client.post(
        "/api/workspaces",
        headers=auth_headers(auth_response),
        json={"name": name, "type": "research", "visibility": "private", "settings_json": {}},
    )
    assert response.status_code == 201, response.text
    return response.json()["workspace"]


@pytest.mark.asyncio
async def test_unauthenticated_user_cannot_access_workspace_routes(client: AsyncClient) -> None:
    response = await client.get("/api/workspaces")

    assert response.status_code == 401


@pytest.mark.asyncio
async def test_user_can_create_and_list_own_workspaces(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="HbA1c Variability")

    response = await client.get("/api/workspaces", headers=auth_headers(admin))

    assert response.status_code == 200
    assert [item["id"] for item in response.json()["workspaces"]] == [workspace["id"]]


@pytest.mark.asyncio
async def test_user_cannot_access_another_private_workspace(client: AsyncClient) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="Private Workspace")

    response = await client.get(f"/api/workspaces/{workspace['id']}", headers=auth_headers(other))

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_admin_can_access_organization_workspace(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    researcher = await register_user(client, email="researcher@example.com")
    workspace = await create_workspace(client, researcher, name="Researcher Workspace")

    response = await client.get(f"/api/workspaces/{workspace['id']}", headers=auth_headers(admin))

    assert response.status_code == 200
    assert response.json()["workspace"]["id"] == workspace["id"]


@pytest.mark.asyncio
async def test_viewer_cannot_create_or_update_workspace(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Admin Workspace")

    async with sessionmaker_fixture() as session:
        viewer_user = (
            await session.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        viewer_role = (
            await session.execute(select(Role).where(Role.name == "Viewer"))
        ).scalar_one()
        await session.execute(delete(UserRole).where(UserRole.user_id == viewer_user.id))
        session.add(UserRole(user_id=viewer_user.id, role_id=viewer_role.id))
        session.add(
            WorkspaceMember(
                workspace_id=UUID(workspace["id"]),
                user_id=viewer_user.id,
                role=WorkspaceMemberRole.VIEWER,
            )
        )
        await session.commit()

    create_response = await client.post(
        "/api/workspaces",
        headers=auth_headers(viewer),
        json={"name": "Viewer Workspace"},
    )
    update_response = await client.patch(
        f"/api/workspaces/{workspace['id']}",
        headers=auth_headers(viewer),
        json={"name": "Updated by Viewer"},
    )

    assert create_response.status_code == 403
    assert update_response.status_code == 403


@pytest.mark.asyncio
async def test_archived_workspace_hidden_unless_requested(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Archive Me")

    archive_response = await client.delete(
        f"/api/workspaces/{workspace['id']}",
        headers=auth_headers(admin),
    )
    active_list = await client.get("/api/workspaces", headers=auth_headers(admin))
    all_list = await client.get(
        "/api/workspaces?include_archived=true",
        headers=auth_headers(admin),
    )

    assert archive_response.status_code == 200
    assert active_list.json()["workspaces"] == []
    assert [item["id"] for item in all_list.json()["workspaces"]] == [workspace["id"]]
    assert all_list.json()["workspaces"][0]["status"] == "archived"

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
from dasman.db.models.agent import AgentStep, ToolCall
from dasman.db.models.content import Message
from dasman.db.models.enums import MessageRole, WorkspaceMemberRole
from dasman.db.models.user import Role, User, UserRole
from dasman.db.models.workspace import WorkspaceMember
from dasman.db.session import get_db_session
from dasman.main import create_app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL to run message/agent-run integration tests against Postgres.",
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
async def test_unauthorized_user_cannot_read_or_post_messages(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Messages")

    read_response = await client.get(f"/api/workspaces/{workspace['id']}/messages")
    post_response = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        json={"content_md": "hello"},
    )

    assert read_response.status_code == 401
    assert post_response.status_code == 401


@pytest.mark.asyncio
async def test_viewer_can_read_but_cannot_post_messages(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Viewer Read")

    async with sessionmaker_fixture() as session:
        viewer_user = (
            await session.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        viewer_role = (await session.execute(select(Role).where(Role.name == "Viewer"))).scalar_one()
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

    read_response = await client.get(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(viewer),
    )
    post_response = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(viewer),
        json={"content_md": "viewer write"},
    )

    assert read_response.status_code == 200
    assert post_response.status_code == 403


@pytest.mark.asyncio
async def test_authorized_user_can_create_and_read_messages(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Messages")

    created = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(admin),
        json={"content_md": "hello workspace"},
    )
    listed = await client.get(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(admin),
    )

    assert created.status_code == 200
    assert listed.status_code == 200
    assert listed.json()["messages"][0]["content_md"] == "hello workspace"


@pytest.mark.asyncio
async def test_private_workspace_messages_are_not_visible_to_other_user(client: AsyncClient) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="Private Messages")

    response = await client.get(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(other),
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_agent_run_creates_ordered_steps_stub_tool_and_final_message(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Agent Runs")

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "discovery_lab",
            "creativity_level": "balanced",
            "prompt": "stub infrastructure check",
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "router",
        "planner",
        "hypothesis",
        "critic",
        "safety",
        "final_response",
    ]
    assert agent_run["steps"][2]["tool_calls"][0]["is_stubbed"] is True

    async with sessionmaker_fixture() as session:
        steps = (
            await session.execute(
                select(AgentStep)
                .where(AgentStep.agent_run_id == UUID(agent_run["id"]))
                .order_by(AgentStep.ordinal.asc())
            )
        ).scalars()
        assert [step.ordinal for step in steps] == [1, 2, 3, 4, 5, 6]

        tool_call = (
            await session.execute(
                select(ToolCall).join(AgentStep).where(AgentStep.agent_run_id == UUID(agent_run["id"]))
            )
        ).scalar_one()
        assert tool_call.is_stubbed is True

        final_message = (
            await session.execute(
                select(Message).where(
                    Message.agent_run_id == UUID(agent_run["id"]),
                    Message.role == MessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert "Stubbed Infrastructure Run" in final_message.content_md
        assert "not a real research conclusion" in final_message.content_md

        linked_messages = (
            await session.execute(
                select(Message)
                .where(Message.agent_run_id == UUID(agent_run["id"]))
                .order_by(Message.created_at.asc())
            )
        ).scalars()
        assert [message.role for message in linked_messages] == [
            MessageRole.USER,
            MessageRole.ASSISTANT,
        ]


@pytest.mark.asyncio
async def test_sse_endpoint_requires_auth_and_workspace_access(client: AsyncClient) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="SSE")
    run_response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(owner),
        json={
            "mode": "discovery_lab",
            "creativity_level": "balanced",
            "prompt": "stream check",
        },
    )
    agent_run_id = run_response.json()["agent_run"]["id"]

    no_auth = await client.get(f"/api/agent-runs/{agent_run_id}/stream")
    no_access = await client.get(
        f"/api/agent-runs/{agent_run_id}/stream",
        headers=auth_headers(other),
    )
    with_access = await client.get(
        f"/api/agent-runs/{agent_run_id}/stream",
        headers=auth_headers(owner),
    )

    assert no_auth.status_code == 401
    assert no_access.status_code == 404
    assert with_access.status_code == 200
    assert "run.started" in with_access.text
    assert "step.started" in with_access.text
    assert "tool.called" in with_access.text
    assert "step.completed" in with_access.text
    assert "run.completed" in with_access.text

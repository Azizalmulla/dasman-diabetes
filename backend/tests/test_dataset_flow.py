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
from dasman.db.models.audit import AuditLog
from dasman.db.models.content import Dataset
from dasman.db.models.enums import WorkspaceMemberRole
from dasman.db.models.user import Role, User, UserRole
from dasman.db.models.workspace import WorkspaceMember
from dasman.db.session import get_db_session
from dasman.main import create_app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL to run dataset integration tests against Postgres.",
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
async def client(sessionmaker_fixture: async_sessionmaker, tmp_path) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        app_env="test",
        jwt_secret_key="test-secret-key-that-is-long-enough",
        local_storage_root=str(tmp_path),
        dataset_max_upload_bytes=1024,
    )
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session

    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://testserver") as test_client:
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
        json={"name": name, "type": "dataset", "visibility": "private", "settings_json": {}},
    )
    assert response.status_code == 201, response.text
    return response.json()["workspace"]


async def upload_csv(client: AsyncClient, auth_response: dict, workspace_id: str) -> dict:
    response = await client.post(
        f"/api/workspaces/{workspace_id}/datasets/upload",
        headers=auth_headers(auth_response),
        files={"upload": ("diabetes.csv", b"age,hba1c,group\n40,7.2,A\n50,,B\n60,9.1,A\n", "text/csv")},
    )
    assert response.status_code == 201, response.text
    return response.json()["dataset"]


@pytest.mark.asyncio
async def test_dataset_upload_profile_and_audit_events(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Dataset Upload")

    dataset = await upload_csv(client, admin, workspace["id"])
    assert dataset["status"] == "uploaded"
    assert dataset["file"]["filename"] == "diabetes.csv"

    profile_response = await client.post(
        f"/api/datasets/{dataset['id']}/profile",
        headers=auth_headers(admin),
    )
    assert profile_response.status_code == 200, profile_response.text
    profile_payload = profile_response.json()
    assert profile_payload["status"] == "profiled"
    profile = profile_payload["profile"]
    assert profile["row_count"] == 3
    assert profile["column_count"] == 3
    assert profile["columns"][1]["name"] == "hba1c"
    assert "missing_count" in profile["columns"][1]

    async with sessionmaker_fixture() as session:
        persisted_dataset = await session.get(Dataset, UUID(dataset["id"]))
        assert persisted_dataset is not None
        assert persisted_dataset.status.value == "profiled"
        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(dataset["id"]))
        )
        actions = list(audit_result.scalars())
        assert "dataset.upload" in actions
        assert "dataset.profile.start" in actions
        assert "dataset.profile.complete" in actions


@pytest.mark.asyncio
async def test_dataset_upload_requires_access_and_viewer_cannot_upload(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    other = await register_user(client, email="other@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Dataset Access")

    no_access = await client.post(
        f"/api/workspaces/{workspace['id']}/datasets/upload",
        headers=auth_headers(other),
        files={"upload": ("diabetes.csv", b"age\n40\n", "text/csv")},
    )
    assert no_access.status_code == 403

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

    viewer_response = await client.post(
        f"/api/workspaces/{workspace['id']}/datasets/upload",
        headers=auth_headers(viewer),
        files={"upload": ("diabetes.csv", b"age\n40\n", "text/csv")},
    )
    assert viewer_response.status_code == 403

    dataset = await upload_csv(client, admin, workspace["id"])
    profile_response = await client.post(
        f"/api/datasets/{dataset['id']}/profile",
        headers=auth_headers(viewer),
    )
    assert profile_response.status_code == 403


@pytest.mark.asyncio
async def test_dataset_upload_validates_file_type_and_size(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Dataset Validation")

    invalid_type = await client.post(
        f"/api/workspaces/{workspace['id']}/datasets/upload",
        headers=auth_headers(admin),
        files={"upload": ("notes.txt", b"not,csv\n", "text/plain")},
    )
    too_large = await client.post(
        f"/api/workspaces/{workspace['id']}/datasets/upload",
        headers=auth_headers(admin),
        files={"upload": ("big.csv", b"a\n" + (b"1\n" * 2000), "text/csv")},
    )

    assert invalid_type.status_code == 400
    assert too_large.status_code == 413


def test_excel_profile_warns_that_formulas_are_not_executed(tmp_path) -> None:
    from dasman.datasets.profiler import profile_dataset_file

    workbook_path = tmp_path / "formula.xlsx"
    workbook_path.write_bytes(b"not a real workbook")
    profile = profile_dataset_file(workbook_path)

    assert any("formulas/macros are not executed" in warning for warning in profile["warnings"])


@pytest.mark.asyncio
async def test_dataset_profile_requires_workspace_access(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, admin, name="Dataset Profile Access")
    dataset = await upload_csv(client, admin, workspace["id"])

    response = await client.get(
        f"/api/datasets/{dataset['id']}/profile",
        headers=auth_headers(other),
    )

    assert response.status_code == 404

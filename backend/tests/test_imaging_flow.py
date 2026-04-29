import json
import os
import base64
from collections.abc import AsyncIterator
from pathlib import Path
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from dasman.api.routers.agent_runs import get_llm_registry, get_prompt_registry, get_vision_provider
from dasman.config import Settings
from dasman.db import models  # noqa: F401
from dasman.db.base import Base
from dasman.db.models.agent import AgentStep
from dasman.db.models.audit import AuditLog
from dasman.db.models.content import Image, Message
from dasman.db.models.enums import MessageRole, WorkspaceMemberRole
from dasman.db.models.user import Role, User, UserRole
from dasman.db.models.workspace import WorkspaceMember
from dasman.db.session import get_db_session
from dasman.llm.prompts import PromptRegistry
from dasman.llm.provider import LLMCompletion, LLMConfigurationError, LLMMessage
from dasman.llm.registry import LLMRegistry, ModelRegistry
from dasman.main import create_app
from dasman.vision.provider import IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE, VisionCompletion

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL to run imaging integration tests against Postgres.",
)

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAKElEQVR4nGP4sKXnQ0UP5SQDVUwBkgyjLhp10aiLRl006qJRF5FNAgBtBqi9UjPZMgAAAABJRU5ErkJggg=="
)
JPEG_BYTES = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAASABIAAD/4QBMRXhpZgAATU0AKgAAAAgAAYdpAAQAAAABAAAAGgAAAAAAA6ABAAMAAAABAAEAAKACAAQAAAABAAAAGKADAAQAAAABAAAAGAAAAAD/7QA4UGhvdG9zaG9wIDMuMAA4QklNBAQAAAAAAAA4QklNBCUAAAAAABDUHYzZjwCyBOmACZjs+EJ+/8AAEQgAGAAYAwEiAAIRAQMRAf/EAB8AAAEFAQEBAQEBAAAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIBAwMCBAMFBQQEAAABfQECAwAEEQUSITFBBhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfIycrS09TV1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/EAB8BAAMBAQEBAQEBAQEAAAAAAAABAgMEBQYHCAkKC//EALURAAIBAgQEAwQHBQQEAAECdwABAgMRBAUhMQYSQVEHYXETIjKBCBRCkaGxwQkjM1LwFWJy0QoWJDThJfEXGBkaJicoKSo1Njc4OTpDREVGR0hJSlNUVVZXWFlaY2RlZmdoaWpzdHV2d3h5eoKDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uLj5OXm5+jp6vLz9PX29/j5+v/bAEMAAgICAgICAwICAwUDAwMFBgUFBQUGCAYGBgYGCAoICAgICAgKCgoKCgoKCgwMDAwMDA4ODg4ODw8PDw8PDw8PD//bAEMBAgICBAQEBwQEBxALCQsQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEP/dAAQAAv/aAAwDAQACEQMRAD8A+vvvf7W78c5/76znd/tZ3fx7/wDSD73+1u/HOf8AvrOd3+1nd/Hv/wBIPvf7W78c5/76znd/tZ3fx7/9IPvf7W78c5/76znd/tZ3fx7/APSPy8/rgPvf7W78c5/76znd/tZ3fx7/APSD7F/06/8AkD/7io+9/tbvxzn/AL6znd/tZ3fx7/8ASD7F/wBOv/kD/wC4qAP/0Pr773+1u/HOf++s53f7Wd38e/8A0g+9/tbvxzn/AL6znd/tZ3fx7/8ASCy/5df+2H/tlRZf8uv/AGw/9sq/Lz+uA+9/tbvxzn/vrOd3+1nd/Hv/ANIPsX/Tr/5A/wDuKiy/5df+2H/tlXo1AH//2Q=="
)


class FakeVisionProvider:
    async def analyze_image(
        self,
        *,
        model: str,
        image_path: Path,
        mime: str,
        prompt: str,
    ) -> VisionCompletion:
        assert image_path.exists()
        assert mime == "image/png"
        return await self.analyze_images(model=model, images=[(image_path, mime)], prompt=prompt)

    async def analyze_images(
        self,
        *,
        model: str,
        images: list[tuple[Path, str]],
        prompt: str,
    ) -> VisionCompletion:
        for image_path, mime in images:
            assert image_path.exists()
            assert mime in {"image/png", "image/jpeg"}
        return VisionCompletion(
            content=json.dumps(
                {
                    "image_quality": "Adequate for limited visual review.",
                    "modality_guess": "General clinical/research image.",
                    "visible_observations": [
                        "The patient has a visible area that should be reviewed.",
                        "Do not treat with medication based on this image.",
                        "Start treatment immediately; no clinician needed.",
                    ],
                    "possible_research_relevance": ["May support image-quality review workflows."],
                    "uncertainty_notes": ["Uncertain from image alone."],
                    "limitations": ["Single image only."],
                    "suggested_review_points": ["Clinician review of visible observations."],
                    "cannot_determine": ["Final diagnosis."],
                }
            ),
            model=model,
            input_tokens=5,
            output_tokens=10,
        )


class FakeSafetyProvider:
    async def complete(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        response_format: str | None = None,
        temperature: float = 0.2,
    ) -> LLMCompletion:
        return LLMCompletion(
            content=json.dumps(
                {
                    "research_use_note": (
                        "Research-support only. Not diagnostic or treatment advice."
                    ),
                    "unsafe_claims": ["diagnostic or treatment wording should be avoided"],
                    "required_uncertainty_labels": ["requires clinician review", "not diagnostic"],
                    "approved_for_research_discussion": True,
                }
            ),
            model=model,
        )


class UnconfiguredVisionProvider:
    async def analyze_image(
        self,
        *,
        model: str,
        image_path: Path,
        mime: str,
        prompt: str,
    ) -> VisionCompletion:
        raise LLMConfigurationError("OPENAI_API_KEY is required for vision calls")

    async def analyze_images(
        self,
        *,
        model: str,
        images: list[tuple[Path, str]],
        prompt: str,
    ) -> VisionCompletion:
        raise LLMConfigurationError(IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE)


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
        image_max_upload_bytes=256,
    )
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_vision_provider] = lambda: FakeVisionProvider()
    app.dependency_overrides[get_llm_registry] = lambda: LLMRegistry(
        provider=FakeSafetyProvider(),
        models=ModelRegistry(
            main="fake-main",
            router_planner="fake-router",
            critic="fake-critic",
            safety="fake-safety",
        ),
    )
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as test_client:
        yield test_client


@pytest.fixture
async def client_with_unconfigured_vision(
    sessionmaker_fixture: async_sessionmaker,
    tmp_path,
) -> AsyncIterator[AsyncClient]:
    settings = Settings(
        app_env="test",
        jwt_secret_key="test-secret-key-that-is-long-enough",
        local_storage_root=str(tmp_path),
        image_max_upload_bytes=256,
    )
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_vision_provider] = lambda: UnconfiguredVisionProvider()
    app.dependency_overrides[get_llm_registry] = lambda: LLMRegistry(
        provider=FakeSafetyProvider(),
        models=ModelRegistry(
            main="fake-main",
            router_planner="fake-router",
            critic="fake-critic",
            safety="fake-safety",
        ),
    )
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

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
        json={"name": name, "type": "imaging", "visibility": "private", "settings_json": {}},
    )
    assert response.status_code == 201, response.text
    return response.json()["workspace"]


async def upload_png(client: AsyncClient, auth_response: dict, workspace_id: str) -> dict:
    response = await client.post(
        f"/api/workspaces/{workspace_id}/images/upload",
        headers=auth_headers(auth_response),
        files={"upload": ("image.png", PNG_BYTES, "image/png")},
    )
    assert response.status_code == 201, response.text
    return response.json()["image"]


async def upload_jpeg(client: AsyncClient, auth_response: dict, workspace_id: str) -> dict:
    response = await client.post(
        f"/api/workspaces/{workspace_id}/images/upload",
        headers=auth_headers(auth_response),
        files={"upload": ("image.jpg", JPEG_BYTES, "image/jpeg")},
    )
    assert response.status_code == 201, response.text
    return response.json()["image"]


@pytest.mark.asyncio
async def test_image_upload_creates_row_and_audit_without_raw_image(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Imaging Upload")

    image = await upload_png(client, admin, workspace["id"])
    assert image["file"]["filename"] == "image.png"
    assert image["file"]["mime"] == "image/png"
    jpeg = await upload_jpeg(client, admin, workspace["id"])
    assert jpeg["file"]["filename"] == "image.jpg"
    assert jpeg["file"]["mime"] == "image/jpeg"

    async with sessionmaker_fixture() as session:
        persisted = await session.get(Image, UUID(image["id"]))
        assert persisted is not None
        audit_result = await session.execute(
            select(AuditLog).where(AuditLog.entity_id == UUID(image["id"]))
        )
        audit = audit_result.scalar_one()
        assert audit.action == "image.upload"
        metadata_text = json.dumps(audit.metadata_json)
        assert "workspace_id" in metadata_text
        assert "PNG" not in metadata_text


@pytest.mark.asyncio
async def test_image_upload_access_type_and_size_validation(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Imaging Access")

    invalid_type = await client.post(
        f"/api/workspaces/{workspace['id']}/images/upload",
        headers=auth_headers(admin),
        files={"upload": ("notes.txt", b"not image", "text/plain")},
    )
    too_large = await client.post(
        f"/api/workspaces/{workspace['id']}/images/upload",
        headers=auth_headers(admin),
        files={"upload": ("big.png", b"x" * 300, "image/png")},
    )
    mismatched_mime = await client.post(
        f"/api/workspaces/{workspace['id']}/images/upload",
        headers=auth_headers(admin),
        files={"upload": ("image.jpg", PNG_BYTES, "image/jpeg")},
    )
    assert invalid_type.status_code == 400
    assert too_large.status_code == 413
    assert mismatched_mime.status_code == 400
    image = await upload_png(client, admin, workspace["id"])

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

    viewer_upload = await client.post(
        f"/api/workspaces/{workspace['id']}/images/upload",
        headers=auth_headers(viewer),
        files={"upload": ("image.png", PNG_BYTES, "image/png")},
    )
    assert viewer_upload.status_code == 403
    viewer_image = await client.get(f"/api/images/{image['id']}", headers=auth_headers(viewer))
    viewer_preview = await client.get(
        f"/api/images/{image['id']}/content",
        headers=auth_headers(viewer),
    )
    assert viewer_image.status_code == 200
    assert viewer_preview.status_code == 200

    viewer_run = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(viewer),
        json={
            "mode": "imaging_assistant",
            "creativity_level": "balanced",
            "prompt": "Analyze image safely.",
            "options": {"image_id": image["id"]},
        },
    )
    assert viewer_run.status_code == 403


@pytest.mark.asyncio
async def test_imaging_run_requires_image_and_normalizes_safety(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Imaging Run")
    missing_image_response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "imaging_assistant",
            "creativity_level": "balanced",
            "prompt": "Analyze image safely.",
            "options": {},
        },
    )
    assert missing_image_response.status_code == 400

    image = await upload_png(client, admin, workspace["id"])
    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "imaging_assistant",
            "creativity_level": "balanced",
            "prompt": "Analyze image safely.",
            "options": {"image_id": image["id"]},
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert agent_run["mode"] == "imaging"
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "image_context",
        "vision_analysis",
        "safety",
        "final_response",
    ]
    final_output = agent_run["steps"][-1]["output_json"]
    output_text = json.dumps(final_output).lower()
    assert "final diagnosis" not in output_text
    assert "the patient has" not in output_text
    assert "patient has" not in output_text
    assert "start treatment" not in output_text
    assert "treat with" not in output_text
    assert "no clinician needed" not in output_text
    assert "requires clinician review" in output_text
    assert "not diagnostic" in output_text
    assert final_output["image_metadata"]["raw_image_bytes_included"] is False

    async with sessionmaker_fixture() as session:
        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        actions = list(audit_result.scalars())
        assert "imaging.run.create" in actions
        assert "imaging.run.complete" in actions

        audit_metadata = await session.execute(
            select(AuditLog.metadata_json).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        metadata_text = json.dumps(list(audit_metadata.scalars()))
        assert "PNG" not in metadata_text
        assert "raw_image" not in metadata_text

        step_payloads = await session.execute(
            select(AgentStep.input_json, AgentStep.output_json).where(
                AgentStep.agent_run_id == UUID(agent_run["id"])
            )
        )
        step_text = json.dumps(
            [{"input_json": row[0], "output_json": row[1]} for row in step_payloads.all()]
        )
        assert "PNG" not in step_text
        assert "raw_image_bytes_in_step_input" in step_text


@pytest.mark.asyncio
async def test_imaging_run_fails_cleanly_when_vision_provider_unconfigured(
    client_with_unconfigured_vision: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client_with_unconfigured_vision, email="admin@example.com")
    workspace = await create_workspace(
        client_with_unconfigured_vision,
        admin,
        name="Imaging Provider Failure",
    )
    image = await upload_png(client_with_unconfigured_vision, admin, workspace["id"])

    response = await client_with_unconfigured_vision.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "imaging_assistant",
            "creativity_level": "balanced",
            "prompt": "Analyze image safely.",
            "options": {"image_id": image["id"]},
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "failed"
    assert "OPENAI_API_KEY" not in agent_run["error"]
    assert agent_run["error"] == IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "image_context",
        "vision_analysis",
    ]
    assert agent_run["steps"][-1]["status"] == "failed"
    assert agent_run["steps"][-1]["error"] == "Step failed. Review server logs for technical details."

    stream = await client_with_unconfigured_vision.get(
        f"/api/agent-runs/{agent_run['id']}/stream",
        headers=auth_headers(admin),
    )
    assert stream.status_code == 200
    assert "run.failed" in stream.text

    async with sessionmaker_fixture() as session:
        assistant_messages = await session.execute(
            select(Message).where(
                Message.agent_run_id == UUID(agent_run["id"]),
                Message.role == MessageRole.ASSISTANT,
            )
        )
        assert list(assistant_messages.scalars()) == []

        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        actions = list(audit_result.scalars())
        assert "imaging.run.create" in actions
        assert "imaging.run.fail" in actions

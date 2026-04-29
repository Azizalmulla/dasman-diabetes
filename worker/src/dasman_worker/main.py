import logging
from uuid import UUID

from urllib.parse import urlparse

import pandas as pd
from arq.connections import RedisSettings
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import select

from dasman.api.routers.agent_runs import (
    _audit_prefix_for_mode,
    _execute_agent_run_background,
    get_evidence_toolset,
    get_llm_registry,
    get_prompt_registry,
    get_vision_provider,
)
from dasman.config import get_settings
from dasman.db.models.agent import AgentRun
from dasman.db.models.content import Message
from dasman.db.models.enums import MessageRole, RunStatus
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import AsyncSessionLocal
from dasman.schemas.agent_run import AgentRunCreateRequest

logger = logging.getLogger("dasman.worker")


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=".env", env_file_encoding="utf-8", extra="ignore")

    redis_url: str = "redis://localhost:6379/0"


def redis_settings_from_url(redis_url: str) -> RedisSettings:
    parsed = urlparse(redis_url)
    database = int(parsed.path.lstrip("/") or "0")
    return RedisSettings(
        host=parsed.hostname or "localhost",
        port=parsed.port or 6379,
        database=database,
        password=parsed.password,
    )


async def health_check(ctx: dict) -> str:
    return "ok"


async def profile_dataset(ctx: dict, path: str) -> dict:
    """ARQ-compatible dataset profiling task for Phase 3A queue integration."""
    dataframe = pd.read_csv(path) if path.lower().endswith(".csv") else pd.read_excel(path)
    return {
        "row_count": int(len(dataframe)),
        "column_count": int(len(dataframe.columns)),
        "column_names": [str(column) for column in dataframe.columns],
        "missing_values": {
            str(column): int(dataframe[column].isna().sum()) for column in dataframe.columns
        },
    }


async def run_agent_workflow(ctx: dict, agent_run_id: str) -> dict:
    del ctx
    settings = get_settings()
    run_uuid = UUID(agent_run_id)
    async with AsyncSessionLocal() as db:
        agent_run = await db.get(AgentRun, run_uuid)
        if agent_run is None:
            logger.warning("agent_run_missing", extra={"agent_run_id": agent_run_id})
            return {"status": "missing"}
        if agent_run.status not in {RunStatus.QUEUED, RunStatus.RUNNING}:
            return {"status": agent_run.status.value}

        workspace = await db.get(Workspace, agent_run.workspace_id)
        user = await db.get(User, agent_run.started_by) if agent_run.started_by else None
        if workspace is None or user is None:
            agent_run.status = RunStatus.FAILED
            agent_run.error = "Run failed. Please review server logs or try again."
            await db.commit()
            return {"status": "failed"}

        input_json = agent_run.input_json or {}
        payload = AgentRunCreateRequest(
            mode=agent_run.mode,
            creativity_level=agent_run.creativity_level,
            prompt=str(input_json.get("resolved_prompt") or input_json.get("prompt") or ""),
            options=dict(input_json.get("execution_options") or {}),
        )
        original_user_prompt = str(input_json.get("original_user_prompt") or payload.prompt)
        resolved_prompt = str(input_json.get("resolved_prompt") or payload.prompt)
        run_prompt = str(input_json.get("prompt") or payload.prompt)

        await _execute_agent_run_background(
            db=db,
            workspace=workspace,
            current_user=user,
            agent_run=agent_run,
            payload=payload,
            settings=settings,
            llm_registry=get_llm_registry(settings),
            prompt_registry=get_prompt_registry(settings),
            evidence_toolset=get_evidence_toolset(settings),
            vision_provider=get_vision_provider(settings),
            run_prompt=run_prompt,
            original_user_prompt=original_user_prompt,
            resolved_prompt=resolved_prompt,
            workflow=agent_run.mode.value,
            workflow_audit_prefix=_audit_prefix_for_mode(agent_run.mode),
        )
        await db.refresh(agent_run)
        assistant_message = await db.scalar(
            select(Message)
            .where(Message.agent_run_id == agent_run.id)
            .where(Message.role == MessageRole.ASSISTANT)
            .limit(1)
        )
        return {
            "status": agent_run.status.value,
            "agent_run_id": agent_run_id,
            "assistant_message_created": assistant_message is not None,
        }


class WorkerSettings:
    redis_settings = redis_settings_from_url(Settings().redis_url)
    functions = [health_check, profile_dataset, run_agent_workflow]
    job_timeout = 1800

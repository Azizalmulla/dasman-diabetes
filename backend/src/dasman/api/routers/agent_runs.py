import asyncio
import json
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace, ensure_can_read_workspace
from dasman.db.models.agent import AgentRun, AgentStep, ToolCall
from dasman.db.models.content import Message
from dasman.db.models.enums import MessageRole, RunStatus, StepStatus
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.schemas.agent_run import (
    AgentRunCreateRequest,
    AgentRunOut,
    AgentRunResponse,
    AgentStepOut,
    ToolCallOut,
)

router = APIRouter(tags=["agent-runs"])

STUB_FINAL_RESPONSE = """## Stubbed Infrastructure Run

This is a deterministic Phase 1C infrastructure run. It did not call GPT, real external tools,
scientific databases, RAG, or real agent logic.

The persisted trace demonstrates the future run shape only: router, planner, hypothesis, critic,
safety, and final response.

This is not a real research conclusion.
"""


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


async def _get_agent_run_or_404(db: AsyncSession, agent_run_id: UUID) -> AgentRun:
    agent_run = await db.get(AgentRun, agent_run_id)
    if agent_run is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Agent run not found")
    return agent_run


def _tool_call_out(tool_call: ToolCall) -> ToolCallOut:
    return ToolCallOut(
        id=tool_call.id,
        agent_step_id=tool_call.agent_step_id,
        tool_name=tool_call.tool_name,
        is_stubbed=tool_call.is_stubbed,
        input_json=tool_call.input_json,
        output_json=tool_call.output_json,
        latency_ms=tool_call.latency_ms,
        estimated_cost=tool_call.estimated_cost,
        error=tool_call.error,
        created_at=tool_call.created_at,
    )


async def _agent_run_out(db: AsyncSession, agent_run: AgentRun) -> AgentRunOut:
    steps_result = await db.execute(
        select(AgentStep)
        .where(AgentStep.agent_run_id == agent_run.id)
        .order_by(AgentStep.ordinal.asc())
    )
    steps = list(steps_result.scalars())
    tool_calls_by_step: dict[UUID, list[ToolCall]] = {step.id: [] for step in steps}
    if steps:
        tool_result = await db.execute(
            select(ToolCall).where(ToolCall.agent_step_id.in_([step.id for step in steps]))
        )
        for tool_call in tool_result.scalars():
            tool_calls_by_step.setdefault(tool_call.agent_step_id, []).append(tool_call)

    return AgentRunOut(
        id=agent_run.id,
        workspace_id=agent_run.workspace_id,
        started_by=agent_run.started_by,
        mode=agent_run.mode.value,
        creativity_level=agent_run.creativity_level.value,
        input_json=agent_run.input_json,
        status=_public_run_status(agent_run.status),
        model_profile=agent_run.model_profile,
        model_used=agent_run.model_used,
        input_tokens=agent_run.input_tokens,
        output_tokens=agent_run.output_tokens,
        estimated_cost=agent_run.estimated_cost,
        started_at=agent_run.started_at,
        finished_at=agent_run.finished_at,
        error=agent_run.error,
        steps=[
            AgentStepOut(
                id=step.id,
                agent_run_id=step.agent_run_id,
                ordinal=step.ordinal,
                agent_name=step.agent_name,
                input_json=step.input_json,
                output_json=step.output_json,
                status=step.status.value,
                prompt_name=step.prompt_name,
                prompt_version=step.prompt_version,
                started_at=step.started_at,
                finished_at=step.finished_at,
                error=step.error,
                tool_calls=[_tool_call_out(tool_call) for tool_call in tool_calls_by_step[step.id]],
            )
            for step in steps
        ],
    )


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _public_run_status(status: RunStatus) -> str:
    return "completed" if status == RunStatus.SUCCEEDED else status.value


@router.post("/workspaces/{workspace_id}/agent-runs", response_model=AgentRunResponse)
async def create_agent_run(
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AgentRunResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)

    now = datetime.now(UTC)
    agent_run = AgentRun(
        workspace_id=workspace_id,
        started_by=current_user.id,
        mode=payload.mode,
        creativity_level=payload.creativity_level,
        input_json={
            "prompt": payload.prompt,
            "stubbed": True,
            "notice": "Phase 1C deterministic infrastructure run only.",
        },
        status=RunStatus.RUNNING,
        model_profile="stub",
        model_used="deterministic-stub",
        input_tokens=0,
        output_tokens=0,
        estimated_cost=Decimal("0"),
        started_at=now,
    )
    db.add(agent_run)
    await db.flush()

    # The agent-run endpoint owns this linked user message; callers should not pre-create
    # the same prompt through POST /messages before starting a run.
    user_message = Message(
        workspace_id=workspace_id,
        author_id=current_user.id,
        role=MessageRole.USER,
        content_md=payload.prompt.strip(),
        agent_run_id=agent_run.id,
    )
    db.add(user_message)
    await db.flush()

    await write_audit_log(
        db,
        action="message.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="message",
        entity_id=user_message.id,
        metadata={"workspace_id": str(workspace_id), "role": user_message.role.value},
        request=request,
    )
    await write_audit_log(
        db,
        action="agent_run.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="agent_run",
        entity_id=agent_run.id,
        metadata={"workspace_id": str(workspace_id), "mode": payload.mode.value, "stubbed": True},
        request=request,
    )

    step_specs = [
        (
            "router",
            {"classification": payload.mode.value},
            {"decision": "stubbed route selected", "stubbed": True},
        ),
        (
            "planner",
            {"goal": payload.prompt},
            {"plan": ["stub router", "stub hypothesis", "stub critic", "stub safety"], "stubbed": True},
        ),
        (
            "hypothesis",
            {"goal": payload.prompt, "creativity_level": payload.creativity_level.value},
            {
                "hypothesis": "Stubbed hypothesis placeholder for infrastructure validation only.",
                "stubbed": True,
            },
        ),
        (
            "critic",
            {"hypothesis": "stubbed hypothesis"},
            {"critique": "No scientific critique was performed. Stub trace only.", "stubbed": True},
        ),
        (
            "safety",
            {"response": "stubbed response"},
            {"review": "Research-use safety placeholder. No clinical review performed.", "stubbed": True},
        ),
        (
            "final_response",
            {"assembled_from_steps": True},
            {"content_md": STUB_FINAL_RESPONSE, "stubbed": True},
        ),
    ]

    for ordinal, (agent_name, step_input, step_output) in enumerate(step_specs, start=1):
        step_time = datetime.now(UTC)
        step = AgentStep(
            agent_run_id=agent_run.id,
            ordinal=ordinal,
            agent_name=agent_name,
            input_json=step_input,
            output_json=step_output,
            status=StepStatus.SUCCEEDED,
            prompt_name=f"stub_{agent_name}",
            prompt_version="phase-1c",
            started_at=step_time,
            finished_at=step_time,
        )
        db.add(step)
        await db.flush()

        if agent_name == "hypothesis":
            db.add(
                ToolCall(
                    agent_step_id=step.id,
                    tool_name="stub_evidence_lookup",
                    is_stubbed=True,
                    input_json={"query": payload.prompt},
                    output_json={
                        "notice": "stubbed/example evidence only; no external search was performed",
                        "items": [],
                    },
                    latency_ms=0,
                    estimated_cost=Decimal("0"),
                )
            )

    assistant_message = Message(
        workspace_id=workspace_id,
        author_id=None,
        role=MessageRole.ASSISTANT,
        content_md=STUB_FINAL_RESPONSE,
        agent_run_id=agent_run.id,
    )
    db.add(assistant_message)
    agent_run.status = RunStatus.SUCCEEDED
    agent_run.finished_at = datetime.now(UTC)
    await db.flush()

    await write_audit_log(
        db,
        action="agent_run.complete",
        actor_kind="system",
        actor_user_id=current_user.id,
        entity_type="agent_run",
        entity_id=agent_run.id,
        metadata={"workspace_id": str(workspace_id), "stubbed": True},
        request=request,
    )
    await db.commit()
    await db.refresh(agent_run)
    return AgentRunResponse(agent_run=await _agent_run_out(db, agent_run))


@router.get("/agent-runs/{agent_run_id}", response_model=AgentRunResponse)
async def get_agent_run(
    agent_run_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AgentRunResponse:
    agent_run = await _get_agent_run_or_404(db, agent_run_id)
    workspace = await _get_workspace_or_404(db, agent_run.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    return AgentRunResponse(agent_run=await _agent_run_out(db, agent_run))


@router.get("/agent-runs/{agent_run_id}/stream")
async def stream_agent_run(
    agent_run_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> StreamingResponse:
    agent_run = await _get_agent_run_or_404(db, agent_run_id)
    workspace = await _get_workspace_or_404(db, agent_run.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    agent_run_out = await _agent_run_out(db, agent_run)

    async def event_generator():
        yield _sse_event(
            "run.started",
            {"agent_run_id": agent_run_out.id, "status": agent_run_out.status},
        )
        for step in agent_run_out.steps:
            yield _sse_event(
                "step.started",
                {"agent_run_id": agent_run_out.id, "step_id": step.id, "agent_name": step.agent_name},
            )
            for tool_call in step.tool_calls:
                yield _sse_event(
                    "tool.called",
                    {
                        "agent_run_id": agent_run_out.id,
                        "step_id": step.id,
                        "tool_name": tool_call.tool_name,
                        "is_stubbed": tool_call.is_stubbed,
                    },
                )
            yield _sse_event(
                "step.completed",
                {"agent_run_id": agent_run_out.id, "step_id": step.id, "status": step.status},
            )
            await asyncio.sleep(0)

        if agent_run_out.status == RunStatus.FAILED.value:
            yield _sse_event(
                "run.failed",
                {"agent_run_id": agent_run_out.id, "error": agent_run_out.error},
            )
        else:
            yield _sse_event(
                "run.completed",
                {"agent_run_id": agent_run_out.id, "status": agent_run_out.status},
            )

    return StreamingResponse(event_generator(), media_type="text/event-stream")

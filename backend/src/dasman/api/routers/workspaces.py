from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status
from sqlalchemy import exists, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import (
    can_create_workspace,
    ensure_can_manage_workspace,
    ensure_can_read_workspace,
    is_admin,
)
from dasman.db.models.agent import AgentRun, AgentStep
from dasman.db.models.content import AnalysisJob, Dataset, File, Hypothesis, Message, Report
from dasman.db.models.enums import MessageRole, WorkspaceMemberRole, WorkspaceStatus
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace, WorkspaceMember
from dasman.db.session import get_db_session
from dasman.evidence.status import resolve_evidence_status
from dasman.memory.workspace_context import WorkspaceContextBuilder
from dasman.schemas.workspace import (
    WorkspaceCreateRequest,
    WorkspaceArtifactOut,
    WorkspaceListResponse,
    WorkspaceOverviewResponse,
    WorkspaceOut,
    WorkspaceResearchBrainResponse,
    WorkspaceRecentAnalysisJobOut,
    WorkspaceRecentDatasetOut,
    WorkspaceRecentReportOut,
    WorkspaceRecentRunOut,
    WorkspaceResponse,
    WorkspaceUpdateRequest,
)
from dasman.workflows import normalize_workflow_id, workflow_display_name

router = APIRouter(prefix="/workspaces", tags=["workspaces"])


def _workspace_out(workspace: Workspace) -> WorkspaceOut:
    return WorkspaceOut(
        id=workspace.id,
        organization_id=workspace.organization_id,
        owner_id=workspace.owner_id,
        name=workspace.name,
        type=workspace.type.value,
        status=workspace.status.value,
        visibility=workspace.visibility.value,
        settings_json=workspace.settings_json,
        created_at=workspace.created_at,
    )


def _text_excerpt(value: str, *, limit: int = 260) -> str:
    compact = " ".join(value.split())
    return compact[:limit].strip()


def _safe_error_summary(value: str | None) -> str | None:
    if not value:
        return None
    return "Run failed. Review server logs for technical details."


def _title_from_markdown(value: str, fallback: str) -> str:
    for line in value.splitlines():
        stripped = line.strip().lstrip("#").strip()
        if stripped:
            return stripped[:140]
    return fallback


def _artifact_type_for_mode(mode: str) -> str:
    return {
        "discovery": "hypothesis",
        "literature": "literature_brief",
        "novelty": "novelty_assessment",
        "experiment": "experiment_design",
        "report": "report",
        "dataset": "dataset_profile_summary",
    }.get(normalize_workflow_id(mode), normalize_workflow_id(mode))


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


@router.get("", response_model=WorkspaceListResponse)
async def list_workspaces(
    include_archived: bool = Query(default=False),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceListResponse:
    if current_user.organization_id is None:
        return WorkspaceListResponse(workspaces=[])

    query = select(Workspace)
    if is_admin(current_user):
        query = query.where(Workspace.organization_id == current_user.organization_id)
    else:
        membership_exists = exists().where(
            WorkspaceMember.workspace_id == Workspace.id,
            WorkspaceMember.user_id == current_user.id,
        )
        query = query.where(or_(Workspace.owner_id == current_user.id, membership_exists))

    if not include_archived:
        query = query.where(Workspace.status == WorkspaceStatus.ACTIVE)

    result = await db.execute(query.order_by(Workspace.created_at.desc()))
    return WorkspaceListResponse(
        workspaces=[_workspace_out(workspace) for workspace in result.scalars()]
    )


@router.post("", response_model=WorkspaceResponse, status_code=status.HTTP_201_CREATED)
async def create_workspace(
    payload: WorkspaceCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    if not can_create_workspace(current_user):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Insufficient permissions",
        )

    if current_user.organization_id is None:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="User has no organization",
        )

    workspace = Workspace(
        organization_id=current_user.organization_id,
        owner_id=current_user.id,
        name=payload.name.strip(),
        type=payload.type,
        visibility=payload.visibility,
        settings_json=payload.settings_json,
    )
    db.add(workspace)
    await db.flush()
    db.add(
        WorkspaceMember(
            workspace_id=workspace.id,
            user_id=current_user.id,
            role=WorkspaceMemberRole.OWNER,
        )
    )
    await write_audit_log(
        db,
        action="workspace.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="workspace",
        entity_id=workspace.id,
        metadata={"name": workspace.name, "type": workspace.type.value},
        request=request,
    )
    await db.commit()
    await db.refresh(workspace)
    return WorkspaceResponse(workspace=_workspace_out(workspace))


@router.get("/{workspace_id}", response_model=WorkspaceResponse)
async def get_workspace(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    return WorkspaceResponse(workspace=_workspace_out(workspace))


@router.get("/{workspace_id}/overview", response_model=WorkspaceOverviewResponse)
async def get_workspace_overview(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceOverviewResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)

    runs_result = await db.execute(
        select(AgentRun)
        .where(AgentRun.workspace_id == workspace_id)
        .order_by(AgentRun.started_at.desc())
        .limit(8)
    )
    recent_runs = list(runs_result.scalars())
    latest_step_output_by_run: dict[UUID, dict] = {}
    if recent_runs:
        steps_result = await db.execute(
            select(AgentStep)
            .where(AgentStep.agent_run_id.in_([run.id for run in recent_runs]))
            .order_by(AgentStep.agent_run_id, AgentStep.ordinal.asc())
        )
        for step in steps_result.scalars():
            if isinstance(step.output_json, dict):
                latest_step_output_by_run[step.agent_run_id] = step.output_json

    reports_result = await db.execute(
        select(Report)
        .where(Report.workspace_id == workspace_id)
        .order_by(Report.created_at.desc())
        .limit(6)
    )
    recent_reports = list(reports_result.scalars())

    datasets_result = await db.execute(
        select(Dataset, File)
        .join(File, Dataset.file_id == File.id)
        .where(File.workspace_id == workspace_id)
        .order_by(Dataset.created_at.desc())
        .limit(6)
    )
    recent_datasets = list(datasets_result.all())

    analysis_result = await db.execute(
        select(AnalysisJob)
        .where(AnalysisJob.workspace_id == workspace_id)
        .order_by(AnalysisJob.created_at.desc())
        .limit(6)
    )
    recent_analysis_jobs = list(analysis_result.scalars())

    hypotheses_result = await db.execute(
        select(Hypothesis)
        .where(Hypothesis.workspace_id == workspace_id)
        .order_by(Hypothesis.created_at.desc())
        .limit(6)
    )
    recent_hypotheses = list(hypotheses_result.scalars())

    messages_result = await db.execute(
        select(Message, AgentRun)
        .join(AgentRun, Message.agent_run_id == AgentRun.id)
        .where(
            Message.workspace_id == workspace_id,
            Message.role == MessageRole.ASSISTANT,
        )
        .order_by(Message.created_at.desc())
        .limit(12)
    )
    artifact_messages = list(messages_result.all())

    saved_outputs = [
        WorkspaceArtifactOut(
            id=message.id,
            artifact_type=_artifact_type_for_mode(agent_run.mode.value),
            title=_title_from_markdown(
                message.content_md,
                    workflow_display_name(agent_run.mode.value),
            ),
            excerpt=_text_excerpt(message.content_md),
                source_label=workflow_display_name(agent_run.mode.value),
            created_at=message.created_at,
            agent_run_id=agent_run.id,
        )
        for message, agent_run in artifact_messages
    ]
    saved_outputs.extend(
        WorkspaceArtifactOut(
            id=report.id,
            artifact_type="report",
            title=_title_from_markdown(
                report.content_md,
                report.kind.value.replace("_", " ").title(),
            ),
            excerpt=_text_excerpt(report.content_md),
            source_label=f"Saved {report.kind.value.replace('_', ' ').title()}",
            created_at=report.created_at,
            agent_run_id=None,
        )
        for report in recent_reports
    )
    saved_outputs.extend(
        WorkspaceArtifactOut(
            id=hypothesis.id,
            artifact_type="hypothesis",
            title=_title_from_markdown(hypothesis.content_md, "Saved Hypothesis"),
            excerpt=_text_excerpt(hypothesis.content_md),
            source_label="Saved Hypothesis",
            created_at=hypothesis.created_at,
            agent_run_id=hypothesis.agent_run_id,
        )
        for hypothesis in recent_hypotheses
    )
    saved_outputs = sorted(saved_outputs, key=lambda item: item.created_at, reverse=True)[:12]

    return WorkspaceOverviewResponse(
        workspace=_workspace_out(workspace),
        recent_agent_runs=[
            WorkspaceRecentRunOut(
                id=run.id,
                mode=normalize_workflow_id(run.mode.value),
                status=run.status.value,
                prompt=_text_excerpt(str(run.input_json.get("prompt") or ""), limit=180),
                evidence_status=resolve_evidence_status(
                    output=latest_step_output_by_run.get(run.id),
                    agent_run=run,
                ),
                started_at=run.started_at,
                finished_at=run.finished_at,
                error=_safe_error_summary(run.error),
            )
            for run in recent_runs
        ],
        recent_reports=[
            WorkspaceRecentReportOut(
                id=report.id,
                kind=report.kind.value,
                status=report.status.value,
                title=_title_from_markdown(
                    report.content_md,
                    report.kind.value.replace("_", " ").title(),
                ),
                excerpt=_text_excerpt(report.content_md),
                created_at=report.created_at,
            )
            for report in recent_reports
        ],
        recent_datasets=[
            WorkspaceRecentDatasetOut(
                id=dataset.id,
                status=dataset.status.value,
                filename=dataset.schema_json.get("filename"),
                row_count=dataset.schema_json.get("row_count"),
                column_count=dataset.schema_json.get("column_count"),
                created_at=dataset.created_at,
            )
            for dataset, _file_record in recent_datasets
        ],
        recent_analysis_jobs=[
            WorkspaceRecentAnalysisJobOut(
                id=job.id,
                dataset_id=job.dataset_id,
                question=job.question,
                analysis_type=job.analysis_type,
                status=job.status,
                created_at=job.created_at,
                finished_at=job.finished_at,
            )
            for job in recent_analysis_jobs
        ],
        saved_outputs=saved_outputs,
    )


@router.get("/{workspace_id}/research-brain", response_model=WorkspaceResearchBrainResponse)
async def get_workspace_research_brain(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceResearchBrainResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    context = await WorkspaceContextBuilder(db).build(workspace_id)
    return WorkspaceResearchBrainResponse(
        workspace_id=workspace_id,
        research_state=context.get("research_state", {}),
        source_material=context.get("source_material", {}),
        live_counts=context.get("live_counts", {}),
        safety_rules=context.get("safety_rules", {}),
    )


@router.patch("/{workspace_id}", response_model=WorkspaceResponse)
async def update_workspace(
    workspace_id: UUID,
    payload: WorkspaceUpdateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> WorkspaceResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)

    update_data = payload.model_dump(exclude_unset=True)
    for field, value in update_data.items():
        if field == "name" and isinstance(value, str):
            value = value.strip()
        setattr(workspace, field, value)

    await write_audit_log(
        db,
        action=(
            "workspace.archive"
            if workspace.status == WorkspaceStatus.ARCHIVED
            else "workspace.update"
        ),
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="workspace",
        entity_id=workspace.id,
        metadata={"updated_fields": sorted(update_data.keys())},
        request=request,
    )
    await db.commit()
    await db.refresh(workspace)
    return WorkspaceResponse(workspace=_workspace_out(workspace))


@router.delete("/{workspace_id}")
async def archive_workspace(
    workspace_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)

    workspace.status = WorkspaceStatus.ARCHIVED
    await write_audit_log(
        db,
        action="workspace.archive",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="workspace",
        entity_id=workspace.id,
        metadata={},
        request=request,
    )
    await db.commit()
    return {"status": "archived"}

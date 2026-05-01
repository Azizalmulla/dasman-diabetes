import asyncio
import json
import logging
from datetime import UTC, datetime
from decimal import Decimal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.agents.orchestrator import (
    AgentContext,
    CombinedAttachmentIntelligenceOrchestrator,
    DatasetExplorerOrchestrator,
    DiscoveryLabOrchestrator,
    ExperimentDesignerOrchestrator,
    ImagingAssistantOrchestrator,
    LiteratureIntelligenceOrchestrator,
    NoveltyRadarOrchestrator,
    PDFIntelligenceOrchestrator,
    ReportBuilderOrchestrator,
    render_combined_attachment_markdown,
    render_dataset_markdown,
    render_discovery_markdown,
    render_experiment_markdown,
    render_imaging_markdown,
    render_literature_markdown,
    render_novelty_markdown,
    render_pdf_markdown,
    render_report_markdown,
)
from dasman.chat_threads import resolve_thread, touch_thread_with_prompt
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace, ensure_can_read_workspace
from dasman.db.models.agent import AgentRun, AgentStep, ToolCall
from dasman.datasets.profiler import dataset_profile_for_llm
from dasman.db.models.content import Dataset, File, Image, Message, Report
from dasman.db.models.enums import (
    AgentRunMode,
    DatasetStatus,
    FileKind,
    MessageRole,
    ReportKind,
    ReportStatus,
    RunStatus,
)
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.evidence.adapters import ExternalEvidenceToolset, build_default_evidence_toolset
from dasman.evidence.status import resolve_evidence_status
from dasman.llm.prompts import PromptRegistry
from dasman.llm.registry import LLMRegistry, build_llm_registry
from dasman.memory.context_budgeter import ContextBudgeter
from dasman.memory.extractor import update_memory_from_workflow
from dasman.memory.workspace_context import WorkspaceContextBuilder
from dasman.queue import enqueue_agent_run
from dasman.storage.local import local_path_from_storage_uri
from dasman.vision.provider import IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE, VisionProvider
from dasman.vision.registry import build_vision_provider
from dasman.schemas.agent_run import (
    AgentRunCreateRequest,
    AgentRunOut,
    AgentRunResponse,
    AgentStepOut,
    ToolCallOut,
)

router = APIRouter(tags=["agent-runs"])
logger = logging.getLogger("dasman.agent_runs")


def get_llm_registry(settings: Settings = Depends(get_settings)) -> LLMRegistry:
    return build_llm_registry(settings)


def get_prompt_registry(settings: Settings = Depends(get_settings)) -> PromptRegistry:
    return PromptRegistry(settings.prompt_registry_path)


def get_evidence_toolset(settings: Settings = Depends(get_settings)) -> ExternalEvidenceToolset:
    return build_default_evidence_toolset(
        pubmed_max_results=settings.pubmed_max_results,
        semantic_scholar_max_results=settings.semantic_scholar_max_results,
        clinical_trials_max_results=settings.clinical_trials_max_results,
        open_targets_max_results=settings.open_targets_max_results,
        monarch_max_results=settings.monarch_max_results,
        mgi_max_results=settings.mgi_max_results,
        imaging_dataset_registry_max_results=settings.imaging_dataset_registry_max_results,
        bioimage_archive_max_results=settings.bioimage_archive_max_results,
        idr_max_results=settings.idr_max_results,
        timeout_seconds=settings.external_tool_timeout_seconds,
        ncbi_email=settings.ncbi_email,
        ncbi_tool=settings.ncbi_tool,
        ncbi_api_key=settings.ncbi_api_key,
        semantic_scholar_api_key=settings.semantic_scholar_api_key,
    )


def get_vision_provider(settings: Settings = Depends(get_settings)) -> VisionProvider:
    return build_vision_provider(settings)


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
        error=_safe_step_or_tool_error(tool_call.error),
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
        chat_thread_id=agent_run.chat_thread_id,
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
        error=_safe_public_run_error(agent_run.error),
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
                error=_safe_step_or_tool_error(step.error),
                tool_calls=[_tool_call_out(tool_call) for tool_call in tool_calls_by_step[step.id]],
            )
            for step in steps
        ],
    )


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _duration_ms(started_at: datetime | None, finished_at: datetime | None) -> int | None:
    if started_at is None or finished_at is None:
        return None
    return max(0, int((finished_at - started_at).total_seconds() * 1000))


def _progress_label_for_agent(agent_name: str) -> str:
    return {
        "router": "Understanding request",
        "planner": "Planning research approach",
        "external_evidence": "Searching literature and evidence",
        "stub_evidence": "Preparing example evidence",
        "synthesis": "Synthesizing research brief",
        "critic": "Reviewing uncertainty",
        "safety": "Checking safety and source discipline",
        "final_response": "Preparing final answer",
        "novelty_planner": "Framing novelty check",
        "novelty_synthesis": "Assessing novelty signals",
        "novelty_critic": "Reviewing novelty risks",
        "experiment_planner": "Designing study path",
        "experiment_synthesis": "Synthesizing protocol brief",
        "experiment_critic": "Reviewing feasibility and ethics",
        "report_planner": "Planning report structure",
        "report_synthesis": "Drafting research brief",
        "report_critic": "Reviewing proposal quality",
        "literature_planner": "Planning literature search",
        "literature_synthesis": "Synthesizing literature signals",
        "literature_critic": "Reviewing evidence gaps",
        "dataset_profile": "Reading dataset profile",
        "dataset_synthesis": "Interpreting dataset profile",
        "dataset_critic": "Reviewing data limitations",
        "image_context": "Preparing image context",
        "vision_analysis": "Analyzing image",
        "pdf_context": "Preparing document context",
        "pdf_intelligence": "Analyzing document",
        "combined_attachment_context": "Preparing attachments",
        "combined_attachment_intelligence": "Synthesizing attachments",
    }.get(agent_name, agent_name.replace("_", " ").title())


def _public_run_status(status: RunStatus) -> str:
    return "completed" if status == RunStatus.SUCCEEDED else status.value


@router.post("/workspaces/{workspace_id}/agent-runs", response_model=AgentRunResponse)
async def create_agent_run(
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    llm_registry: LLMRegistry = Depends(get_llm_registry),
    prompt_registry: PromptRegistry = Depends(get_prompt_registry),
    evidence_toolset: ExternalEvidenceToolset = Depends(get_evidence_toolset),
    vision_provider: VisionProvider = Depends(get_vision_provider),
) -> AgentRunResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    supported_modes = {
        AgentRunMode.DISCOVERY_LAB,
        AgentRunMode.NOVELTY_RADAR,
        AgentRunMode.LITERATURE_INTELLIGENCE,
        AgentRunMode.EXPERIMENT_DESIGNER,
        AgentRunMode.REPORT_BUILDER,
        AgentRunMode.DATASET_EXPLORER,
        AgentRunMode.IMAGING_ASSISTANT,
        AgentRunMode.PDF_INTELLIGENCE,
        AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE,
    }
    if payload.mode not in supported_modes:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=(
                "Only Discovery Lab, Literature Intelligence, Novelty Radar, "
                "Experiment Designer, Report Builder, Dataset Explorer, Imaging Assistant, "
                "PDF Intelligence, and Combined Attachment Intelligence runs are supported"
            ),
        )
    original_user_prompt = _option_text(payload, "original_user_prompt") or payload.prompt
    resolved_prompt = _option_text(payload, "resolved_prompt") or payload.prompt
    memory_context = await WorkspaceContextBuilder(db).build(workspace.id)
    budgeted_prompt = ContextBudgeter(memory_context).for_agent_prompt(
        mode=payload.mode,
        original_user_prompt=original_user_prompt,
        resolved_prompt=resolved_prompt,
    )
    run_prompt = budgeted_prompt.prompt
    if len(run_prompt.strip()) > settings.max_agent_prompt_chars:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=(
                f"Budgeted prompt exceeds the configured limit of "
                f"{settings.max_agent_prompt_chars} characters"
            ),
        )
    if payload.mode == AgentRunMode.IMAGING_ASSISTANT:
        await _validate_image_references_for_payload(
            db,
            workspace_id=workspace_id,
            payload=payload,
            settings=settings,
        )
    if payload.mode == AgentRunMode.PDF_INTELLIGENCE:
        await _validate_pdf_references_for_payload(
            db,
            workspace_id=workspace_id,
            payload=payload,
            settings=settings,
        )
    if payload.mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
        await _validate_combined_attachment_references_for_payload(
            db,
            workspace_id=workspace_id,
            payload=payload,
            settings=settings,
        )
    workflow = _workflow_for_mode(payload.mode)
    model_profile = _model_profile_for_mode(payload.mode)
    notice = _notice_for_mode(payload.mode)
    async_requested = _async_requested(payload)
    thread = await resolve_thread(
        db,
        workspace_id=workspace_id,
        user_id=current_user.id,
        chat_thread_id=payload.chat_thread_id,
    )

    now = datetime.now(UTC)
    agent_run = AgentRun(
        workspace_id=workspace_id,
        started_by=current_user.id,
        chat_thread_id=thread.id,
        mode=payload.mode,
        creativity_level=payload.creativity_level,
        input_json={
            "prompt": run_prompt,
            "original_user_prompt": original_user_prompt,
            "resolved_prompt": resolved_prompt,
            "context_budget": {
                "budget_chars": budgeted_prompt.budget_chars,
                "actual_chars": len(run_prompt),
            },
            "workflow": workflow,
            "evidence_status": "pending",
            "real_evidence_tools_enabled": settings.enable_real_evidence_tools,
            "notice": notice,
            "options": _safe_run_options(payload),
            "execution_options": _execution_options(payload),
        },
        status=RunStatus.QUEUED if async_requested else RunStatus.RUNNING,
        model_profile=model_profile,
        model_used=None,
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
        chat_thread_id=thread.id,
        role=MessageRole.USER,
        content_md=original_user_prompt.strip(),
        agent_run_id=agent_run.id,
    )
    db.add(user_message)
    await db.flush()
    await touch_thread_with_prompt(db, thread=thread, prompt=original_user_prompt)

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
        metadata={
            "workspace_id": str(workspace_id),
            "mode": payload.mode.value,
            "real_evidence_tools_enabled": settings.enable_real_evidence_tools,
        },
        request=request,
    )
    workflow_audit_prefix = _audit_prefix_for_mode(payload.mode)
    await write_audit_log(
        db,
        action=f"{workflow_audit_prefix}.run.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="agent_run",
        entity_id=agent_run.id,
        metadata={
            "workspace_id": str(workspace_id),
            "mode_setting": payload.creativity_level.value,
        },
        request=request,
    )

    if async_requested:
        await db.commit()
        await db.refresh(agent_run)
        try:
            job_id = await enqueue_agent_run(str(agent_run.id), settings=settings)
        except Exception as exc:
            logger.exception(
                "agent_run_enqueue_failed",
                extra={"agent_run_id": str(agent_run.id), "workspace_id": str(workspace_id)},
            )
            agent_run.status = RunStatus.FAILED
            agent_run.error = _safe_agent_run_error(payload.mode, exc)
            agent_run.finished_at = datetime.now(UTC)
            await db.commit()
            await db.refresh(agent_run)
            return AgentRunResponse(agent_run=await _agent_run_out(db, agent_run))
        agent_run.input_json = {**agent_run.input_json, "arq_job_id": job_id}
        await db.commit()
        await db.refresh(agent_run)
        return AgentRunResponse(agent_run=await _agent_run_out(db, agent_run))

    context = AgentContext(
        db=db,
        workspace=workspace,
        user=current_user,
        llm=llm_registry,
        prompts=prompt_registry,
        settings=settings,
        evidence_toolset=evidence_toolset,
        vision_provider=vision_provider,
    )
    orchestrator = (
        DatasetExplorerOrchestrator(context)
        if payload.mode == AgentRunMode.DATASET_EXPLORER
        else ImagingAssistantOrchestrator(context)
        if payload.mode == AgentRunMode.IMAGING_ASSISTANT
        else PDFIntelligenceOrchestrator(context)
        if payload.mode == AgentRunMode.PDF_INTELLIGENCE
        else CombinedAttachmentIntelligenceOrchestrator(context)
        if payload.mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE
        else ReportBuilderOrchestrator(context)
        if payload.mode == AgentRunMode.REPORT_BUILDER
        else ExperimentDesignerOrchestrator(context)
        if payload.mode == AgentRunMode.EXPERIMENT_DESIGNER
        else NoveltyRadarOrchestrator(context)
        if payload.mode == AgentRunMode.NOVELTY_RADAR
        else LiteratureIntelligenceOrchestrator(context)
        if payload.mode == AgentRunMode.LITERATURE_INTELLIGENCE
        else DiscoveryLabOrchestrator(context)
    )
    saved_report: Report | None = None
    try:
        if payload.mode == AgentRunMode.DATASET_EXPLORER:
            dataset_profile = await _dataset_profile_for_payload(
                db,
                workspace_id=workspace_id,
                payload=payload,
            )
            final_output = await orchestrator.run(
                agent_run,
                dataset_profile=dataset_profile,
            )
            content_md = render_dataset_markdown(final_output)
        elif payload.mode == AgentRunMode.IMAGING_ASSISTANT:
            image_payload = await _image_payloads_for_agent_run(
                db,
                workspace_id=workspace_id,
                payload=payload,
                settings=settings,
            )
            final_output = await orchestrator.run(
                agent_run,
                image_payload=image_payload,
            )
            content_md = render_imaging_markdown(final_output)
        elif payload.mode == AgentRunMode.PDF_INTELLIGENCE:
            pdf_payloads = await _pdf_payloads_for_agent_run(
                db,
                workspace_id=workspace_id,
                payload=payload,
                settings=settings,
            )
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                pdf_payloads=pdf_payloads,
            )
            content_md = render_pdf_markdown(final_output)
        elif payload.mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
            attachment_payload = await _combined_attachment_payload_for_agent_run(
                db,
                workspace_id=workspace_id,
                payload=payload,
                settings=settings,
            )
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                attachment_payload=attachment_payload,
            )
            content_md = render_combined_attachment_markdown(final_output)
        elif payload.mode == AgentRunMode.REPORT_BUILDER:
            source_content = await _report_source_content_for_payload(
                db,
                workspace_id=workspace_id,
                chat_thread_id=agent_run.chat_thread_id,
                payload=payload,
            )
            final_output = await orchestrator.run(
                agent_run,
                source_content=source_content,
                report_type=_report_type_for_payload(payload),
            )
            content_md = render_report_markdown(final_output)
            saved_report = Report(
                workspace_id=workspace_id,
                kind=_report_kind_for_payload(payload),
                content_md=content_md,
                status=ReportStatus.READY,
            )
            db.add(saved_report)
            await db.flush()
        elif payload.mode == AgentRunMode.EXPERIMENT_DESIGNER:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                design_preference=_design_preference_for_payload(payload),
                creativity_level=payload.creativity_level.value,
            )
            content_md = render_experiment_markdown(final_output)
        elif payload.mode == AgentRunMode.NOVELTY_RADAR:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                strictness_level=payload.creativity_level.value,
            )
            content_md = render_novelty_markdown(final_output)
        elif payload.mode == AgentRunMode.LITERATURE_INTELLIGENCE:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                focus_area=_literature_focus_for_payload(payload),
            )
            content_md = render_literature_markdown(final_output)
        else:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                creativity_level=payload.creativity_level.value,
            )
            content_md = render_discovery_markdown(final_output)
        evidence_status = resolve_evidence_status(output=final_output, agent_run=agent_run)
        final_output["evidence_status"] = evidence_status
        agent_run.input_json = {
            **agent_run.input_json,
            "evidence_status": evidence_status,
        }
        await update_memory_from_workflow(
            db,
            workspace_id=workspace_id,
            agent_run=agent_run,
            final_output=final_output,
            original_user_prompt=original_user_prompt,
            resolved_prompt=resolved_prompt,
        )
        await write_audit_log(
            db,
            action="workspace_research_state.update",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="workspace",
            entity_id=workspace_id,
            metadata={
                "workspace_id": str(workspace_id),
                "agent_run_id": str(agent_run.id),
                "source_workflow": payload.mode.value,
            },
            request=request,
        )
        assistant_message = Message(
            workspace_id=workspace_id,
            author_id=None,
            chat_thread_id=agent_run.chat_thread_id,
            role=MessageRole.ASSISTANT,
            content_md=content_md,
            agent_run_id=agent_run.id,
        )
        db.add(assistant_message)
        await db.flush()
        await write_audit_log(
            db,
            action="agent_run.complete",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={"workspace_id": str(workspace_id), "workflow": workflow},
            request=request,
        )
        await write_audit_log(
            db,
            action=f"{workflow_audit_prefix}.run.complete",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={
                "workspace_id": str(workspace_id),
                "evidence_status": evidence_status,
            },
            request=request,
        )
        if saved_report is not None:
            await write_audit_log(
                db,
                action="report.create",
                actor_kind="system",
                actor_user_id=current_user.id,
                entity_type="report",
                entity_id=saved_report.id,
                metadata={
                    "workspace_id": str(workspace_id),
                    "agent_run_id": str(agent_run.id),
                    "report_type": final_output.get("report_type"),
                },
                request=request,
            )
    except Exception as exc:
        logger.exception(
            "agent_run_failed",
            extra={
                "agent_run_id": str(agent_run.id),
                "workspace_id": str(workspace_id),
                "mode": payload.mode.value,
            },
        )
        if saved_report is not None:
            await db.delete(saved_report)
            saved_report = None
        agent_run.status = RunStatus.FAILED
        agent_run.error = _safe_agent_run_error(payload.mode, exc)
        agent_run.finished_at = datetime.now(UTC)
        await write_audit_log(
            db,
            action="agent_run.fail",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={"workspace_id": str(workspace_id), "workflow": workflow},
            request=request,
        )
        await write_audit_log(
            db,
            action=f"{workflow_audit_prefix}.run.fail",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={"workspace_id": str(workspace_id)},
            request=request,
        )
    await db.commit()
    await db.refresh(agent_run)
    return AgentRunResponse(agent_run=await _agent_run_out(db, agent_run))


async def _execute_agent_run_background(
    *,
    db: AsyncSession,
    workspace: Workspace,
    current_user: User,
    agent_run: AgentRun,
    payload: AgentRunCreateRequest,
    settings: Settings,
    llm_registry: LLMRegistry,
    prompt_registry: PromptRegistry,
    evidence_toolset: ExternalEvidenceToolset,
    vision_provider: VisionProvider,
    run_prompt: str,
    original_user_prompt: str,
    resolved_prompt: str,
    workflow: str,
    workflow_audit_prefix: str,
) -> None:
    agent_run.status = RunStatus.RUNNING
    agent_run.input_json = {**agent_run.input_json, "async_execution": True}
    await db.commit()

    context = AgentContext(
        db=db,
        workspace=workspace,
        user=current_user,
        llm=llm_registry,
        prompts=prompt_registry,
        settings=settings,
        evidence_toolset=evidence_toolset,
        vision_provider=vision_provider,
    )
    orchestrator = (
        DatasetExplorerOrchestrator(context)
        if payload.mode == AgentRunMode.DATASET_EXPLORER
        else ImagingAssistantOrchestrator(context)
        if payload.mode == AgentRunMode.IMAGING_ASSISTANT
        else PDFIntelligenceOrchestrator(context)
        if payload.mode == AgentRunMode.PDF_INTELLIGENCE
        else CombinedAttachmentIntelligenceOrchestrator(context)
        if payload.mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE
        else ReportBuilderOrchestrator(context)
        if payload.mode == AgentRunMode.REPORT_BUILDER
        else ExperimentDesignerOrchestrator(context)
        if payload.mode == AgentRunMode.EXPERIMENT_DESIGNER
        else NoveltyRadarOrchestrator(context)
        if payload.mode == AgentRunMode.NOVELTY_RADAR
        else LiteratureIntelligenceOrchestrator(context)
        if payload.mode == AgentRunMode.LITERATURE_INTELLIGENCE
        else DiscoveryLabOrchestrator(context)
    )
    saved_report: Report | None = None
    try:
        if payload.mode == AgentRunMode.DATASET_EXPLORER:
            dataset_profile = await _dataset_profile_for_payload(
                db,
                workspace_id=workspace.id,
                payload=payload,
            )
            final_output = await orchestrator.run(
                agent_run,
                dataset_profile=dataset_profile,
            )
            content_md = render_dataset_markdown(final_output)
        elif payload.mode == AgentRunMode.IMAGING_ASSISTANT:
            image_payload = await _image_payloads_for_agent_run(
                db,
                workspace_id=workspace.id,
                payload=payload,
                settings=settings,
            )
            final_output = await orchestrator.run(
                agent_run,
                image_payload=image_payload,
            )
            content_md = render_imaging_markdown(final_output)
        elif payload.mode == AgentRunMode.PDF_INTELLIGENCE:
            pdf_payloads = await _pdf_payloads_for_agent_run(
                db,
                workspace_id=workspace.id,
                payload=payload,
                settings=settings,
            )
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                pdf_payloads=pdf_payloads,
            )
            content_md = render_pdf_markdown(final_output)
        elif payload.mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
            attachment_payload = await _combined_attachment_payload_for_agent_run(
                db,
                workspace_id=workspace.id,
                payload=payload,
                settings=settings,
            )
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                attachment_payload=attachment_payload,
            )
            content_md = render_combined_attachment_markdown(final_output)
        elif payload.mode == AgentRunMode.REPORT_BUILDER:
            source_content = await _report_source_content_for_payload(
                db,
                workspace_id=workspace.id,
                chat_thread_id=agent_run.chat_thread_id,
                payload=payload,
            )
            final_output = await orchestrator.run(
                agent_run,
                source_content=source_content,
                report_type=_report_type_for_payload(payload),
            )
            content_md = render_report_markdown(final_output)
            saved_report = Report(
                workspace_id=workspace.id,
                kind=_report_kind_for_payload(payload),
                content_md=content_md,
                status=ReportStatus.READY,
            )
            db.add(saved_report)
            await db.flush()
        elif payload.mode == AgentRunMode.EXPERIMENT_DESIGNER:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                design_preference=_design_preference_for_payload(payload),
                creativity_level=payload.creativity_level.value,
            )
            content_md = render_experiment_markdown(final_output)
        elif payload.mode == AgentRunMode.NOVELTY_RADAR:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                strictness_level=payload.creativity_level.value,
            )
            content_md = render_novelty_markdown(final_output)
        elif payload.mode == AgentRunMode.LITERATURE_INTELLIGENCE:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                focus_area=_literature_focus_for_payload(payload),
            )
            content_md = render_literature_markdown(final_output)
        else:
            final_output = await orchestrator.run(
                agent_run,
                prompt=run_prompt,
                creativity_level=payload.creativity_level.value,
            )
            content_md = render_discovery_markdown(final_output)

        evidence_status = resolve_evidence_status(output=final_output, agent_run=agent_run)
        final_output["evidence_status"] = evidence_status
        agent_run.input_json = {
            **agent_run.input_json,
            "evidence_status": evidence_status,
        }
        await update_memory_from_workflow(
            db,
            workspace_id=workspace.id,
            agent_run=agent_run,
            final_output=final_output,
            original_user_prompt=original_user_prompt,
            resolved_prompt=resolved_prompt,
        )
        await write_audit_log(
            db,
            action="workspace_research_state.update",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="workspace",
            entity_id=workspace.id,
            metadata={
                "workspace_id": str(workspace.id),
                "agent_run_id": str(agent_run.id),
                "source_workflow": payload.mode.value,
            },
        )
        assistant_message = Message(
            workspace_id=workspace.id,
            author_id=None,
            chat_thread_id=agent_run.chat_thread_id,
            role=MessageRole.ASSISTANT,
            content_md=content_md,
            agent_run_id=agent_run.id,
        )
        db.add(assistant_message)
        await db.flush()
        await write_audit_log(
            db,
            action="agent_run.complete",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={"workspace_id": str(workspace.id), "workflow": workflow},
        )
        await write_audit_log(
            db,
            action=f"{workflow_audit_prefix}.run.complete",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={
                "workspace_id": str(workspace.id),
                "evidence_status": evidence_status,
            },
        )
        if saved_report is not None:
            await write_audit_log(
                db,
                action="report.create",
                actor_kind="system",
                actor_user_id=current_user.id,
                entity_type="report",
                entity_id=saved_report.id,
                metadata={
                    "workspace_id": str(workspace.id),
                    "agent_run_id": str(agent_run.id),
                    "report_type": final_output.get("report_type"),
                },
            )
    except Exception as exc:
        logger.exception(
            "agent_run_failed",
            extra={
                "agent_run_id": str(agent_run.id),
                "workspace_id": str(workspace.id),
                "mode": payload.mode.value,
            },
        )
        if saved_report is not None:
            await db.delete(saved_report)
        agent_run.status = RunStatus.FAILED
        agent_run.error = _safe_agent_run_error(payload.mode, exc)
        agent_run.finished_at = datetime.now(UTC)
        await write_audit_log(
            db,
            action="agent_run.fail",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={"workspace_id": str(workspace.id), "workflow": workflow},
        )
        await write_audit_log(
            db,
            action=f"{workflow_audit_prefix}.run.fail",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="agent_run",
            entity_id=agent_run.id,
            metadata={"workspace_id": str(workspace.id)},
        )
    await db.commit()


def _workflow_for_mode(mode: AgentRunMode) -> str:
    return mode.value


def _async_requested(payload: AgentRunCreateRequest) -> bool:
    if not isinstance(payload.options, dict):
        return False
    return bool(payload.options.get("async") or payload.options.get("async_execution"))


def _execution_options(payload: AgentRunCreateRequest) -> dict:
    if not isinstance(payload.options, dict):
        return {}
    allowed_keys = {
        "async",
        "async_execution",
        "dataset_id",
        "dataset_ids",
        "image_id",
        "image_ids",
        "file_id",
        "file_ids",
        "study_preference",
        "report_type",
        "use_workspace_outputs",
        "focus_area",
        "original_user_prompt",
        "resolved_prompt",
    }
    return {key: value for key, value in payload.options.items() if key in allowed_keys}


def _model_profile_for_mode(mode: AgentRunMode) -> str:
    if mode == AgentRunMode.LITERATURE_INTELLIGENCE:
        return "literature_intelligence_phase_3c"
    if mode == AgentRunMode.NOVELTY_RADAR:
        return "novelty_radar_phase_2d"
    if mode == AgentRunMode.EXPERIMENT_DESIGNER:
        return "experiment_designer_phase_2e"
    if mode == AgentRunMode.REPORT_BUILDER:
        return "report_builder_phase_2f"
    if mode == AgentRunMode.DATASET_EXPLORER:
        return "dataset_explorer_phase_3a"
    if mode == AgentRunMode.IMAGING_ASSISTANT:
        return "imaging_assistant_phase_4a"
    if mode == AgentRunMode.PDF_INTELLIGENCE:
        return "pdf_intelligence_phase_attachments"
    if mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
        return "combined_attachment_intelligence_phase_attachments"
    return "discovery_lab_phase_2c"


def _notice_for_mode(mode: AgentRunMode) -> str:
    if mode == AgentRunMode.LITERATURE_INTELLIGENCE:
        return "Phase 3C Literature Intelligence source-linked evidence brief."
    if mode == AgentRunMode.NOVELTY_RADAR:
        return "Phase 2D Novelty Radar evidence-linked novelty assessment."
    if mode == AgentRunMode.EXPERIMENT_DESIGNER:
        return "Phase 2E Experiment Designer evidence-linked study design."
    if mode == AgentRunMode.REPORT_BUILDER:
        return "Phase 2F Report Builder research draft generation."
    if mode == AgentRunMode.DATASET_EXPLORER:
        return "Phase 3A Dataset Explorer profile-only interpretation."
    if mode == AgentRunMode.IMAGING_ASSISTANT:
        return "Phase 4A Imaging Assistant visual observations only; not diagnostic."
    if mode == AgentRunMode.PDF_INTELLIGENCE:
        return "PDF Intelligence uses explicit attached PDFs through GPT-5.5 Responses API file input."
    if mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
        return (
            "Combined Attachment Intelligence synthesizes explicit PDFs, images, and dataset "
            "profiles with GPT-5.5 Responses API."
        )
    return "Phase 2C creative Discovery Lab intelligence foundation."


def _audit_prefix_for_mode(mode: AgentRunMode) -> str:
    if mode == AgentRunMode.LITERATURE_INTELLIGENCE:
        return "literature"
    if mode == AgentRunMode.NOVELTY_RADAR:
        return "novelty"
    if mode == AgentRunMode.EXPERIMENT_DESIGNER:
        return "experiment"
    if mode == AgentRunMode.REPORT_BUILDER:
        return "report"
    if mode == AgentRunMode.DATASET_EXPLORER:
        return "dataset"
    if mode == AgentRunMode.IMAGING_ASSISTANT:
        return "imaging"
    if mode == AgentRunMode.PDF_INTELLIGENCE:
        return "pdf"
    if mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
        return "combined"
    return "discovery"


def _safe_agent_run_error(mode: AgentRunMode, exc: Exception) -> str:
    if mode == AgentRunMode.IMAGING_ASSISTANT:
        return IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE
    if mode == AgentRunMode.PDF_INTELLIGENCE:
        return "PDF Intelligence could not be completed. Check the PDF files and provider configuration."
    if mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
        return (
            "Combined Attachment Intelligence could not be completed. Check attachments and "
            "provider configuration."
        )
    if mode == AgentRunMode.DATASET_EXPLORER:
        return "Dataset Explorer could not be completed. Check the dataset profile and try again."
    return "Agent run could not be completed. Check configuration and try again."


def _safe_public_run_error(error: str | None) -> str | None:
    if not error:
        return None
    if error == IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE:
        return IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE
    return "Run failed. Please review server logs or try again."


def _safe_step_or_tool_error(error: str | None) -> str | None:
    return "Step failed. Review server logs for technical details." if error else None


def _design_preference_for_payload(payload: AgentRunCreateRequest) -> str:
    preference = (
        payload.options.get("study_preference") if isinstance(payload.options, dict) else None
    )
    allowed = {"observational", "retrospective", "prospective", "pilot", "let_ai_choose"}
    preference = str(preference or "let_ai_choose")
    return preference if preference in allowed else "let_ai_choose"


def _safe_run_options(payload: AgentRunCreateRequest) -> dict[str, str]:
    if payload.mode == AgentRunMode.LITERATURE_INTELLIGENCE:
        return {"focus_area": _literature_focus_for_payload(payload)}
    if payload.mode == AgentRunMode.EXPERIMENT_DESIGNER:
        return {"study_preference": _design_preference_for_payload(payload)}
    if payload.mode == AgentRunMode.REPORT_BUILDER:
        return {
            "report_type": _report_type_for_payload(payload),
            "use_workspace_outputs": str(_use_workspace_outputs(payload)).lower(),
        }
    if payload.mode == AgentRunMode.DATASET_EXPLORER:
        dataset_id = (
            payload.options.get("dataset_id") if isinstance(payload.options, dict) else None
        )
        return {"dataset_id": str(dataset_id or "")}
    if payload.mode == AgentRunMode.IMAGING_ASSISTANT:
        return {"image_ids": ",".join(str(item) for item in _option_list(payload, "image_ids"))}
    if payload.mode == AgentRunMode.PDF_INTELLIGENCE:
        return {"file_ids": ",".join(str(item) for item in _option_list(payload, "file_ids"))}
    if payload.mode == AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE:
        return {
            "file_ids": ",".join(str(item) for item in _option_list(payload, "file_ids")),
            "image_ids": ",".join(str(item) for item in _option_list(payload, "image_ids")),
            "dataset_ids": ",".join(str(item) for item in _option_list(payload, "dataset_ids")),
        }
    return {}


def _option_list(payload: AgentRunCreateRequest, key: str) -> list:
    if not isinstance(payload.options, dict):
        return []
    value = payload.options.get(key)
    if isinstance(value, list):
        return value
    return []


def _option_text(payload: AgentRunCreateRequest, key: str) -> str | None:
    if not isinstance(payload.options, dict):
        return None
    value = payload.options.get(key)
    if not isinstance(value, str):
        return None
    text = value.strip()
    return text or None


def _uuid_from_value(value: object, *, field_name: str) -> UUID:
    try:
        return UUID(str(value))
    except (TypeError, ValueError) as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Invalid {field_name}",
        ) from exc


def _enforce_attachment_limits(*, count: int, total_size: int, settings: Settings) -> None:
    if count > settings.chat_attachment_max_count:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Too many attachments. Maximum is {settings.chat_attachment_max_count}.",
        )
    if total_size > settings.chat_attachment_max_total_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Attached files exceed the total upload size limit.",
        )


def _filename_from_storage_uri(storage_uri: str) -> str:
    name = storage_uri.rsplit("/", 1)[-1]
    parts = name.split("-", 1)
    return parts[1] if len(parts) == 2 else name


def _literature_focus_for_payload(payload: AgentRunCreateRequest) -> str:
    focus_area = payload.options.get("focus_area") if isinstance(payload.options, dict) else None
    allowed = {
        "broad_overview",
        "recent_evidence",
        "contradictions",
        "research_gaps",
        "clinical_trials_landscape",
        "gcc_kuwait_relevance",
    }
    focus_area = str(focus_area or "broad_overview")
    return focus_area if focus_area in allowed else "broad_overview"


def _report_type_for_payload(payload: AgentRunCreateRequest) -> str:
    report_type = payload.options.get("report_type") if isinstance(payload.options, dict) else None
    allowed = {
        "research_proposal",
        "study_design_report",
        "literature_intelligence_brief",
        "novelty_assessment_report",
        "executive_summary",
        "conference_abstract",
        "internal_research_memo",
    }
    report_type = str(report_type or "research_proposal")
    return report_type if report_type in allowed else "research_proposal"


def _report_kind_for_payload(payload: AgentRunCreateRequest) -> ReportKind:
    mapping = {
        "research_proposal": ReportKind.PROPOSAL,
        "study_design_report": ReportKind.STUDY_DESIGN,
        "literature_intelligence_brief": ReportKind.LITERATURE_REVIEW,
        "novelty_assessment_report": ReportKind.LITERATURE_REVIEW,
        "executive_summary": ReportKind.EXECUTIVE_SUMMARY,
        "conference_abstract": ReportKind.ABSTRACT,
        "internal_research_memo": ReportKind.ANALYSIS_SUMMARY,
    }
    return mapping[_report_type_for_payload(payload)]


def _use_workspace_outputs(payload: AgentRunCreateRequest) -> bool:
    if not isinstance(payload.options, dict):
        return False
    return bool(payload.options.get("use_workspace_outputs"))


async def _report_source_content_for_payload(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    chat_thread_id: UUID | None,
    payload: AgentRunCreateRequest,
) -> str:
    prompt = payload.prompt.strip()
    if not _use_workspace_outputs(payload):
        return prompt

    query = select(Message).where(
        Message.workspace_id == workspace_id,
        Message.role == MessageRole.ASSISTANT,
    )
    if chat_thread_id:
        query = query.where(Message.chat_thread_id == chat_thread_id)
    result = await db.execute(query.order_by(Message.created_at.desc()).limit(6))
    messages = list(result.scalars())
    workspace_outputs = "\n\n---\n\n".join(
        message.content_md[:4000] for message in reversed(messages)
    ).strip()
    if not workspace_outputs:
        return prompt
    return f"{prompt}\n\nWorkspace outputs to synthesize:\n\n{workspace_outputs}"[:20000]


async def _dataset_profile_for_payload(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
) -> dict:
    dataset_ids = _option_list(payload, "dataset_ids")
    if len(dataset_ids) > 1:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dataset Explorer can analyze one dataset at a time. Select one dataset.",
        )
    dataset_id = (
        dataset_ids[0]
        if dataset_ids
        else payload.options.get("dataset_id")
        if isinstance(payload.options, dict)
        else None
    )
    if not dataset_id:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dataset Explorer requires options.dataset_id",
        )
    dataset_uuid = _uuid_from_value(dataset_id, field_name="dataset_id")

    result = await db.execute(
        select(Dataset, File)
        .join(File, Dataset.file_id == File.id)
        .where(Dataset.id == dataset_uuid)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    dataset, file_record = row
    if file_record.workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    if dataset.status != DatasetStatus.PROFILED or not dataset.profile_json:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Dataset must be profiled before running Dataset Explorer",
        )
    profile = dataset_profile_for_llm(dataset.profile_json)
    profile["dataset_id"] = str(dataset.id)
    profile["file_id"] = str(file_record.id)
    return profile


async def _image_payloads_for_agent_run(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    settings: Settings,
) -> list[dict]:
    image_ids = _option_list(payload, "image_ids")
    if not image_ids and isinstance(payload.options, dict) and payload.options.get("image_id"):
        image_ids = [payload.options["image_id"]]
    if not image_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Imaging Assistant requires options.image_ids",
        )
    payloads: list[dict] = []
    for image_id in image_ids:
        image_uuid = _uuid_from_value(image_id, field_name="image_id")
        result = await db.execute(
            select(Image, File).join(File, Image.file_id == File.id).where(Image.id == image_uuid)
        )
        row = result.one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
        image, file_record = row
        if file_record.workspace_id != workspace_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
        payloads.append(
            {
                "image_id": str(image.id),
                "file_id": str(file_record.id),
                "mime": file_record.mime,
                "metadata": image.metadata_json,
                "local_path": local_path_from_storage_uri(
                    storage_root=settings.local_storage_root,
                    storage_uri=file_record.storage_uri,
                ),
            }
        )
    return payloads


async def _pdf_payloads_for_agent_run(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    settings: Settings,
) -> list[dict]:
    file_ids = _option_list(payload, "file_ids")
    if not file_ids and isinstance(payload.options, dict) and payload.options.get("file_id"):
        file_ids = [payload.options["file_id"]]
    if not file_ids:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="File Intelligence requires options.file_ids",
        )
    payloads: list[dict] = []
    for file_id in file_ids:
        file_uuid = _uuid_from_value(file_id, field_name="file_id")
        file_record = await db.get(File, file_uuid)
        if (
            file_record is None
            or file_record.workspace_id != workspace_id
            or file_record.kind != FileKind.RESEARCH_FILE
        ):
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
        payloads.append(
            {
                "file_id": str(file_record.id),
                "filename": _filename_from_storage_uri(file_record.storage_uri),
                "mime": file_record.mime,
                "size_bytes": file_record.size_bytes,
                "local_path": local_path_from_storage_uri(
                    storage_root=settings.local_storage_root,
                    storage_uri=file_record.storage_uri,
                ),
            }
        )
    return payloads


async def _dataset_profiles_for_combined_payload(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
) -> list[dict]:
    dataset_ids = _option_list(payload, "dataset_ids")
    profiles: list[dict] = []
    for dataset_id in dataset_ids:
        dataset_uuid = _uuid_from_value(dataset_id, field_name="dataset_id")
        result = await db.execute(
            select(Dataset, File)
            .join(File, Dataset.file_id == File.id)
            .where(Dataset.id == dataset_uuid)
        )
        row = result.one_or_none()
        if row is None:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
        dataset, file_record = row
        if file_record.workspace_id != workspace_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
        if dataset.status != DatasetStatus.PROFILED or not dataset.profile_json:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail="All attached datasets must be profiled before combined analysis",
            )
        profile = dataset_profile_for_llm(dataset.profile_json)
        profiles.append(
            {
                "dataset_id": str(dataset.id),
                "file_id": str(file_record.id),
                "filename": dataset.schema_json.get("filename"),
                "profile": profile,
                "raw_rows_included": False,
            }
        )
    return profiles


async def _combined_attachment_payload_for_agent_run(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    settings: Settings,
) -> dict:
    pdf_payload = (
        await _pdf_payloads_for_agent_run(
            db,
            workspace_id=workspace_id,
            payload=payload,
            settings=settings,
        )
        if _option_list(payload, "file_ids")
        else []
    )
    image_payload = (
        await _image_payloads_for_agent_run(
            db,
            workspace_id=workspace_id,
            payload=payload,
            settings=settings,
        )
        if _option_list(payload, "image_ids")
        else []
    )
    dataset_profiles = await _dataset_profiles_for_combined_payload(
        db,
        workspace_id=workspace_id,
        payload=payload,
    )
    if not pdf_payload and not image_payload and not dataset_profiles:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Combined Attachment Intelligence requires at least one supported attachment",
        )
    _enforce_attachment_limits(
        count=len(pdf_payload) + len(image_payload) + len(dataset_profiles),
        total_size=sum(int(item.get("size_bytes") or 0) for item in pdf_payload)
        + sum(
            int(image.get("metadata", {}).get("size_bytes") or 0)
            for image in image_payload
        ),
        settings=settings,
    )
    return {"pdfs": pdf_payload, "images": image_payload, "datasets": dataset_profiles}


async def _validate_image_references_for_payload(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    settings: Settings,
) -> None:
    image_payloads = await _image_payloads_for_agent_run(
        db,
        workspace_id=workspace_id,
        payload=payload,
        settings=settings,
    )
    _enforce_attachment_limits(
        count=len(image_payloads),
        total_size=sum(
            int(image_payload.get("metadata", {}).get("size_bytes") or 0)
            for image_payload in image_payloads
        ),
        settings=settings,
    )


async def _validate_pdf_references_for_payload(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    settings: Settings,
) -> None:
    pdf_payloads = await _pdf_payloads_for_agent_run(
        db,
        workspace_id=workspace_id,
        payload=payload,
        settings=settings,
    )
    _enforce_attachment_limits(
        count=len(pdf_payloads),
        total_size=sum(int(item.get("size_bytes") or 0) for item in pdf_payloads),
        settings=settings,
    )


async def _validate_combined_attachment_references_for_payload(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: AgentRunCreateRequest,
    settings: Settings,
) -> None:
    await _combined_attachment_payload_for_agent_run(
        db,
        workspace_id=workspace_id,
        payload=payload,
        settings=settings,
    )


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

    async def event_generator():
        seen_run_started = False
        seen_step_started: set[str] = set()
        seen_step_completed: set[str] = set()
        seen_tool_called: set[str] = set()
        seen_tool_completed: set[str] = set()

        yield _sse_event(
            "run.queued",
            {"agent_run_id": str(agent_run_id), "status": _public_run_status(agent_run.status)},
        )

        while True:
            db.expire_all()
            refreshed_run = await _get_agent_run_or_404(db, agent_run_id)
            agent_run_out = await _agent_run_out(db, refreshed_run)

            if agent_run_out.status in {"running", "completed", "failed"} and not seen_run_started:
                seen_run_started = True
                yield _sse_event(
                    "run.started",
                    {"agent_run_id": agent_run_out.id, "status": agent_run_out.status},
                )

            for step in agent_run_out.steps:
                step_id = str(step.id)
                label = _progress_label_for_agent(step.agent_name)
                if step_id not in seen_step_started:
                    seen_step_started.add(step_id)
                    yield _sse_event(
                        "step.started",
                        {
                            "agent_run_id": agent_run_out.id,
                            "step_id": step.id,
                            "agent_name": step.agent_name,
                            "label": label,
                        },
                    )
                for tool_call in step.tool_calls:
                    tool_id = str(tool_call.id)
                    if tool_id not in seen_tool_called:
                        seen_tool_called.add(tool_id)
                        yield _sse_event(
                            "tool.called",
                            {
                                "agent_run_id": agent_run_out.id,
                                "step_id": step.id,
                                "tool_call_id": tool_call.id,
                                "tool_name": tool_call.tool_name,
                                "is_stubbed": tool_call.is_stubbed,
                                "label": "Checking evidence source",
                            },
                        )
                    if tool_id not in seen_tool_completed:
                        seen_tool_completed.add(tool_id)
                        yield _sse_event(
                            "tool.completed",
                            {
                                "agent_run_id": agent_run_out.id,
                                "step_id": step.id,
                                "tool_call_id": tool_call.id,
                                "tool_name": tool_call.tool_name,
                                "is_stubbed": tool_call.is_stubbed,
                                "latency_ms": tool_call.latency_ms,
                                "error": tool_call.error,
                                "label": "Evidence source returned",
                            },
                        )
                if step.status in {"succeeded", "failed", "skipped"} and step_id not in seen_step_completed:
                    seen_step_completed.add(step_id)
                    yield _sse_event(
                        "step.completed",
                        {
                            "agent_run_id": agent_run_out.id,
                            "step_id": step.id,
                            "agent_name": step.agent_name,
                            "status": step.status,
                            "duration_ms": _duration_ms(step.started_at, step.finished_at),
                            "label": label,
                        },
                    )

            if agent_run_out.status == RunStatus.FAILED.value:
                yield _sse_event(
                    "run.failed",
                    {
                        "agent_run_id": agent_run_out.id,
                        "error": agent_run_out.error,
                        "status": agent_run_out.status,
                    },
                )
                break
            if agent_run_out.status == "completed":
                yield _sse_event(
                    "run.completed",
                    {
                        "agent_run_id": agent_run_out.id,
                        "status": agent_run_out.status,
                        "duration_ms": _duration_ms(
                            agent_run_out.started_at,
                            agent_run_out.finished_at,
                        ),
                    },
                )
                break
            await asyncio.sleep(0.75)

    return StreamingResponse(event_generator(), media_type="text/event-stream")

from __future__ import annotations

from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.agents.intent_classifier import (
    IntentRouterError,
    classify_intent,
    normalize_router_payload,
)
from dasman.api.deps import get_current_user
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_read_workspace
from dasman.db.models.content import Dataset, File, Image
from dasman.db.models.enums import AgentRunMode
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.llm.prompts import PromptRegistry
from dasman.llm.registry import LLMRegistry, build_llm_registry
from dasman.schemas.intent import (
    IntentClassifyRequest,
    IntentClassifyResponse,
    IntentConfidence,
    IntentRunRequest,
    IntentTool,
)

router = APIRouter(prefix="/intent", tags=["intent"])


def get_llm_registry(settings: Settings = Depends(get_settings)) -> LLMRegistry:
    return build_llm_registry(settings)


def get_prompt_registry(settings: Settings = Depends(get_settings)) -> PromptRegistry:
    return PromptRegistry(settings.prompt_registry_path)


@router.post("/classify", response_model=IntentClassifyResponse)
async def classify_workflow_intent(
    payload: IntentClassifyRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    llm_registry: LLMRegistry = Depends(get_llm_registry),
    prompt_registry: PromptRegistry = Depends(get_prompt_registry),
) -> IntentClassifyResponse:
    workspace = await _get_workspace_or_404(db, payload.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    if len(payload.prompt.strip()) > settings.max_agent_prompt_chars:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Prompt exceeds the configured limit of {settings.max_agent_prompt_chars} characters",
        )

    if payload.forced_tool is not None:
        response = await _response_for_forced_tool(db, payload=payload, workspace=workspace)
    else:
        response = await _response_for_router(
            db,
            payload=payload,
            workspace=workspace,
            llm_registry=llm_registry,
            prompt_registry=prompt_registry,
        )

    await write_audit_log(
        db,
        action="intent.classify",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="workspace",
        entity_id=workspace.id,
        metadata={
            "intent": response.intent.value,
            "confidence": response.confidence.value,
            "missing_inputs": response.missing_inputs,
            "has_suggested_run": response.suggested_run is not None,
        },
        request=request,
    )
    await db.commit()
    return response


async def _response_for_router(
    db: AsyncSession,
    *,
    payload: IntentClassifyRequest,
    workspace: Workspace,
    llm_registry: LLMRegistry,
    prompt_registry: PromptRegistry,
) -> IntentClassifyResponse:
    if payload.attached.file_id and not payload.attached.dataset_id and not payload.attached.image_id:
        await _ensure_file_in_workspace(
            db, workspace_id=workspace.id, file_id=payload.attached.file_id
        )
        return _clarification_response(
            question="PDF reading is not enabled yet. The file is stored in this workspace, but I cannot summarize or analyze PDFs in chat yet.",
            rationale="A storage-only PDF/research file was attached.",
            router_model=None,
            missing_inputs=["pdf_ingestion"],
        )

    try:
        raw, router_model = await classify_intent(
            llm_registry=llm_registry,
            prompt_registry=prompt_registry,
            prompt=payload.prompt,
        )
        normalized = normalize_router_payload(raw, original_prompt=payload.prompt)
    except (IntentRouterError, KeyError):
        return _clarification_response(
            question="I’m not sure which research workflow fits this request. Should I generate ideas, review literature, assess novelty, design a study, or write a report?",
            rationale="Router could not produce a valid workflow choice.",
            router_model=None,
        )

    return await _validated_response(
        db,
        workspace=workspace,
        payload=payload,
        tool=normalized["tool"],
        confidence=normalized["confidence"],
        rationale=normalized["rationale"],
        arguments=normalized["arguments"],
        router_model=router_model,
    )


async def _response_for_forced_tool(
    db: AsyncSession,
    *,
    payload: IntentClassifyRequest,
    workspace: Workspace,
) -> IntentClassifyResponse:
    arguments: dict = {"prompt": payload.prompt.strip()}
    if payload.attached.dataset_id:
        arguments["dataset_id"] = str(payload.attached.dataset_id)
    if payload.attached.image_id:
        arguments["image_id"] = str(payload.attached.image_id)
    if payload.attached.file_id and not payload.attached.dataset_id and not payload.attached.image_id:
        await _ensure_file_in_workspace(
            db, workspace_id=workspace.id, file_id=payload.attached.file_id
        )
        return _clarification_response(
            question="PDF reading is not enabled yet. The file is stored in this workspace, but I cannot summarize or analyze PDFs in chat yet.",
            rationale="A storage-only PDF/research file was attached.",
            router_model=None,
            missing_inputs=["pdf_ingestion"],
        )
    return await _validated_response(
        db,
        workspace=workspace,
        payload=payload,
        tool=payload.forced_tool or IntentTool.ASK_CLARIFICATION,
        confidence=IntentConfidence.HIGH,
        rationale="Manual tool override.",
        arguments=arguments,
        router_model=None,
    )


async def _validated_response(
    db: AsyncSession,
    *,
    workspace: Workspace,
    payload: IntentClassifyRequest,
    tool: IntentTool,
    confidence: IntentConfidence,
    rationale: str,
    arguments: dict,
    router_model: str | None,
) -> IntentClassifyResponse:
    if confidence == IntentConfidence.LOW and tool != IntentTool.ASK_CLARIFICATION:
        return _clarification_response(
            question="I can route this, but I need one clarification: do you want ideas, literature review, novelty checking, study design, or a report?",
            rationale=rationale,
            router_model=router_model,
        )

    if tool == IntentTool.ASK_CLARIFICATION:
        question = str(arguments.get("question") or "").strip()
        return _clarification_response(
            question=question or "Which research workflow should I use for this request?",
            rationale=rationale,
            router_model=router_model,
        )

    prompt = str(arguments.get("prompt") or payload.prompt).strip()
    if not prompt:
        return _clarification_response(
            question="What would you like the workstation to work on?",
            rationale=rationale,
            router_model=router_model,
        )

    if tool == IntentTool.DATASET_EXPLORER:
        dataset_id = payload.attached.dataset_id or _uuid_or_none(arguments.get("dataset_id"))
        if dataset_id is None:
            return _clarification_response(
                question="This looks like a dataset request. Please attach or select a dataset before I run Dataset Explorer.",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["dataset"],
            )
        await _ensure_dataset_in_workspace(db, workspace_id=workspace.id, dataset_id=dataset_id)
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.DATASET_EXPLORER.value,
                prompt=prompt,
                options={"dataset_id": str(dataset_id)},
            ),
            router_model=router_model,
        )

    if tool == IntentTool.IMAGING_ASSISTANT:
        image_id = payload.attached.image_id or _uuid_or_none(arguments.get("image_id"))
        if image_id is None:
            return _clarification_response(
                question="This looks like an image request. Please attach or select an image before I run Imaging Assistant.",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["image"],
            )
        await _ensure_image_in_workspace(db, workspace_id=workspace.id, image_id=image_id)
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.IMAGING_ASSISTANT.value,
                prompt=prompt,
                options={"image_id": str(image_id)},
            ),
            router_model=router_model,
        )

    return _text_tool_response(
        tool=tool,
        confidence=confidence,
        rationale=rationale,
        prompt=prompt,
        arguments=arguments,
        router_model=router_model,
    )


def _text_tool_response(
    *,
    tool: IntentTool,
    confidence: IntentConfidence,
    rationale: str,
    prompt: str,
    arguments: dict,
    router_model: str | None,
) -> IntentClassifyResponse:
    if tool == IntentTool.DISCOVERY_LAB:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.DISCOVERY_LAB.value,
                creativity_level=_allowed(arguments.get("creativity_level"), {"conservative", "balanced", "wild"}, "balanced"),
                prompt=prompt,
            ),
            router_model=router_model,
        )
    if tool == IntentTool.LITERATURE_INTELLIGENCE:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.LITERATURE_INTELLIGENCE.value,
                prompt=prompt,
                options={
                    "focus_area": _allowed(
                        arguments.get("focus_area"),
                        {
                            "broad_overview",
                            "recent_evidence",
                            "contradictions",
                            "research_gaps",
                            "clinical_trials_landscape",
                            "gcc_kuwait_relevance",
                        },
                        "broad_overview",
                    )
                },
            ),
            router_model=router_model,
        )
    if tool == IntentTool.NOVELTY_RADAR:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.NOVELTY_RADAR.value,
                creativity_level=_allowed(arguments.get("strictness_level"), {"conservative", "balanced", "wild"}, "balanced"),
                prompt=prompt,
            ),
            router_model=router_model,
        )
    if tool == IntentTool.EXPERIMENT_DESIGNER:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.EXPERIMENT_DESIGNER.value,
                prompt=prompt,
                options={
                    "study_preference": _allowed(
                        arguments.get("study_preference"),
                        {"observational", "retrospective", "prospective", "pilot", "let_ai_choose"},
                        "let_ai_choose",
                    )
                },
            ),
            router_model=router_model,
        )
    if tool == IntentTool.REPORT_BUILDER:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.REPORT_BUILDER.value,
                prompt=prompt,
                options={
                    "report_type": _allowed(
                        arguments.get("report_type"),
                        {
                            "research_proposal",
                            "study_design_report",
                            "literature_intelligence_brief",
                            "novelty_assessment_report",
                            "executive_summary",
                            "conference_abstract",
                            "internal_research_memo",
                        },
                        "research_proposal",
                    )
                },
            ),
            router_model=router_model,
        )
    return _clarification_response(
        question="I can help, but I need to know which research workflow to use.",
        rationale=rationale,
        router_model=router_model,
    )


def _clarification_response(
    *,
    question: str,
    rationale: str,
    router_model: str | None,
    missing_inputs: list[str] | None = None,
) -> IntentClassifyResponse:
    return IntentClassifyResponse(
        intent=IntentTool.ASK_CLARIFICATION,
        confidence=IntentConfidence.LOW,
        rationale=rationale[:240],
        clarification_question=question[:500],
        missing_inputs=missing_inputs or [],
        suggested_run=None,
        router_model=router_model,
    )


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


async def _ensure_dataset_in_workspace(
    db: AsyncSession, *, workspace_id: UUID, dataset_id: UUID
) -> None:
    result = await db.execute(
        select(Dataset, File)
        .join(File, Dataset.file_id == File.id)
        .where(Dataset.id == dataset_id)
    )
    row = result.one_or_none()
    if row is None or row[1].workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")


async def _ensure_image_in_workspace(db: AsyncSession, *, workspace_id: UUID, image_id: UUID) -> None:
    result = await db.execute(
        select(Image, File).join(File, Image.file_id == File.id).where(Image.id == image_id)
    )
    row = result.one_or_none()
    if row is None or row[1].workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")


async def _ensure_file_in_workspace(db: AsyncSession, *, workspace_id: UUID, file_id: UUID) -> None:
    file_record = await db.get(File, file_id)
    if file_record is None or file_record.workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")


def _uuid_or_none(value: object) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(str(value))
    except ValueError:
        return None


def _allowed(value: object, allowed: set[str], default: str) -> str:
    text = str(value or "").strip()
    return text if text in allowed else default

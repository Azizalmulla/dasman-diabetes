from __future__ import annotations

import logging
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
from dasman.chat_threads import resolve_thread
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_read_workspace
from dasman.db.models.content import Dataset, File, Image, Message
from dasman.db.models.enums import AgentRunMode, FileKind
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.llm.prompts import PromptRegistry
from dasman.llm.registry import LLMRegistry, build_llm_registry
from dasman.memory.context_budgeter import ContextBudgeter
from dasman.memory.workspace_context import WorkspaceContextBuilder
from dasman.schemas.intent import (
    IntentClassifyRequest,
    IntentClassifyResponse,
    IntentConfidence,
    IntentAttachmentItem,
    IntentAttachmentType,
    IntentRunRequest,
    IntentTool,
)

router = APIRouter(prefix="/intent", tags=["intent"])
logger = logging.getLogger("dasman.intent")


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
    thread = await resolve_thread(
        db,
        workspace_id=workspace.id,
        user_id=current_user.id,
        chat_thread_id=payload.chat_thread_id,
    )
    if len(payload.prompt.strip()) > settings.max_agent_prompt_chars:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail=f"Prompt exceeds the configured limit of {settings.max_agent_prompt_chars} characters",
        )
    attachments = await _validated_attachments(
        db, payload=payload, workspace_id=workspace.id, settings=settings
    )
    memory_context = await WorkspaceContextBuilder(db).build(workspace.id)
    budgeter = ContextBudgeter(memory_context)
    resolved_prompt = budgeter.resolve_followup_prompt(payload.prompt)
    recent_chat = await _recent_thread_chat(db, workspace_id=workspace.id, chat_thread_id=thread.id)

    if payload.forced_tool is not None:
        response = await _response_for_forced_tool(
            db,
            payload=payload,
            workspace=workspace,
            attachments=attachments,
            resolved_prompt=resolved_prompt,
        )
    else:
        response = await _response_for_router(
            db,
            payload=payload,
            workspace=workspace,
            attachments=attachments,
            memory_context=memory_context,
            budgeter=budgeter,
            resolved_prompt=resolved_prompt,
            recent_chat=recent_chat,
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
            "memory_context_used": memory_context.get("research_state", {}).get("has_memory")
            is True,
            "prompt_was_resolved": resolved_prompt != payload.prompt.strip(),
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
    attachments: list[IntentAttachmentItem],
    memory_context: dict,
    budgeter: ContextBudgeter,
    resolved_prompt: str,
    recent_chat: list[dict],
    llm_registry: LLMRegistry,
    prompt_registry: PromptRegistry,
) -> IntentClassifyResponse:
    try:
        raw, router_model = await classify_intent(
            llm_registry=llm_registry,
            prompt_registry=prompt_registry,
            prompt=budgeter.for_intent_routing(
                original_user_prompt=payload.prompt,
                resolved_prompt=resolved_prompt,
                attachments=_attachment_metadata(attachments),
                recent_chat=recent_chat,
            ).prompt,
        )
        normalized = normalize_router_payload(raw, original_prompt=payload.prompt)
        if resolved_prompt != payload.prompt.strip():
            normalized["arguments"]["prompt"] = resolved_prompt
        execution_response = _response_for_router_execution_decision(
            normalized=normalized,
            payload=payload,
            attachments=attachments,
            router_model=router_model,
        )
        if execution_response is not None:
            return execution_response
        preflight_question = _preflight_question_for_deep_workflow(
            tool=normalized["tool"],
            prompt=payload.prompt,
            memory_context=memory_context,
            attachments=attachments,
        )
        if preflight_question:
            return _clarification_response(
                question=preflight_question,
                rationale="Deep research request needs a sharper scientific frame before running.",
                router_model=router_model,
                missing_inputs=["research_frame"],
                response_style=_response_style_for_tool(
                    IntentTool.ASK_CLARIFICATION,
                    payload.prompt,
                    attachments=attachments,
                ),
            )
    except (IntentRouterError, KeyError):
        return _clarification_response(
            question="I’m not sure which research workflow fits this request. Should I generate ideas, review literature, assess novelty, design a study, or write a report?",
            rationale="Router could not produce a valid workflow choice.",
            router_model=None,
        )
    except Exception:
        logger.exception("intent_router_provider_failed", extra={"workspace_id": str(workspace.id)})
        return _clarification_response(
            question="I could not route that request right now. Please try again or choose a tool from the sidebar.",
            rationale="Router provider call failed.",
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
        attachments=attachments,
        resolved_prompt=resolved_prompt,
        router_model=router_model,
    )


def _response_for_router_execution_decision(
    *,
    normalized: dict,
    payload: IntentClassifyRequest,
    attachments: list[IntentAttachmentItem],
    router_model: str | None,
) -> IntentClassifyResponse | None:
    tool = normalized["tool"]
    execution_timing = normalized.get("execution_timing") or "run_workflow_now"
    should_start_agent_run = normalized.get("should_start_agent_run") is True
    user_requested_no_full_workflow = normalized.get("user_requested_no_full_workflow") is True
    rationale = normalized["rationale"]

    if tool == IntentTool.CONVERSATIONAL_ANSWER or execution_timing == "answer_now":
        return IntentClassifyResponse(
            intent=IntentTool.CONVERSATIONAL_ANSWER,
            confidence=normalized["confidence"],
            rationale=rationale,
            execution_timing="answer_now",
            should_start_agent_run=False,
            user_requested_no_full_workflow=user_requested_no_full_workflow,
            response_style=_response_style_for_tool(
                IntentTool.CONVERSATIONAL_ANSWER,
                payload.prompt,
                attachments=attachments,
            ),
            suggested_run=None,
            router_model=router_model,
        )

    if tool == IntentTool.ASK_CLARIFICATION or execution_timing == "ask_first":
        question = str(normalized.get("arguments", {}).get("question") or "").strip()
        if not question:
            question = (
                "Before I run a full workflow, what direction should I prioritize: complication "
                "type, data modality, feasibility, novelty, or study design?"
            )
        return _clarification_response(
            question=question,
            rationale=rationale,
            router_model=router_model,
            response_style=_response_style_for_tool(
                IntentTool.ASK_CLARIFICATION,
                payload.prompt,
                attachments=attachments,
            ),
        )

    if not should_start_agent_run:
        return IntentClassifyResponse(
            intent=IntentTool.CONVERSATIONAL_ANSWER,
            confidence=normalized["confidence"],
            rationale=rationale,
            execution_timing="answer_now",
            should_start_agent_run=False,
            user_requested_no_full_workflow=user_requested_no_full_workflow,
            response_style=_response_style_for_tool(
                IntentTool.CONVERSATIONAL_ANSWER,
                payload.prompt,
                attachments=attachments,
            ),
            suggested_run=None,
            router_model=router_model,
        )
    return None


async def _response_for_forced_tool(
    db: AsyncSession,
    *,
    payload: IntentClassifyRequest,
    workspace: Workspace,
    attachments: list[IntentAttachmentItem],
    resolved_prompt: str,
) -> IntentClassifyResponse:
    arguments: dict = {"prompt": resolved_prompt}
    if payload.forced_tool == IntentTool.DISCOVERY_LAB and _asks_for_wild_testable(payload.prompt):
        arguments["creativity_level"] = "wild"
    return await _validated_response(
        db,
        workspace=workspace,
        payload=payload,
        tool=payload.forced_tool or IntentTool.ASK_CLARIFICATION,
        confidence=IntentConfidence.HIGH,
        rationale="Manual tool override.",
        arguments=arguments,
        attachments=attachments,
        resolved_prompt=resolved_prompt,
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
    attachments: list[IntentAttachmentItem],
    resolved_prompt: str,
    router_model: str | None,
) -> IntentClassifyResponse:
    if confidence == IntentConfidence.LOW and tool != IntentTool.ASK_CLARIFICATION:
        return _clarification_response(
            question="I can route this, but I need one clarification: do you want ideas, literature review, novelty checking, study design, or a report?",
            rationale=rationale,
            router_model=router_model,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
        )

    if tool == IntentTool.ASK_CLARIFICATION:
        question = str(arguments.get("question") or "").strip()
        return _clarification_response(
            question=question or "Which research workflow should I use for this request?",
            rationale=rationale,
            router_model=router_model,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
        )

    if tool == IntentTool.CONVERSATIONAL_ANSWER:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="answer_now",
            should_start_agent_run=False,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            suggested_run=None,
            router_model=router_model,
        )

    prompt = str(arguments.get("prompt") or resolved_prompt or payload.prompt).strip()
    if not prompt:
        return _clarification_response(
            question="What would you like the workstation to work on?",
            rationale=rationale,
            router_model=router_model,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
        )

    if tool == IntentTool.DATASET_EXPLORER:
        dataset_attachments = [item for item in attachments if item.type == IntentAttachmentType.DATASET]
        if len(dataset_attachments) > 1:
            return _clarification_response(
                question="You attached multiple datasets. Which one should Dataset Explorer analyze?",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["dataset_selection"],
                response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            )
        dataset_id = (
            dataset_attachments[0].id
            if dataset_attachments
            else payload.attached.dataset_id
            or _uuid_or_none(arguments.get("dataset_id"))
        )
        if dataset_id is None:
            return _clarification_response(
                question="This looks like a dataset request. Please attach or select a dataset before I run Dataset Explorer.",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["dataset"],
                response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            )
        await _ensure_dataset_in_workspace(db, workspace_id=workspace.id, dataset_id=dataset_id)
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.DATASET_EXPLORER.value,
                prompt=prompt,
                options=_memory_options(
                    payload.prompt,
                    prompt,
                    {"dataset_id": str(dataset_id), "dataset_ids": [str(dataset_id)]},
                ),
            ),
            router_model=router_model,
        )

    if tool == IntentTool.IMAGING_ASSISTANT:
        image_attachments = [item for item in attachments if item.type == IntentAttachmentType.IMAGE]
        image_ids = [item.id for item in image_attachments]
        image_id = payload.attached.image_id or _uuid_or_none(arguments.get("image_id"))
        if image_id and image_id not in image_ids:
            await _ensure_image_in_workspace(db, workspace_id=workspace.id, image_id=image_id)
            image_ids = [image_id]
        if not image_ids:
            return _clarification_response(
                question="This looks like an image request. Please attach or select an image before I run Imaging Assistant.",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["image"],
                response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            )
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.IMAGING_ASSISTANT.value,
                prompt=prompt,
                options=_memory_options(
                    payload.prompt,
                    prompt,
                    {"image_ids": [str(image_id) for image_id in image_ids]},
                ),
            ),
            router_model=router_model,
        )

    if tool == IntentTool.PDF_INTELLIGENCE:
        file_attachments = [
            item
            for item in attachments
            if item.type in {IntentAttachmentType.PDF, IntentAttachmentType.OTHER}
        ]
        file_ids = [item.id for item in file_attachments]
        file_id = payload.attached.file_id or _uuid_or_none(arguments.get("file_id"))
        if file_id and file_id not in file_ids:
            await _ensure_input_file_in_workspace(db, workspace_id=workspace.id, file_id=file_id)
            file_ids = [file_id]
        if not file_ids:
            return _clarification_response(
                question="Please attach one or more PDFs, documents, or text files before I run file intelligence.",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["file"],
                response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            )
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.PDF_INTELLIGENCE.value,
                prompt=prompt,
                options=_memory_options(
                    payload.prompt,
                    prompt,
                    {"file_ids": [str(file_id) for file_id in file_ids]},
                ),
            ),
            router_model=router_model,
        )

    if tool == IntentTool.COMBINED_ATTACHMENT_INTELLIGENCE:
        file_ids = [
            item.id
            for item in attachments
            if item.type in {IntentAttachmentType.PDF, IntentAttachmentType.OTHER}
        ]
        image_ids = [item.id for item in attachments if item.type == IntentAttachmentType.IMAGE]
        dataset_ids = [item.id for item in attachments if item.type == IntentAttachmentType.DATASET]
        if not file_ids and not image_ids and not dataset_ids:
            return _clarification_response(
                question="Please attach files, images, or datasets before I run combined attachment analysis.",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["attachments"],
                response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            )
        if len({item.type for item in attachments}) < 2 and len(attachments) < 2:
            return _clarification_response(
                question="For combined analysis, please attach multiple files or use a specific workflow for this single attachment.",
                rationale=rationale,
                router_model=router_model,
                missing_inputs=["multiple_attachments"],
                response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            )
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, payload.prompt, attachments=attachments),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE.value,
                prompt=prompt,
                options=_memory_options(
                    payload.prompt,
                    prompt,
                    {
                        "file_ids": [str(file_id) for file_id in file_ids],
                        "image_ids": [str(image_id) for image_id in image_ids],
                        "dataset_ids": [str(dataset_id) for dataset_id in dataset_ids],
                    },
                ),
            ),
            router_model=router_model,
        )

    return _text_tool_response(
        tool=tool,
        confidence=confidence,
        rationale=rationale,
        prompt=prompt,
        original_prompt=payload.prompt,
        arguments=arguments,
        router_model=router_model,
    )


def _text_tool_response(
    *,
    tool: IntentTool,
    confidence: IntentConfidence,
    rationale: str,
    prompt: str,
    original_prompt: str,
    arguments: dict,
    router_model: str | None,
) -> IntentClassifyResponse:
    if tool == IntentTool.DISCOVERY_LAB:
        creativity_level = _allowed(
            arguments.get("creativity_level"),
            {"conservative", "balanced", "wild"},
            _creativity_level_for_prompt(original_prompt),
        )
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, original_prompt, attachments=[]),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.DISCOVERY_LAB.value,
                creativity_level=creativity_level,
                prompt=prompt,
                options=_memory_options(original_prompt, prompt),
            ),
            router_model=router_model,
        )
    if tool == IntentTool.LITERATURE_INTELLIGENCE:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, original_prompt, attachments=[]),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.LITERATURE_INTELLIGENCE.value,
                prompt=prompt,
                options=_memory_options(
                    original_prompt,
                    prompt,
                    {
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
            ),
            router_model=router_model,
        )
    if tool == IntentTool.NOVELTY_RADAR:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, original_prompt, attachments=[]),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.NOVELTY_RADAR.value,
                creativity_level=_allowed(arguments.get("strictness_level"), {"conservative", "balanced", "wild"}, "balanced"),
                prompt=prompt,
                options=_memory_options(original_prompt, prompt),
            ),
            router_model=router_model,
        )
    if tool == IntentTool.EXPERIMENT_DESIGNER:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, original_prompt, attachments=[]),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.EXPERIMENT_DESIGNER.value,
                prompt=prompt,
                options=_memory_options(
                    original_prompt,
                    prompt,
                    {
                        "study_preference": _allowed(
                            arguments.get("study_preference"),
                            {"observational", "retrospective", "prospective", "pilot", "let_ai_choose"},
                            "let_ai_choose",
                        )
                    },
                ),
            ),
            router_model=router_model,
        )
    if tool == IntentTool.REPORT_BUILDER:
        return IntentClassifyResponse(
            intent=tool,
            confidence=confidence,
            rationale=rationale,
            execution_timing="run_workflow_now",
            should_start_agent_run=True,
            user_requested_no_full_workflow=False,
            response_style=_response_style_for_tool(tool, original_prompt, attachments=[]),
            suggested_run=IntentRunRequest(
                mode=AgentRunMode.REPORT_BUILDER.value,
                prompt=prompt,
                options=_memory_options(
                    original_prompt,
                    prompt,
                    {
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
            ),
            router_model=router_model,
        )
    return _clarification_response(
        question="I can help, but I need to know which research workflow to use.",
        rationale=rationale,
        router_model=router_model,
        response_style=_response_style_for_tool(tool, original_prompt, attachments=[]),
    )


def _clarification_response(
    *,
    question: str,
    rationale: str,
    router_model: str | None,
    response_style: dict | None = None,
    missing_inputs: list[str] | None = None,
) -> IntentClassifyResponse:
    return IntentClassifyResponse(
        intent=IntentTool.ASK_CLARIFICATION,
        confidence=IntentConfidence.LOW,
        rationale=rationale[:240],
        execution_timing="ask_first",
        should_start_agent_run=False,
        user_requested_no_full_workflow=False,
        response_style=response_style or {"mode": "clarifying_question", "depth": "short"},
        clarification_question=question[:500],
        missing_inputs=missing_inputs or [],
        suggested_run=None,
        router_model=router_model,
    )


def _should_route_conversational(prompt: str, attachments: list[IntentAttachmentItem]) -> bool:
    text = prompt.strip().lower()
    conversational_prefixes = (
        "explain ",
        "what does ",
        "what is ",
        "what are ",
        "why is ",
        "why does ",
        "how should i ",
        "what should i ",
        "make this ",
        "summarize this",
        "summarise this",
        "shorten ",
        "clarify ",
        "quickly ",
        "briefly ",
        "just ",
    )
    conversational_phrases = (
        "in simple terms",
        "quick answer",
        "short answer",
        "just answer",
        "don't run",
        "do not run",
        "no full workflow",
        "make it shorter",
        "make this shorter",
        "what should i do next",
        "why is this hypothesis interesting",
        "what am i looking at",
        "what does this attached",
        "what does this image",
        "what is this image",
        "summarize this figure",
        "summarise this figure",
        "key findings",
        "what method",
        "what are the limitations",
    )
    if text.startswith(conversational_prefixes) or any(phrase in text for phrase in conversational_phrases):
        return True
    if attachments and any(
        word in text
        for word in {
            "what",
            "explain",
            "summarize",
            "summarise",
            "short",
            "key",
            "method",
            "limitations",
            "figure",
            "chart",
            "image",
            "paper",
            "see",
            "show",
            "looking at",
        }
    ):
        deep_workflow_terms = {
            "full analysis",
            "formal analysis",
            "structured analysis",
            "research brief",
            "study design",
            "novelty",
            "proposal",
            "hypothesis generation",
        }
        return not any(term in text for term in deep_workflow_terms)
    return False


def _preflight_question_for_deep_workflow(
    *,
    tool: IntentTool,
    prompt: str,
    memory_context: dict,
    attachments: list[IntentAttachmentItem],
) -> str | None:
    if tool not in {
        IntentTool.DISCOVERY_LAB,
        IntentTool.EXPERIMENT_DESIGNER,
        IntentTool.REPORT_BUILDER,
    }:
        return None
    if attachments or memory_context.get("research_state", {}).get("has_memory") is True:
        return None
    text = prompt.strip().lower()
    if len(text) > 140 and _specificity_score(text) >= 3:
        return None
    vague_research_terms = {
        "research idea",
        "new idea",
        "diabetes idea",
        "find something",
        "give me an idea",
        "make a study",
        "write a proposal",
        "help me research",
    }
    if not any(term in text for term in vague_research_terms) and _specificity_score(text) >= 2:
        return None
    return (
        "I can do that, but I need a sharper research frame first: which complication or data "
        "modality should I prioritize, and should the idea be conservative/feasible or more "
        "outside-the-box?"
    )


def _specificity_score(text: str) -> int:
    groups = [
        {"kuwait", "gcc", "ramadan", "arab", "dasman"},
        {"cgm", "glucose variability", "hba1c", "lab", "labs", "albumin", "egfr"},
        {"retina", "retinopathy", "kidney", "nephropathy", "neuropathy", "cardiovascular"},
        {"imaging", "oct", "octa", "fundus", "mri", "histology"},
        {"cohort", "prospective", "retrospective", "pilot", "trial"},
    ]
    return sum(1 for group in groups if any(term in text for term in group))


def _response_style_for_tool(
    tool: IntentTool,
    prompt: str,
    *,
    attachments: list[IntentAttachmentItem],
) -> dict[str, str]:
    text = prompt.strip().lower()
    if tool == IntentTool.CONVERSATIONAL_ANSWER:
        if _asks_for_wild_testable(text):
            return {"mode": "wild_testable", "response_kind": "wild_testable", "depth": "focused", "presentation": "chat"}
        if any(item.type == IntentAttachmentType.IMAGE for item in attachments):
            return {"mode": "quick_image_explanation", "response_kind": "image_pdf_dataset_chat", "depth": "short", "presentation": "chat"}
        if any(item.type in {IntentAttachmentType.PDF, IntentAttachmentType.OTHER} for item in attachments):
            return {"mode": "file_summary_or_question", "response_kind": "image_pdf_dataset_chat", "depth": "concise", "presentation": "chat"}
        if any(item.type == IntentAttachmentType.DATASET for item in attachments):
            return {"mode": "dataset_profile_answer", "response_kind": "image_pdf_dataset_chat", "depth": "concise", "presentation": "chat"}
        if any(term in text for term in {"critique", "stress-test", "stress test", "weakness", "flaw", "fix"}):
            return {"mode": "critique", "response_kind": "critique", "depth": "focused", "presentation": "chat"}
        if any(term in text for term in {"compare", "choose", "pick", "best direction", "top direction", "preflight", "before i run", "before running", "what should i do next"}):
            return {"mode": "strategic_preflight", "response_kind": "strategic_preflight", "depth": "focused", "presentation": "chat"}
        if any(term in text for term in {"brainstorm", "ideas", "directions", "candidates", "options"}):
            return {"mode": "brainstorm", "response_kind": "brainstorm", "depth": "focused", "presentation": "chat"}
        if any(term in text for term in {"briefly", "quick", "short", "simple terms"}):
            return {"mode": "quick_answer", "response_kind": "quick_answer", "depth": "short", "presentation": "chat"}
        return {"mode": "adaptive_chat", "response_kind": "conversational", "depth": "adaptive", "presentation": "chat"}
    if tool == IntentTool.ASK_CLARIFICATION:
        return {"mode": "clarifying_question", "response_kind": "quick_answer", "depth": "short", "presentation": "chat"}
    if tool == IntentTool.DISCOVERY_LAB:
        if _asks_for_wild_testable(text):
            return {"mode": "wild_testable_discovery", "depth": "deep", "presentation": "brief"}
        return {"mode": "creative_execution_brief", "depth": "deep", "presentation": "brief"}
    if tool == IntentTool.NOVELTY_RADAR:
        return {"mode": "critical_novelty_assessment", "depth": "focused", "presentation": "brief"}
    if tool == IntentTool.EXPERIMENT_DESIGNER:
        return {"mode": "study_design_blueprint", "depth": "deep", "presentation": "brief"}
    if tool == IntentTool.REPORT_BUILDER:
        return {"mode": "polished_research_output", "depth": "deep", "presentation": "brief"}
    return {"mode": "structured_workflow", "depth": "focused", "presentation": "brief"}


async def _recent_thread_chat(
    db: AsyncSession, *, workspace_id: UUID, chat_thread_id: UUID
) -> list[dict]:
    result = await db.execute(
        select(Message)
        .where(Message.workspace_id == workspace_id, Message.chat_thread_id == chat_thread_id)
        .order_by(Message.created_at.desc())
        .limit(8)
    )
    return [
        {"role": message.role.value, "content": message.content_md[:800]}
        for message in reversed(list(result.scalars()))
    ]


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


async def _validated_attachments(
    db: AsyncSession,
    *,
    payload: IntentClassifyRequest,
    workspace_id: UUID,
    settings: Settings,
) -> list[IntentAttachmentItem]:
    attachments = list(payload.attached.attachments)
    if not attachments:
        attachments = await _legacy_attachment_items(db, payload=payload, workspace_id=workspace_id)
    if len(attachments) > settings.chat_attachment_max_count:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"Too many attachments. Maximum is {settings.chat_attachment_max_count}.",
        )
    total_size = sum(item.size_bytes for item in attachments)
    if total_size > settings.chat_attachment_max_total_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Attached files exceed the total upload size limit.",
        )
    for attachment in attachments:
        if attachment.type == IntentAttachmentType.DATASET:
            await _ensure_dataset_in_workspace(
                db, workspace_id=workspace_id, dataset_id=attachment.id
            )
        elif attachment.type == IntentAttachmentType.IMAGE:
            await _ensure_image_in_workspace(db, workspace_id=workspace_id, image_id=attachment.id)
        elif attachment.type in {IntentAttachmentType.PDF, IntentAttachmentType.OTHER}:
            await _ensure_input_file_in_workspace(
                db, workspace_id=workspace_id, file_id=attachment.id
            )
        else:
            await _ensure_file_in_workspace(db, workspace_id=workspace_id, file_id=attachment.id)
    return attachments


async def _legacy_attachment_items(
    db: AsyncSession,
    *,
    payload: IntentClassifyRequest,
    workspace_id: UUID,
) -> list[IntentAttachmentItem]:
    if payload.attached.dataset_id:
        result = await db.execute(
            select(Dataset, File)
            .join(File, Dataset.file_id == File.id)
            .where(Dataset.id == payload.attached.dataset_id)
        )
        row = result.one_or_none()
        if row is None or row[1].workspace_id != workspace_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
        dataset, file_record = row
        return [
            IntentAttachmentItem(
                id=dataset.id,
                type=IntentAttachmentType.DATASET,
                filename=str(dataset.schema_json.get("filename") or "dataset"),
                mime=file_record.mime,
                size_bytes=file_record.size_bytes,
                file_id=file_record.id,
            )
        ]
    if payload.attached.image_id:
        result = await db.execute(
            select(Image, File)
            .join(File, Image.file_id == File.id)
            .where(Image.id == payload.attached.image_id)
        )
        row = result.one_or_none()
        if row is None or row[1].workspace_id != workspace_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
        image, file_record = row
        return [
            IntentAttachmentItem(
                id=image.id,
                type=IntentAttachmentType.IMAGE,
                filename=str(image.metadata_json.get("filename") or "image"),
                mime=file_record.mime,
                size_bytes=file_record.size_bytes,
                file_id=file_record.id,
            )
        ]
    if payload.attached.file_id:
        file_record = await db.get(File, payload.attached.file_id)
        if file_record is None or file_record.workspace_id != workspace_id:
            raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
        return [
            IntentAttachmentItem(
                id=file_record.id,
                type=IntentAttachmentType.PDF
                if file_record.mime == "application/pdf"
                else IntentAttachmentType.OTHER,
                filename=_filename_from_storage_uri(file_record.storage_uri),
                mime=file_record.mime,
                size_bytes=file_record.size_bytes,
                file_id=file_record.id,
            )
        ]
    return []


def _attachment_metadata(attachments: list[IntentAttachmentItem]) -> list[dict[str, object]]:
    return [
        {
            "id": str(item.id),
            "type": item.type.value,
            "filename": item.filename,
            "mime": item.mime,
            "size_bytes": item.size_bytes,
            "file_id": str(item.file_id) if item.file_id else None,
        }
        for item in attachments
    ]


def _memory_options(
    original_prompt: str,
    resolved_prompt: str,
    existing: dict[str, object] | None = None,
) -> dict[str, object]:
    options: dict[str, object] = dict(existing or {})
    options["original_user_prompt"] = original_prompt.strip()
    options["resolved_prompt"] = resolved_prompt.strip()
    options["prompt_was_resolved"] = original_prompt.strip() != resolved_prompt.strip()
    options.setdefault("response_style", {"mode": "adaptive_workflow", "depth": "adaptive"})
    return options


def _should_route_combined(prompt: str, attachments: list[IntentAttachmentItem]) -> bool:
    if len(attachments) < 2:
        return False
    attachment_types = {item.type for item in attachments}
    if len(attachment_types) < 2 and len(attachments) < 2:
        return False
    text = prompt.lower()
    broad_terms = {
        "analyze",
        "compare",
        "summarize",
        "summary",
        "connect",
        "synthesize",
        "together",
        "everything",
        "all attached",
        "all attachments",
        "learn from",
        "research ideas",
        "what can we learn",
    }
    specific_image_terms = {"image", "images", "scan", "photo", "retina"}
    specific_pdf_terms = {"pdf", "paper", "document", "manuscript", "report"}
    specific_dataset_terms = {"dataset", "csv", "excel", "spreadsheet", "columns"}
    if (
        any(term in text for term in specific_image_terms)
        and not any(term in text for term in specific_pdf_terms | specific_dataset_terms)
    ):
        return False
    if (
        any(term in text for term in specific_pdf_terms)
        and not any(term in text for term in specific_image_terms | specific_dataset_terms)
    ):
        return False
    if (
        any(term in text for term in specific_dataset_terms)
        and not any(term in text for term in specific_image_terms | specific_pdf_terms)
    ):
        return False
    return any(term in text for term in broad_terms)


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


async def _ensure_input_file_in_workspace(
    db: AsyncSession, *, workspace_id: UUID, file_id: UUID
) -> None:
    file_record = await db.get(File, file_id)
    if (
        file_record is None
        or file_record.workspace_id != workspace_id
        or file_record.kind != FileKind.RESEARCH_FILE
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")


async def _ensure_pdf_in_workspace(db: AsyncSession, *, workspace_id: UUID, file_id: UUID) -> None:
    file_record = await db.get(File, file_id)
    if (
        file_record is None
        or file_record.workspace_id != workspace_id
        or file_record.kind != FileKind.RESEARCH_FILE
        or file_record.mime not in {"application/pdf", "application/octet-stream"}
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="PDF not found")


def _filename_from_storage_uri(storage_uri: str) -> str:
    name = storage_uri.rsplit("/", 1)[-1]
    parts = name.split("-", 1)
    return parts[1] if len(parts) == 2 else name


def _uuid_or_none(value: object) -> UUID | None:
    if value is None:
        return None
    try:
        return UUID(str(value))
    except (TypeError, ValueError):
        return None


def _allowed(value: object, allowed: set[str], default: str) -> str:
    text = str(value or "").strip()
    return text if text in allowed else default


def _creativity_level_for_prompt(prompt: str) -> str:
    return "wild" if _asks_for_wild_testable(prompt.lower()) else "balanced"


def _asks_for_wild_testable(text: str) -> bool:
    return (
        any(
            term in text
            for term in {"wild", "outside the box", "out-of-the-box", "bold", "novel", "new"}
        )
        and any(
            term in text
            for term in {
                "testable",
                "falsifiable",
                "validate",
                "validation",
                "hypothesis",
                "idea",
                "discover",
            }
        )
    )

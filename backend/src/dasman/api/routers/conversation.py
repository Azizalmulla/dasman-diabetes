from __future__ import annotations

import json
import logging
import re
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
from fastapi.responses import StreamingResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.api.routers.messages import get_workspace_for_message_route, message_out
from dasman.chat_threads import resolve_thread, touch_thread_with_prompt
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace
from dasman.datasets.profiler import dataset_profile_for_llm
from dasman.db.models.content import Dataset, File, Image, Message
from dasman.db.models.enums import DatasetStatus, FileKind, MessageRole
from dasman.db.models.user import User
from dasman.db.session import get_db_session
from dasman.llm.provider import LLMFileInput, LLMImageInput, LLMMessage
from dasman.llm.registry import LLMRegistry, build_llm_registry
from dasman.memory.context_budgeter import ContextBudgeter
from dasman.memory.workspace_context import WorkspaceContextBuilder
from dasman.schemas.conversation import (
    ConversationalAnswerRequest,
    ConversationalAnswerResponse,
    StructuredResponse,
)
from dasman.schemas.intent import IntentAttachmentItem, IntentAttachmentType
from dasman.storage.local import local_path_from_storage_uri

router = APIRouter(tags=["conversation"])
logger = logging.getLogger("dasman.conversation")


def get_llm_registry(settings: Settings = Depends(get_settings)) -> LLMRegistry:
    return build_llm_registry(settings)


@router.post(
    "/workspaces/{workspace_id}/conversation/answer",
    response_model=ConversationalAnswerResponse,
)
async def create_conversational_answer(
    workspace_id: UUID,
    payload: ConversationalAnswerRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    llm_registry: LLMRegistry = Depends(get_llm_registry),
) -> ConversationalAnswerResponse:
    workspace = await get_workspace_for_message_route(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    attachments = await _validated_attachments(db, workspace_id=workspace_id, payload=payload)
    thread = await resolve_thread(
        db,
        workspace_id=workspace_id,
        user_id=current_user.id,
        chat_thread_id=payload.chat_thread_id,
    )
    memory_context = await WorkspaceContextBuilder(db).build(workspace_id)
    resolved_prompt = ContextBudgeter(memory_context).resolve_followup_prompt(payload.prompt)
    recent_messages = await _recent_messages(
        db, workspace_id=workspace_id, chat_thread_id=thread.id
    )
    attachment_context = await _attachment_context(
        db,
        workspace_id=workspace_id,
        attachments=attachments,
        settings=settings,
    )

    user_message = Message(
        workspace_id=workspace_id,
        author_id=current_user.id,
        chat_thread_id=thread.id,
        role=MessageRole.USER,
        content_md=payload.prompt.strip(),
    )
    db.add(user_message)
    await db.flush()
    await touch_thread_with_prompt(db, thread=thread, prompt=payload.prompt)

    try:
        response_style = _response_style_for_prompt(payload.prompt, attachments)
        completion = await _complete_conversational_answer(
            llm_registry=llm_registry,
            prompt=resolved_prompt,
            memory_context=memory_context,
            recent_messages=recent_messages,
            attachment_context=attachment_context,
            settings=settings,
            response_style=response_style,
        )
        content_md = _structured_content_or_fallback(
            completion.content,
            response_kind=str(response_style.get("response_kind") or "conversational"),
        )
    except Exception:
        logger.exception(
            "conversational_answer_failed",
            extra={"workspace_id": str(workspace_id), "user_id": str(current_user.id)},
        )
        content_md = _fallback_structured_content(
            "I could not answer that safely right now. Please try again or use a structured workflow.",
            response_kind="quick_answer",
        )

    assistant_message = Message(
        workspace_id=workspace_id,
        author_id=None,
        chat_thread_id=thread.id,
        role=MessageRole.ASSISTANT,
        content_md=content_md,
    )
    db.add(assistant_message)
    await db.flush()
    await write_audit_log(
        db,
        action="conversation.answer",
        actor_kind="system",
        actor_user_id=current_user.id,
        entity_type="message",
        entity_id=assistant_message.id,
        metadata={
            "workspace_id": str(workspace_id),
            "attachment_count": len(attachments),
            "used_files": bool(attachment_context["files"]),
            "used_images": bool(attachment_context["images"]),
            "used_dataset_profiles": bool(attachment_context["dataset_profiles"]),
        },
        request=request,
    )
    await db.commit()
    await db.refresh(assistant_message)
    return ConversationalAnswerResponse(message=message_out(assistant_message))


@router.post("/workspaces/{workspace_id}/conversation/answer/stream")
async def stream_conversational_answer(
    workspace_id: UUID,
    payload: ConversationalAnswerRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    llm_registry: LLMRegistry = Depends(get_llm_registry),
) -> StreamingResponse:
    workspace = await get_workspace_for_message_route(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    attachments = await _validated_attachments(db, workspace_id=workspace_id, payload=payload)
    thread = await resolve_thread(
        db,
        workspace_id=workspace_id,
        user_id=current_user.id,
        chat_thread_id=payload.chat_thread_id,
    )
    memory_context = await WorkspaceContextBuilder(db).build(workspace_id)
    resolved_prompt = ContextBudgeter(memory_context).resolve_followup_prompt(payload.prompt)
    recent_messages = await _recent_messages(
        db, workspace_id=workspace_id, chat_thread_id=thread.id
    )
    attachment_context = await _attachment_context(
        db,
        workspace_id=workspace_id,
        attachments=attachments,
        settings=settings,
    )

    user_message = Message(
        workspace_id=workspace_id,
        author_id=current_user.id,
        chat_thread_id=thread.id,
        role=MessageRole.USER,
        content_md=payload.prompt.strip(),
    )
    db.add(user_message)
    await db.flush()
    await touch_thread_with_prompt(db, thread=thread, prompt=payload.prompt)
    await db.commit()

    async def event_generator():
        content_parts: list[str] = []
        try:
            async for delta in _stream_conversational_answer(
                llm_registry=llm_registry,
                prompt=resolved_prompt,
                memory_context=memory_context,
                recent_messages=recent_messages,
                attachment_context=attachment_context,
                settings=settings,
                response_style=_response_style_for_prompt(payload.prompt, attachments),
            ):
                content_parts.append(delta)
                yield _sse_event("answer.delta", {"delta": delta})
            response_style = _response_style_for_prompt(payload.prompt, attachments)
            content_md = _structured_content_or_fallback(
                "".join(content_parts).strip(),
                response_kind=str(response_style.get("response_kind") or "conversational"),
            )
            if not content_md:
                content_md = _fallback_structured_content(
                    "I could not answer that safely right now. Please try again or use a structured workflow.",
                    response_kind="quick_answer",
                )
        except Exception:
            logger.exception(
                "conversational_answer_stream_failed",
                extra={"workspace_id": str(workspace_id), "user_id": str(current_user.id)},
            )
            content_md = _fallback_structured_content(
                "I could not answer that safely right now. Please try again or use a structured workflow.",
                response_kind="quick_answer",
            )
            yield _sse_event(
                "answer.error",
                {"error": "I could not answer that safely right now. Please try again or use a structured workflow."},
            )

        assistant_message = Message(
            workspace_id=workspace_id,
            author_id=None,
            chat_thread_id=thread.id,
            role=MessageRole.ASSISTANT,
            content_md=content_md,
        )
        db.add(assistant_message)
        await db.flush()
        await write_audit_log(
            db,
            action="conversation.answer",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="message",
            entity_id=assistant_message.id,
            metadata={
                "workspace_id": str(workspace_id),
                "attachment_count": len(attachments),
                "used_files": bool(attachment_context["files"]),
                "used_images": bool(attachment_context["images"]),
                "used_dataset_profiles": bool(attachment_context["dataset_profiles"]),
                "streamed": True,
            },
            request=request,
        )
        await db.commit()
        await db.refresh(assistant_message)
        yield _sse_event("answer.completed", {"message": message_out(assistant_message).model_dump(mode="json")})

    return StreamingResponse(event_generator(), media_type="text/event-stream")


async def _complete_conversational_answer(
    *,
    llm_registry: LLMRegistry,
    prompt: str,
    memory_context: dict,
    recent_messages: list[dict],
    attachment_context: dict,
    settings: Settings,
    response_style: dict,
):
    user_payload = {
        "user_question": prompt,
        "response_style": response_style,
        "workspace_memory": _compact_json(memory_context, max_chars=4000),
        "recent_chat": recent_messages,
        "dataset_profiles": attachment_context["dataset_profiles"],
        "attachment_metadata": attachment_context["metadata"],
        "constraints": {
            "raw_dataset_rows_included": False,
            "no_diagnosis": True,
            "no_treatment_advice": True,
            "cite_only_available_sources_or_files": True,
        },
    }
    user_prompt = _compact_json(user_payload, max_chars=settings.max_llm_payload_chars)
    if attachment_context["files"] or attachment_context["images"]:
        return await llm_registry.provider.complete_with_attachments(
            model=llm_registry.models.main,
            system_prompt=CONVERSATIONAL_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            files=attachment_context["files"],
            images=attachment_context["images"],
            response_format="json",
            model_role="main",
        )
    return await llm_registry.provider.complete(
        model=llm_registry.models.main,
        messages=[
            LLMMessage(role="system", content=CONVERSATIONAL_SYSTEM_PROMPT),
            LLMMessage(role="user", content=user_prompt),
        ],
        response_format="json",
        temperature=0.2,
        model_role="main",
    )


async def _stream_conversational_answer(
    *,
    llm_registry: LLMRegistry,
    prompt: str,
    memory_context: dict,
    recent_messages: list[dict],
    attachment_context: dict,
    settings: Settings,
    response_style: dict,
):
    user_payload = {
        "user_question": prompt,
        "response_style": response_style,
        "workspace_memory": _compact_json(memory_context, max_chars=4000),
        "recent_chat": recent_messages,
        "dataset_profiles": attachment_context["dataset_profiles"],
        "attachment_metadata": attachment_context["metadata"],
        "constraints": {
            "raw_dataset_rows_included": False,
            "no_diagnosis": True,
            "no_treatment_advice": True,
            "cite_only_available_sources_or_files": True,
        },
    }
    user_prompt = _compact_json(user_payload, max_chars=settings.max_llm_payload_chars)
    if attachment_context["files"] or attachment_context["images"]:
        async for delta in llm_registry.provider.stream_complete_with_attachments(
            model=llm_registry.models.main,
            system_prompt=CONVERSATIONAL_SYSTEM_PROMPT,
            user_prompt=user_prompt,
            files=attachment_context["files"],
            images=attachment_context["images"],
            model_role="main",
        ):
            yield delta
        return
    async for delta in llm_registry.provider.stream_complete(
        model=llm_registry.models.main,
        messages=[
            LLMMessage(role="system", content=CONVERSATIONAL_SYSTEM_PROMPT),
            LLMMessage(role="user", content=user_prompt),
        ],
        temperature=0.2,
        model_role="main",
    ):
        yield delta


async def _validated_attachments(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    payload: ConversationalAnswerRequest,
) -> list[IntentAttachmentItem]:
    attachments = list(payload.attached.attachments)
    for attachment in attachments:
        if attachment.type == IntentAttachmentType.DATASET:
            await _ensure_dataset(db, workspace_id=workspace_id, dataset_id=attachment.id)
        elif attachment.type == IntentAttachmentType.IMAGE:
            await _ensure_image(db, workspace_id=workspace_id, image_id=attachment.id)
        elif attachment.type in {IntentAttachmentType.PDF, IntentAttachmentType.OTHER}:
            file_id = attachment.file_id or attachment.id
            await _ensure_file(db, workspace_id=workspace_id, file_id=file_id)
    return attachments


async def _attachment_context(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    attachments: list[IntentAttachmentItem],
    settings: Settings,
) -> dict:
    files: list[LLMFileInput] = []
    images: list[LLMImageInput] = []
    dataset_profiles: list[dict] = []
    metadata: list[dict] = []
    for attachment in attachments:
        if attachment.type == IntentAttachmentType.DATASET:
            dataset, file_record = await _ensure_dataset(
                db, workspace_id=workspace_id, dataset_id=attachment.id
            )
            if dataset.status == DatasetStatus.PROFILED and dataset.profile_json:
                profile = dataset_profile_for_llm(dataset.profile_json)
                dataset_profiles.append(
                    {
                        "dataset_id": str(dataset.id),
                        "file_id": str(file_record.id),
                        "filename": dataset.schema_json.get("filename"),
                        "profile": profile,
                        "raw_rows_included": False,
                    }
                )
            metadata.append(_metadata(attachment, raw_content_included=False))
        elif attachment.type == IntentAttachmentType.IMAGE:
            image, file_record = await _ensure_image(
                db, workspace_id=workspace_id, image_id=attachment.id
            )
            images.append(
                LLMImageInput(
                    path=local_path_from_storage_uri(
                        storage_root=settings.local_storage_root,
                        storage_uri=file_record.storage_uri,
                    ),
                    mime=file_record.mime,
                    filename=image.metadata_json.get("filename"),
                )
            )
            metadata.append(_metadata(attachment, raw_content_included=False))
        elif attachment.type in {IntentAttachmentType.PDF, IntentAttachmentType.OTHER}:
            file_id = attachment.file_id or attachment.id
            file_record = await _ensure_file(db, workspace_id=workspace_id, file_id=file_id)
            files.append(
                LLMFileInput(
                    path=local_path_from_storage_uri(
                        storage_root=settings.local_storage_root,
                        storage_uri=file_record.storage_uri,
                    ),
                    filename=attachment.filename,
                    mime=file_record.mime,
                )
            )
            metadata.append(_metadata(attachment, raw_content_included=False))
    return {
        "files": files,
        "images": images,
        "dataset_profiles": dataset_profiles,
        "metadata": metadata,
    }


async def _recent_messages(
    db: AsyncSession, *, workspace_id: UUID, chat_thread_id: UUID
) -> list[dict]:
    result = await db.execute(
        select(Message)
        .where(Message.workspace_id == workspace_id, Message.chat_thread_id == chat_thread_id)
        .order_by(Message.created_at.desc())
        .limit(8)
    )
    return [
        {
            "role": message.role.value,
            "content": message.content_md[:1200],
        }
        for message in reversed(list(result.scalars()))
    ]


async def _ensure_dataset(
    db: AsyncSession, *, workspace_id: UUID, dataset_id: UUID
) -> tuple[Dataset, File]:
    result = await db.execute(
        select(Dataset, File).join(File, Dataset.file_id == File.id).where(Dataset.id == dataset_id)
    )
    row = result.one_or_none()
    if row is None or row[1].workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return row


async def _ensure_image(db: AsyncSession, *, workspace_id: UUID, image_id: UUID) -> tuple[Image, File]:
    result = await db.execute(
        select(Image, File).join(File, Image.file_id == File.id).where(Image.id == image_id)
    )
    row = result.one_or_none()
    if row is None or row[1].workspace_id != workspace_id:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    return row


async def _ensure_file(db: AsyncSession, *, workspace_id: UUID, file_id: UUID) -> File:
    file_record = await db.get(File, file_id)
    if (
        file_record is None
        or file_record.workspace_id != workspace_id
        or file_record.kind != FileKind.RESEARCH_FILE
    ):
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="File not found")
    return file_record


def _metadata(attachment: IntentAttachmentItem, *, raw_content_included: bool) -> dict:
    return {
        "id": str(attachment.id),
        "file_id": str(attachment.file_id) if attachment.file_id else None,
        "type": attachment.type.value,
        "filename": attachment.filename,
        "mime": attachment.mime,
        "size_bytes": attachment.size_bytes,
        "raw_content_included": raw_content_included,
    }


def _compact_json(payload: object, *, max_chars: int) -> str:
    text = json.dumps(payload, default=str)
    if len(text) <= max_chars:
        return text
    return text[:max_chars] + "...[truncated]"


def _structured_content_or_fallback(content: str, *, response_kind: str) -> str:
    parsed = _parse_structured_response(content)
    if parsed is not None:
        return parsed.model_dump_json(exclude_none=True)
    return _fallback_structured_content(content, response_kind=response_kind)


def _parse_structured_response(content: str) -> StructuredResponse | None:
    text = _strip_json_fence(content.strip())
    if not text:
        return None
    try:
        payload = json.loads(text)
    except json.JSONDecodeError:
        return None
    if not isinstance(payload, dict):
        return None
    try:
        return StructuredResponse.model_validate(payload)
    except Exception:
        return None


def _fallback_structured_content(content: str, *, response_kind: str) -> str:
    response = StructuredResponse(
        response_kind=_safe_response_kind(response_kind),
        summary=_sanitize_markdown_for_chat(content)[:1600],
        blocks=[],
    )
    return response.model_dump_json(exclude_none=True)


def _strip_json_fence(content: str) -> str:
    match = re.match(r"^```(?:json)?\s*(.*?)\s*```$", content, flags=re.DOTALL)
    return match.group(1).strip() if match else content


def _sanitize_markdown_for_chat(content: str) -> str:
    lines: list[str] = []
    bullet_count = 0
    for raw_line in content.splitlines():
        line = raw_line.strip()
        if not line:
            if lines and lines[-1]:
                lines.append("")
            continue
        if re.fullmatch(r"[-*_]{3,}", line):
            continue
        line = re.sub(r"^#{1,6}\s+", "", line)
        line = re.sub(r"^>\s?", "", line)
        if "|" in line and re.search(r"\|?\s*:?-{2,}:?\s*\|", line):
            continue
        if "|" in line and line.count("|") >= 2:
            cells = [cell.strip() for cell in line.strip("|").split("|") if cell.strip()]
            line = " / ".join(cells)
        if re.match(r"^([-*+]|\d+[.)])\s+", line):
            bullet_count += 1
            if bullet_count > 6:
                continue
            line = re.sub(r"^([-*+]|\d+[.)])\s+", "", line)
        line = re.sub(r"\*\*(.*?)\*\*", r"\1", line)
        line = re.sub(r"__(.*?)__", r"\1", line)
        line = re.sub(r"`([^`]+)`", r"\1", line)
        lines.append(line)
    return "\n".join(lines).strip()


def _safe_response_kind(value: str) -> str:
    allowed = {
        "conversational",
        "quick_answer",
        "strategic_preflight",
        "brainstorm",
        "wild_testable",
        "critique",
        "image_pdf_dataset_chat",
    }
    return value if value in allowed else "conversational"


def _sse_event(event: str, data: dict) -> str:
    return f"event: {event}\ndata: {json.dumps(data, default=str)}\n\n"


def _response_style_for_prompt(prompt: str, attachments: list[IntentAttachmentItem]) -> dict:
    text = prompt.strip().lower()
    has_image = any(item.type == IntentAttachmentType.IMAGE for item in attachments)
    has_file = any(item.type in {IntentAttachmentType.PDF, IntentAttachmentType.OTHER} for item in attachments)
    has_dataset = any(item.type == IntentAttachmentType.DATASET for item in attachments)
    if _asks_for_wild_testable(text):
        return {
            "mode": "wild_testable",
            "response_kind": "wild_testable",
            "tone": "bold but scientifically disciplined",
            "target_length": "compact",
            "structure": (
                "summary plus candidate_card blocks; each card must separate novelty, feasibility, "
                "testability, mechanism, falsification_test, validation_path, and Dasman fit"
            ),
        }
    if has_image and any(term in text for term in {"what", "see", "show", "looking", "image", "figure"}):
        return {
            "mode": "quick_image_explanation",
            "response_kind": "image_pdf_dataset_chat",
            "tone": "conversational",
            "target_length": "short",
            "structure": (
                "short summary plus 2-4 observation_card blocks with visible_finding, confidence, "
                "cannot_infer, research_relevance, and useful_metadata"
            ),
        }
    if has_file and any(term in text for term in {"summarize", "summary", "key", "method", "limitations"}):
        return {
            "mode": "paper_or_file_summary",
            "response_kind": "image_pdf_dataset_chat",
            "tone": "clear research partner",
            "target_length": "concise",
            "structure": (
                "short summary plus observation_card blocks with visible_finding, confidence, "
                "cannot_infer, research_relevance, and useful_metadata"
            ),
        }
    if has_dataset:
        return {
            "mode": "dataset_profile_answer",
            "response_kind": "image_pdf_dataset_chat",
            "tone": "practical",
            "target_length": "concise",
            "structure": (
                "short summary plus observation_card blocks with visible_finding, confidence, "
                "cannot_infer, research_relevance, and useful_metadata; no raw rows"
            ),
        }
    if any(term in text for term in {"critique", "stress-test", "stress test", "weakness", "flaw", "fix"}):
        return {
            "mode": "critique",
            "response_kind": "critique",
            "tone": "direct research critic",
            "target_length": "compact",
            "structure": "summary plus issue_card blocks with suggested fixes",
        }
    if any(
        term in text
        for term in {
            "compare",
            "choose",
            "pick",
            "best direction",
            "top direction",
            "preflight",
            "before i run",
            "before running",
            "what should i do next",
        }
    ):
        return {
            "mode": "strategic_preflight",
            "response_kind": "strategic_preflight",
            "tone": "strategic research partner",
            "target_length": "concise",
            "structure": "summary plus comparison_card blocks, recommendation, and next_move",
        }
    if any(term in text for term in {"brainstorm", "ideas", "directions", "candidates", "options"}):
        return {
            "mode": "brainstorm",
            "response_kind": "brainstorm",
            "tone": "creative but judgmental",
            "target_length": "compact",
            "structure": "summary plus candidate_card blocks with quick scores",
        }
    if any(term in text for term in {"simple terms", "shorter", "quick", "briefly", "what is", "what does", "why"}):
        return {
            "mode": "normal_chat",
            "response_kind": "quick_answer",
            "tone": "conversational",
            "target_length": "short",
            "structure": "short summary plus optional next_move",
        }
    return {
        "mode": "adaptive_chat",
        "response_kind": "conversational",
        "tone": "conversational research partner",
        "target_length": "as long as needed but not report-like unless requested",
        "structure": "summary plus a few app-native blocks if useful",
    }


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


CONVERSATIONAL_SYSTEM_PROMPT = """You are a conversational AI research partner inside a diabetes research workspace.

For chat-like routes, do not produce markdown reports. Return strict JSON only, matching this schema:
{
  "response_kind": "conversational | quick_answer | strategic_preflight | brainstorm | wild_testable | critique | image_pdf_dataset_chat",
  "title": "optional short UI title",
  "summary": "short conversational summary",
  "blocks": [
    {
      "type": "text | comparison_card | candidate_card | issue_card | observation_card | score_card",
      "title": "short card title",
      "verdict": "optional judgment",
      "why": "main rationale",
      "risk": "main caveat or operational risk",
      "score": "optional compact score",
      "novelty_score": "optional compact score",
      "feasibility_score": "optional compact score",
      "testability_score": "optional compact score",
      "dasman_fit_score": "optional compact score",
      "mechanism": "optional biological or clinical mechanism",
      "falsification_test": "optional minimum disproof test",
      "validation_path": "optional validation ladder",
      "visible_finding": "what is directly visible or available from the attachment",
      "confidence": "low | medium | high, based only on visible/available material",
      "cannot_infer": "what the attachment does not prove",
      "research_relevance": "why this might matter for diabetes or biomedical research",
      "useful_metadata": "metadata, caption, protocol, modality, cohort, laterality, assay, or file context that would make this useful",
      "suggested_fix": "optional fix for critique cards",
      "text": "optional short body",
      "items": ["optional compact bullets"]
    }
  ],
  "recommendation": {"label": "My pick", "text": "recommended direction"},
  "next_move": "one clear action line"
}
Use comparison_card blocks for strategic_preflight, candidate_card blocks for brainstorm,
issue_card blocks for critique, and observation_card blocks for image/PDF/dataset chat when useful.
For image_pdf_dataset_chat, behave like a Dasman research workstation, not a generic captioner.
Use a short answer plus observation_card blocks:
- visible_finding: only what can be seen or read from the provided material.
- confidence: low, medium, or high.
- cannot_infer: strain/model/diagnosis/condition/treatment group/outcome/data relationship that is not visible.
- research_relevance: how it could matter for diabetes, imaging, animal models, biomarkers, datasets, or study design if paired with metadata.
- useful_metadata: the next caption, protocol, OCT/OCTA, laterality, field type, assay, cohort, variables, or study context needed.
For retinal or medical images, never diagnose; suggest grading/OCT/OCTA/metadata or clinician review where appropriate.
For animal images, never infer strain, diabetic model status, disease phenotype, intervention, or welfare status from appearance alone.
For wild_testable, generate bold candidate_card hypotheses first, then discipline them with
separate novelty, feasibility, testability, Dasman fit, mechanism, falsification_test, and
validation_path fields. Do not downgrade an idea merely because it is speculative; downgrade it
only if it is incoherent, unmeasurable, or impossible to falsify.
For quick_answer, use a short summary and optional next_move.
Keep text compact, direct, and judgmental. Do not use markdown headings, markdown tables,
blockquote syntax, divider lines, or long bullet lists. Do not wrap the JSON in a code fence.
Use workspace memory, recent chat, and explicitly attached files/images/dataset profiles when relevant.
Do not invent citations, source IDs, file contents, dataset rows, or results.
Datasets are represented only by profiles/summaries; never imply access to raw rows.
For medical images or medical questions, provide research-support observations only, not a diagnosis,
treatment advice, or patient-specific clinical conclusion. Recommend clinician review where appropriate.
If the user needs deep research generation, novelty checking, study design, or a polished report, briefly say
that a structured workflow would be better and answer the immediate question if possible.
Be creative and out-of-the-box when asked, but label speculation and validation needs clearly.
"""

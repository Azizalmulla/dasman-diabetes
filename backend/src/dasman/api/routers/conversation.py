from __future__ import annotations

import json
import logging
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Request, status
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
from dasman.schemas.conversation import ConversationalAnswerRequest, ConversationalAnswerResponse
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
        completion = await _complete_conversational_answer(
            llm_registry=llm_registry,
            prompt=resolved_prompt,
            memory_context=memory_context,
            recent_messages=recent_messages,
            attachment_context=attachment_context,
            settings=settings,
        )
        content_md = completion.content.strip()
    except Exception:
        logger.exception(
            "conversational_answer_failed",
            extra={"workspace_id": str(workspace_id), "user_id": str(current_user.id)},
        )
        content_md = "I could not answer that safely right now. Please try again or use a structured workflow."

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


async def _complete_conversational_answer(
    *,
    llm_registry: LLMRegistry,
    prompt: str,
    memory_context: dict,
    recent_messages: list[dict],
    attachment_context: dict,
    settings: Settings,
):
    user_payload = {
        "user_question": prompt,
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
            response_format=None,
            model_role="main",
        )
    return await llm_registry.provider.complete(
        model=llm_registry.models.main,
        messages=[
            LLMMessage(role="system", content=CONVERSATIONAL_SYSTEM_PROMPT),
            LLMMessage(role="user", content=user_prompt),
        ],
        response_format=None,
        temperature=0.2,
        model_role="main",
    )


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


CONVERSATIONAL_SYSTEM_PROMPT = """You are a conversational AI research partner inside a diabetes research workspace.

Answer the user's direct question in normal chat style. Be concise unless the user asks for detail.
Use workspace memory, recent chat, and explicitly attached files/images/dataset profiles when relevant.
Do not invent citations, source IDs, file contents, dataset rows, or results.
Datasets are represented only by profiles/summaries; never imply access to raw rows.
For medical images or medical questions, provide research-support observations only, not a diagnosis,
treatment advice, or patient-specific clinical conclusion. Recommend clinician review where appropriate.
If the user needs deep research generation, novelty checking, study design, or a polished report, briefly say
that a structured workflow would be better and answer the immediate question if possible.
"""

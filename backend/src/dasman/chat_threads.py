from __future__ import annotations

import re
from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.db.models.content import ChatThread
from dasman.db.models.enums import ChatThreadStatus

UNTITLED_CHAT_TITLE = "Untitled research chat"


async def get_or_create_latest_thread(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID | None,
) -> ChatThread:
    thread = await db.scalar(
        select(ChatThread)
        .where(
            ChatThread.workspace_id == workspace_id,
            ChatThread.status == ChatThreadStatus.ACTIVE,
        )
        .order_by(ChatThread.updated_at.desc(), ChatThread.created_at.desc())
        .limit(1)
    )
    if thread is not None:
        return thread
    thread = ChatThread(
        workspace_id=workspace_id,
        created_by_user_id=user_id,
        title=UNTITLED_CHAT_TITLE,
        status=ChatThreadStatus.ACTIVE,
    )
    db.add(thread)
    await db.flush()
    return thread


async def get_thread_or_404(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    chat_thread_id: UUID,
) -> ChatThread:
    thread = await db.get(ChatThread, chat_thread_id)
    if thread is None or thread.workspace_id != workspace_id:
        from fastapi import HTTPException, status

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Chat thread not found")
    return thread


async def resolve_thread(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    user_id: UUID | None,
    chat_thread_id: UUID | None,
) -> ChatThread:
    if chat_thread_id is not None:
        return await get_thread_or_404(db, workspace_id=workspace_id, chat_thread_id=chat_thread_id)
    return await get_or_create_latest_thread(db, workspace_id=workspace_id, user_id=user_id)


async def touch_thread_with_prompt(
    db: AsyncSession,
    *,
    thread: ChatThread,
    prompt: str | None = None,
) -> None:
    if prompt and thread.title == UNTITLED_CHAT_TITLE:
        thread.title = title_from_prompt(prompt)
    thread.updated_at = datetime.now(UTC)
    await db.flush()


def title_from_prompt(prompt: str) -> str:
    words = re.findall(r"[A-Za-z0-9]+", prompt)
    if not words:
        return UNTITLED_CHAT_TITLE
    stopwords = {
        "a",
        "an",
        "and",
        "around",
        "for",
        "from",
        "in",
        "into",
        "is",
        "of",
        "on",
        "or",
        "the",
        "this",
        "to",
        "with",
    }
    selected = [word for word in words if word.lower() not in stopwords][:5]
    if not selected:
        selected = words[:5]
    title = " ".join(selected)
    return title[:60].strip() or UNTITLED_CHAT_TITLE

from uuid import UUID

from fastapi import APIRouter, Depends, Query, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.chat_threads import (
    UNTITLED_CHAT_TITLE,
    get_or_create_latest_thread,
    resolve_thread,
    touch_thread_with_prompt,
)
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace, ensure_can_read_workspace
from dasman.db.models.content import ChatThread, Message
from dasman.db.models.enums import ChatThreadStatus, MessageRole
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.schemas.chat_thread import (
    ChatThreadCreateRequest,
    ChatThreadListResponse,
    ChatThreadOut,
    ChatThreadResponse,
)
from dasman.schemas.message import (
    MessageCreateRequest,
    MessageListResponse,
    MessageOut,
    MessageResponse,
)

router = APIRouter(prefix="/workspaces/{workspace_id}/messages", tags=["messages"])


def message_out(message: Message) -> MessageOut:
    return MessageOut(
        id=message.id,
        workspace_id=message.workspace_id,
        author_id=message.author_id,
        role=message.role.value,
        content_md=message.content_md,
        agent_run_id=message.agent_run_id,
        chat_thread_id=message.chat_thread_id,
        created_at=message.created_at,
    )


def thread_out(thread: ChatThread) -> ChatThreadOut:
    return ChatThreadOut(
        id=thread.id,
        workspace_id=thread.workspace_id,
        created_by_user_id=thread.created_by_user_id,
        title=thread.title,
        status=thread.status.value,
        created_at=thread.created_at,
        updated_at=thread.updated_at,
    )


async def get_workspace_for_message_route(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        from fastapi import HTTPException, status

        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


@router.get("", response_model=MessageListResponse)
async def list_messages(
    workspace_id: UUID,
    chat_thread_id: UUID | None = Query(default=None),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> MessageListResponse:
    workspace = await get_workspace_for_message_route(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    thread = await resolve_thread(
        db,
        workspace_id=workspace_id,
        user_id=current_user.id,
        chat_thread_id=chat_thread_id,
    )

    result = await db.execute(
        select(Message)
        .where(Message.workspace_id == workspace_id, Message.chat_thread_id == thread.id)
        .order_by(Message.created_at.asc())
    )
    await db.commit()
    return MessageListResponse(messages=[message_out(message) for message in result.scalars()])


@router.post("", response_model=MessageResponse)
async def create_message(
    workspace_id: UUID,
    payload: MessageCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> MessageResponse:
    workspace = await get_workspace_for_message_route(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    thread = await resolve_thread(
        db,
        workspace_id=workspace_id,
        user_id=current_user.id,
        chat_thread_id=payload.chat_thread_id,
    )

    message = Message(
        workspace_id=workspace_id,
        author_id=current_user.id,
        chat_thread_id=thread.id,
        role=MessageRole.USER,
        content_md=payload.content_md.strip(),
    )
    db.add(message)
    await db.flush()
    await touch_thread_with_prompt(db, thread=thread, prompt=payload.content_md)
    await write_audit_log(
        db,
        action="message.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="message",
        entity_id=message.id,
        metadata={"workspace_id": str(workspace_id), "role": message.role.value},
        request=request,
    )
    await db.commit()
    await db.refresh(message)
    return MessageResponse(message=message_out(message))


threads_router = APIRouter(
    prefix="/workspaces/{workspace_id}/chat-threads", tags=["chat-threads"]
)


@threads_router.get("", response_model=ChatThreadListResponse)
async def list_chat_threads(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ChatThreadListResponse:
    workspace = await get_workspace_for_message_route(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    await get_or_create_latest_thread(db, workspace_id=workspace_id, user_id=current_user.id)
    result = await db.execute(
        select(ChatThread)
        .where(
            ChatThread.workspace_id == workspace_id,
            ChatThread.status == ChatThreadStatus.ACTIVE,
        )
        .order_by(ChatThread.updated_at.desc(), ChatThread.created_at.desc())
        .limit(30)
    )
    await db.commit()
    return ChatThreadListResponse(threads=[thread_out(thread) for thread in result.scalars()])


@threads_router.post("", response_model=ChatThreadResponse)
async def create_chat_thread(
    workspace_id: UUID,
    payload: ChatThreadCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ChatThreadResponse:
    workspace = await get_workspace_for_message_route(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    title = (payload.title or UNTITLED_CHAT_TITLE).strip() or UNTITLED_CHAT_TITLE
    thread = ChatThread(
        workspace_id=workspace_id,
        created_by_user_id=current_user.id,
        title=title[:255],
        status=ChatThreadStatus.ACTIVE,
    )
    db.add(thread)
    await db.flush()
    await write_audit_log(
        db,
        action="chat_thread.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="chat_thread",
        entity_id=thread.id,
        metadata={"workspace_id": str(workspace_id)},
        request=request,
    )
    await db.commit()
    await db.refresh(thread)
    return ChatThreadResponse(thread=thread_out(thread))

from uuid import UUID

from fastapi import APIRouter, Depends, Request
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace, ensure_can_read_workspace
from dasman.db.models.content import Message
from dasman.db.models.enums import MessageRole
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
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
        created_at=message.created_at,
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
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> MessageListResponse:
    workspace = await get_workspace_for_message_route(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)

    result = await db.execute(
        select(Message)
        .where(Message.workspace_id == workspace_id)
        .order_by(Message.created_at.asc())
    )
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

    message = Message(
        workspace_id=workspace_id,
        author_id=current_user.id,
        role=MessageRole.USER,
        content_md=payload.content_md.strip(),
    )
    db.add(message)
    await db.flush()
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

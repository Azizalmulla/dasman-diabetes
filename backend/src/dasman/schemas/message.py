from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from dasman.db.models.enums import MessageRole


class MessageCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    content_md: str = Field(min_length=1, max_length=20000)
    chat_thread_id: UUID | None = None


class MessageOut(BaseModel):
    id: UUID
    workspace_id: UUID
    author_id: UUID | None
    role: str
    content_md: str
    agent_run_id: UUID | None
    chat_thread_id: UUID | None
    created_at: datetime


class MessageListResponse(BaseModel):
    messages: list[MessageOut]


class MessageResponse(BaseModel):
    message: MessageOut


ALLOWED_STORED_MESSAGE_ROLES = {
    MessageRole.USER,
    MessageRole.ASSISTANT,
    MessageRole.SYSTEM,
    MessageRole.AGENT,
}

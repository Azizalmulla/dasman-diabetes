from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class ChatThreadCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=255)


class ChatThreadOut(BaseModel):
    id: UUID
    workspace_id: UUID
    created_by_user_id: UUID | None
    title: str
    status: str
    created_at: datetime
    updated_at: datetime


class ChatThreadListResponse(BaseModel):
    threads: list[ChatThreadOut]


class ChatThreadResponse(BaseModel):
    thread: ChatThreadOut

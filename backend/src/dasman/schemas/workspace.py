from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from dasman.db.models.enums import WorkspaceStatus, WorkspaceType, WorkspaceVisibility


class WorkspaceCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str = Field(min_length=1, max_length=255)
    type: WorkspaceType = WorkspaceType.RESEARCH
    visibility: WorkspaceVisibility = WorkspaceVisibility.PRIVATE
    settings_json: dict = Field(default_factory=dict)


class WorkspaceUpdateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str | None = Field(default=None, min_length=1, max_length=255)
    type: WorkspaceType | None = None
    status: WorkspaceStatus | None = None
    visibility: WorkspaceVisibility | None = None
    settings_json: dict | None = None


class WorkspaceOut(BaseModel):
    id: UUID
    organization_id: UUID
    owner_id: UUID
    name: str
    type: str
    status: str
    visibility: str
    settings_json: dict
    created_at: datetime


class WorkspaceListResponse(BaseModel):
    workspaces: list[WorkspaceOut]


class WorkspaceResponse(BaseModel):
    workspace: WorkspaceOut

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


class WorkspaceRecentRunOut(BaseModel):
    id: UUID
    mode: str
    status: str
    prompt: str
    evidence_status: str | None = None
    started_at: datetime
    finished_at: datetime | None = None
    error: str | None = None


class WorkspaceRecentReportOut(BaseModel):
    id: UUID
    kind: str
    status: str
    title: str
    excerpt: str
    created_at: datetime


class WorkspaceRecentDatasetOut(BaseModel):
    id: UUID
    status: str
    filename: str | None = None
    row_count: int | None = None
    column_count: int | None = None
    created_at: datetime


class WorkspaceRecentAnalysisJobOut(BaseModel):
    id: UUID
    dataset_id: UUID
    question: str
    analysis_type: str
    status: str
    created_at: datetime
    finished_at: datetime | None = None


class WorkspaceArtifactOut(BaseModel):
    id: UUID
    artifact_type: str
    title: str
    excerpt: str
    source_label: str
    created_at: datetime
    agent_run_id: UUID | None = None


class WorkspaceOverviewResponse(BaseModel):
    workspace: WorkspaceOut
    recent_agent_runs: list[WorkspaceRecentRunOut]
    recent_reports: list[WorkspaceRecentReportOut]
    recent_datasets: list[WorkspaceRecentDatasetOut]
    recent_analysis_jobs: list[WorkspaceRecentAnalysisJobOut]
    saved_outputs: list[WorkspaceArtifactOut]


class WorkspaceResearchBrainResponse(BaseModel):
    workspace_id: UUID
    research_state: dict
    source_material: dict
    live_counts: dict
    safety_rules: dict

from __future__ import annotations

from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, Field

AnalysisType = Literal[
    "descriptive",
    "correlation",
    "group_comparison",
    "missingness",
    "outliers",
    "chart",
    "auto_suggest",
]


class AnalysisJobCreateRequest(BaseModel):
    natural_language_question: str = Field(min_length=3, max_length=2000)
    selected_variables: list[str] = Field(default_factory=list, max_length=20)
    analysis_type: AnalysisType | None = None


class AnalysisJobOut(BaseModel):
    id: UUID
    dataset_id: UUID
    workspace_id: UUID
    created_by: UUID | None
    question: str
    analysis_type: str
    selected_variables_json: list[str]
    status: str
    result_json: dict[str, Any] | None
    chart_files_json: list[dict[str, Any]] | None
    error: str | None
    created_at: datetime
    finished_at: datetime | None


class AnalysisJobResponse(BaseModel):
    analysis_job: AnalysisJobOut


class AnalysisJobListResponse(BaseModel):
    analysis_jobs: list[AnalysisJobOut]

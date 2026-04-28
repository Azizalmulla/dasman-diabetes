from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class DatasetFileOut(BaseModel):
    id: UUID
    filename: str | None = None
    mime: str
    size_bytes: int
    sha256: str
    created_at: datetime


class DatasetOut(BaseModel):
    id: UUID
    workspace_id: UUID
    file_id: UUID
    status: str
    schema_json: dict
    created_at: datetime
    updated_at: datetime
    file: DatasetFileOut | None = None


class DatasetResponse(BaseModel):
    dataset: DatasetOut


class DatasetListResponse(BaseModel):
    datasets: list[DatasetOut]


class DatasetProfileResponse(BaseModel):
    dataset_id: UUID
    status: str
    profile: dict | None = None

from __future__ import annotations

from datetime import datetime
from uuid import UUID

from pydantic import BaseModel


class FileOut(BaseModel):
    id: UUID
    workspace_id: UUID
    kind: str
    filename: str | None
    mime: str
    size_bytes: int
    sha256: str
    created_at: datetime


class FileResponse(BaseModel):
    file: FileOut


class FileListResponse(BaseModel):
    files: list[FileOut]

from __future__ import annotations

from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel


class ImageFileOut(BaseModel):
    id: UUID
    filename: str | None
    mime: str
    size_bytes: int
    sha256: str
    created_at: datetime


class ImageOut(BaseModel):
    id: UUID
    workspace_id: UUID
    file_id: UUID
    modality: str | None
    metadata_json: dict[str, Any]
    created_at: datetime
    file: ImageFileOut | None


class ImageResponse(BaseModel):
    image: ImageOut


class ImageListResponse(BaseModel):
    images: list[ImageOut]

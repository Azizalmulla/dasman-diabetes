from __future__ import annotations

import mimetypes
from pathlib import Path
from uuid import UUID, uuid4

from fastapi import (
    APIRouter,
    Depends,
    File as UploadFileParam,
    HTTPException,
    Request,
    UploadFile,
    status,
)
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace, ensure_can_read_workspace
from dasman.db.models.content import File
from dasman.db.models.enums import FileKind
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.schemas.file import FileListResponse, FileOut, FileResponse
from dasman.storage.local import save_workspace_file

router = APIRouter(tags=["files"])

ALLOWED_RESEARCH_FILE_EXTENSIONS = {
    ".pdf",
    ".txt",
    ".md",
    ".json",
    ".html",
    ".htm",
    ".xml",
    ".doc",
    ".docx",
    ".rtf",
    ".odt",
    ".ppt",
    ".pptx",
    ".py",
    ".js",
    ".ts",
    ".css",
    ".java",
    ".c",
    ".cpp",
    ".cs",
    ".rb",
    ".php",
    ".sh",
    ".tex",
    ".yaml",
    ".yml",
    ".toml",
    ".srt",
}
ALLOWED_RESEARCH_FILE_MIME_TYPES = {
    "application/msword",
    "application/octet-stream",
    "application/pdf",
    "application/rtf",
    "application/json",
    "application/xml",
    "application/vnd.ms-powerpoint",
    "application/vnd.oasis.opendocument.text",
    "application/vnd.openxmlformats-officedocument.presentationml.presentation",
    "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    "text/css",
    "text/html",
    "text/javascript",
    "text/markdown",
    "text/plain",
    "text/rtf",
    "text/xml",
    "text/x-c",
    "text/x-c++",
    "text/x-csharp",
    "text/x-java",
    "text/x-php",
    "text/x-python",
    "text/x-ruby",
    "text/x-sh",
    "text/x-tex",
    "text/yaml",
}


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


def _file_out(file_record: File) -> FileOut:
    return FileOut(
        id=file_record.id,
        workspace_id=file_record.workspace_id,
        kind=file_record.kind.value,
        filename=_filename_from_storage_uri(file_record.storage_uri),
        mime=file_record.mime,
        size_bytes=file_record.size_bytes,
        sha256=file_record.sha256,
        created_at=file_record.created_at,
    )


@router.get("/workspaces/{workspace_id}/files", response_model=FileListResponse)
async def list_workspace_files(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> FileListResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    result = await db.execute(
        select(File)
        .where(File.workspace_id == workspace_id)
        .order_by(File.created_at.desc())
    )
    return FileListResponse(files=[_file_out(file_record) for file_record in result.scalars()])


@router.post(
    "/workspaces/{workspace_id}/files/upload",
    response_model=FileResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_research_file(
    workspace_id: UUID,
    request: Request,
    upload: UploadFile = UploadFileParam(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    _validate_research_file_upload(upload)
    content = await upload.read()
    if len(content) > settings.research_file_max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="File too large",
        )

    storage_uri, sha256 = save_workspace_file(
        storage_root=settings.local_storage_root,
        workspace_id=workspace_id,
        filename=upload.filename or "research-file",
        content=content,
    )
    mime = upload.content_type or mimetypes.guess_type(upload.filename or "")[0]
    file_record = File(
        id=uuid4(),
        workspace_id=workspace_id,
        uploaded_by=current_user.id,
        kind=FileKind.RESEARCH_FILE,
        storage_uri=storage_uri,
        mime=mime or "application/octet-stream",
        size_bytes=len(content),
        sha256=sha256,
    )
    db.add(file_record)
    await db.flush()
    await write_audit_log(
        db,
        action="file.upload",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="file",
        entity_id=file_record.id,
        metadata={
            "workspace_id": str(workspace_id),
            "kind": file_record.kind.value,
            "size_bytes": len(content),
            "mime": file_record.mime,
        },
        request=request,
    )
    await db.commit()
    await db.refresh(file_record)
    return FileResponse(file=_file_out(file_record))


def _validate_research_file_upload(upload: UploadFile) -> None:
    filename = upload.filename or ""
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_RESEARCH_FILE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type",
        )
    content_type = upload.content_type or ""
    if (
        content_type
        and content_type not in ALLOWED_RESEARCH_FILE_MIME_TYPES
        and not content_type.startswith("text/")
    ):
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported file type",
        )


def _filename_from_storage_uri(storage_uri: str) -> str | None:
    name = Path(storage_uri).name
    if not name:
        return None
    parts = name.split("-", 1)
    return parts[1] if len(parts) == 2 else name

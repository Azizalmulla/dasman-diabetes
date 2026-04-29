from __future__ import annotations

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
from fastapi.responses import FileResponse
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace, ensure_can_read_workspace
from dasman.db.models.content import File, Image
from dasman.db.models.enums import FileKind
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.schemas.image import ImageFileOut, ImageListResponse, ImageOut, ImageResponse
from dasman.storage.local import local_path_from_storage_uri, save_workspace_file

router = APIRouter(tags=["images"])

ALLOWED_IMAGE_EXTENSIONS = {".png", ".jpg", ".jpeg", ".webp"}
ALLOWED_IMAGE_MIME_TYPES = {"image/png", "image/jpeg", "image/webp"}
IMAGE_EXTENSION_MIME_TYPES = {
    ".png": "image/png",
    ".jpg": "image/jpeg",
    ".jpeg": "image/jpeg",
    ".webp": "image/webp",
}


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


def _image_out(image: Image, file_record: File | None = None) -> ImageOut:
    file_out = None
    workspace_id = UUID(int=0)
    if file_record is not None:
        workspace_id = file_record.workspace_id
        file_out = ImageFileOut(
            id=file_record.id,
            filename=image.metadata_json.get("filename"),
            mime=file_record.mime,
            size_bytes=file_record.size_bytes,
            sha256=file_record.sha256,
            created_at=file_record.created_at,
        )
    return ImageOut(
        id=image.id,
        workspace_id=workspace_id,
        file_id=image.file_id,
        modality=image.modality,
        metadata_json=image.metadata_json,
        created_at=image.created_at,
        file=file_out,
    )


@router.get("/workspaces/{workspace_id}/images", response_model=ImageListResponse)
async def list_workspace_images(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ImageListResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    result = await db.execute(
        select(Image, File)
        .join(File, Image.file_id == File.id)
        .where(File.workspace_id == workspace_id)
        .order_by(Image.created_at.desc())
    )
    return ImageListResponse(
        images=[_image_out(image, file_record) for image, file_record in result.all()]
    )


@router.post(
    "/workspaces/{workspace_id}/images/upload",
    response_model=ImageResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_image(
    workspace_id: UUID,
    request: Request,
    upload: UploadFile = UploadFileParam(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> ImageResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    content = await upload.read()
    detected_mime = _validate_image_upload(upload, content)
    if len(content) > settings.image_max_upload_bytes:
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE,
            detail="Image too large",
        )

    storage_uri, sha256 = save_workspace_file(
        storage_root=settings.local_storage_root,
        workspace_id=workspace_id,
        filename=upload.filename or "image",
        content=content,
    )
    file_record = File(
        id=uuid4(),
        workspace_id=workspace_id,
        uploaded_by=current_user.id,
        kind=FileKind.IMAGE,
        storage_uri=storage_uri,
        mime=detected_mime,
        size_bytes=len(content),
        sha256=sha256,
    )
    db.add(file_record)
    await db.flush()
    image = Image(
        file_id=file_record.id,
        modality=None,
        metadata_json={
            "filename": upload.filename,
            "content_type": file_record.mime,
            "size_bytes": len(content),
            "phase": "phase_4a",
            "dicom_supported": False,
        },
    )
    db.add(image)
    await db.flush()
    await write_audit_log(
        db,
        action="image.upload",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="image",
        entity_id=image.id,
        metadata={
            "workspace_id": str(workspace_id),
            "file_id": str(file_record.id),
            "size_bytes": len(content),
            "mime": file_record.mime,
        },
        request=request,
    )
    await db.commit()
    await db.refresh(image)
    await db.refresh(file_record)
    return ImageResponse(image=_image_out(image, file_record))


@router.get("/images/{image_id}", response_model=ImageResponse)
async def get_image(
    image_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> ImageResponse:
    image, file_record = await _image_with_file_or_404(db, image_id)
    workspace = await _get_workspace_or_404(db, file_record.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    return ImageResponse(image=_image_out(image, file_record))


@router.get("/images/{image_id}/content")
async def get_image_content(
    image_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> FileResponse:
    image, file_record = await _image_with_file_or_404(db, image_id)
    workspace = await _get_workspace_or_404(db, file_record.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    local_path = local_path_from_storage_uri(
        storage_root=settings.local_storage_root,
        storage_uri=file_record.storage_uri,
    )
    return FileResponse(
        local_path,
        media_type=file_record.mime,
        filename=image.metadata_json.get("filename") or f"{image.id}.image",
    )


async def _image_with_file_or_404(db: AsyncSession, image_id: UUID) -> tuple[Image, File]:
    result = await db.execute(
        select(Image, File).join(File, Image.file_id == File.id).where(Image.id == image_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Image not found")
    return row


def _validate_image_upload(upload: UploadFile, content: bytes) -> str:
    filename = upload.filename or ""
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_IMAGE_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only PNG, JPG/JPEG, and WEBP images are supported",
        )
    content_type = upload.content_type or ""
    if content_type and content_type not in ALLOWED_IMAGE_MIME_TYPES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported image file type",
        )
    expected_mime = IMAGE_EXTENSION_MIME_TYPES[suffix]
    detected_mime = _detect_image_mime(content)
    if detected_mime is None or detected_mime != expected_mime:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image content does not match the uploaded file type",
        )
    if content_type and content_type != detected_mime:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Image MIME type does not match the uploaded file",
        )
    return detected_mime


def _detect_image_mime(content: bytes) -> str | None:
    if content.startswith(b"\x89PNG\r\n\x1a\n"):
        return "image/png"
    if content.startswith(b"\xff\xd8\xff"):
        return "image/jpeg"
    if content.startswith(b"RIFF") and content[8:12] == b"WEBP":
        return "image/webp"
    return None
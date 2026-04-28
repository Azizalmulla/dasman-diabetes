from __future__ import annotations

from pathlib import Path
from uuid import UUID

from fastapi import APIRouter, Depends, File as UploadFileParam, HTTPException, Request, UploadFile, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.api.deps import get_current_user
from dasman.config import Settings, get_settings
from dasman.core.audit import write_audit_log
from dasman.core.workspace_access import ensure_can_manage_workspace, ensure_can_read_workspace
from dasman.datasets.profiler import profile_dataset_file
from dasman.db.models.content import Dataset, File
from dasman.db.models.enums import DatasetStatus, FileKind
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.schemas.dataset import (
    DatasetFileOut,
    DatasetListResponse,
    DatasetOut,
    DatasetProfileResponse,
    DatasetResponse,
)
from dasman.storage.local import local_path_from_storage_uri, save_workspace_file

router = APIRouter(tags=["datasets"])

ALLOWED_DATASET_EXTENSIONS = {".csv", ".xlsx", ".xls"}
ALLOWED_DATASET_MIME_PREFIXES = {
    "text/csv",
    "application/csv",
    "application/octet-stream",
    "application/vnd.ms-excel",
    "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
}


async def _get_workspace_or_404(db: AsyncSession, workspace_id: UUID) -> Workspace:
    workspace = await db.get(Workspace, workspace_id)
    if workspace is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Workspace not found")
    return workspace


async def _get_dataset_or_404(db: AsyncSession, dataset_id: UUID) -> Dataset:
    dataset = await db.get(Dataset, dataset_id)
    if dataset is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return dataset


def _dataset_out(dataset: Dataset, file_record: File | None = None) -> DatasetOut:
    file_out = None
    if file_record is not None:
        file_out = DatasetFileOut(
            id=file_record.id,
            filename=dataset.schema_json.get("filename"),
            mime=file_record.mime,
            size_bytes=file_record.size_bytes,
            sha256=file_record.sha256,
            created_at=file_record.created_at,
        )
    return DatasetOut(
        id=dataset.id,
        workspace_id=file_record.workspace_id if file_record else UUID(int=0),
        file_id=dataset.file_id,
        status=dataset.status.value,
        schema_json=dataset.schema_json,
        created_at=dataset.created_at,
        updated_at=dataset.updated_at,
        file=file_out,
    )


@router.get("/workspaces/{workspace_id}/datasets", response_model=DatasetListResponse)
async def list_workspace_datasets(
    workspace_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> DatasetListResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    result = await db.execute(
        select(Dataset, File)
        .join(File, Dataset.file_id == File.id)
        .where(File.workspace_id == workspace_id)
        .order_by(Dataset.created_at.desc())
    )
    return DatasetListResponse(
        datasets=[_dataset_out(dataset, file_record) for dataset, file_record in result.all()]
    )


@router.post(
    "/workspaces/{workspace_id}/datasets/upload",
    response_model=DatasetResponse,
    status_code=status.HTTP_201_CREATED,
)
async def upload_dataset(
    workspace_id: UUID,
    request: Request,
    upload: UploadFile = UploadFileParam(...),
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> DatasetResponse:
    workspace = await _get_workspace_or_404(db, workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    _validate_dataset_upload(upload)
    content = await upload.read()
    if len(content) > settings.dataset_max_upload_bytes:
        raise HTTPException(status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File too large")

    storage_uri, sha256 = save_workspace_file(
        storage_root=settings.local_storage_root,
        workspace_id=workspace_id,
        filename=upload.filename or "dataset",
        content=content,
    )
    file_record = File(
        workspace_id=workspace_id,
        uploaded_by=current_user.id,
        kind=FileKind.DATASET,
        storage_uri=storage_uri,
        mime=upload.content_type or "application/octet-stream",
        size_bytes=len(content),
        sha256=sha256,
    )
    db.add(file_record)
    await db.flush()
    dataset = Dataset(
        file_id=file_record.id,
        schema_json={"filename": upload.filename, "profile_version": "phase_3a_v1"},
        profile_json=None,
        status=DatasetStatus.UPLOADED,
    )
    db.add(dataset)
    await db.flush()
    await write_audit_log(
        db,
        action="dataset.upload",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="dataset",
        entity_id=dataset.id,
        metadata={
            "workspace_id": str(workspace_id),
            "file_id": str(file_record.id),
            "size_bytes": len(content),
            "mime": file_record.mime,
        },
        request=request,
    )
    await db.commit()
    await db.refresh(dataset)
    await db.refresh(file_record)
    return DatasetResponse(dataset=_dataset_out(dataset, file_record))


@router.get("/datasets/{dataset_id}", response_model=DatasetResponse)
async def get_dataset(
    dataset_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> DatasetResponse:
    dataset, file_record = await _dataset_with_file_or_404(db, dataset_id)
    workspace = await _get_workspace_or_404(db, file_record.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    return DatasetResponse(dataset=_dataset_out(dataset, file_record))


@router.get("/datasets/{dataset_id}/profile", response_model=DatasetProfileResponse)
async def get_dataset_profile(
    dataset_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> DatasetProfileResponse:
    dataset, file_record = await _dataset_with_file_or_404(db, dataset_id)
    workspace = await _get_workspace_or_404(db, file_record.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    return DatasetProfileResponse(
        dataset_id=dataset.id,
        status=dataset.status.value,
        profile=dataset.profile_json,
    )


@router.post("/datasets/{dataset_id}/profile", response_model=DatasetProfileResponse)
async def profile_dataset(
    dataset_id: UUID,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
) -> DatasetProfileResponse:
    dataset, file_record = await _dataset_with_file_or_404(db, dataset_id)
    workspace = await _get_workspace_or_404(db, file_record.workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    dataset.status = DatasetStatus.PROFILING
    await write_audit_log(
        db,
        action="dataset.profile.start",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="dataset",
        entity_id=dataset.id,
        metadata={"workspace_id": str(file_record.workspace_id), "file_id": str(file_record.id)},
        request=request,
    )
    await db.flush()
    try:
        local_path = local_path_from_storage_uri(
            storage_root=settings.local_storage_root,
            storage_uri=file_record.storage_uri,
        )
        profile = profile_dataset_file(local_path)
        if profile.get("status") == "failed":
            dataset.status = DatasetStatus.FAILED
            dataset.profile_json = profile
            action = "dataset.profile.fail"
        else:
            dataset.status = DatasetStatus.PROFILED
            dataset.profile_json = profile
            dataset.schema_json = {
                **dataset.schema_json,
                "columns": profile.get("column_names", []),
                "row_count": profile.get("row_count"),
                "column_count": profile.get("column_count"),
            }
            action = "dataset.profile.complete"
        await write_audit_log(
            db,
            action=action,
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="dataset",
            entity_id=dataset.id,
            metadata={
                "workspace_id": str(file_record.workspace_id),
                "status": dataset.status.value,
                "row_count": profile.get("row_count"),
                "column_count": profile.get("column_count"),
            },
            request=request,
        )
        await db.commit()
        return DatasetProfileResponse(
            dataset_id=dataset.id,
            status=dataset.status.value,
            profile=dataset.profile_json,
        )
    except Exception:
        dataset.status = DatasetStatus.FAILED
        dataset.profile_json = {"status": "failed", "warnings": ["Unexpected profiling error."]}
        await write_audit_log(
            db,
            action="dataset.profile.fail",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="dataset",
            entity_id=dataset.id,
            metadata={"workspace_id": str(file_record.workspace_id), "status": dataset.status.value},
            request=request,
        )
        await db.commit()
        raise


async def _dataset_with_file_or_404(db: AsyncSession, dataset_id: UUID) -> tuple[Dataset, File]:
    result = await db.execute(
        select(Dataset, File).join(File, Dataset.file_id == File.id).where(Dataset.id == dataset_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return row


def _validate_dataset_upload(upload: UploadFile) -> None:
    filename = upload.filename or ""
    suffix = Path(filename).suffix.lower()
    if suffix not in ALLOWED_DATASET_EXTENSIONS:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Only CSV and Excel files are supported in Phase 3A",
        )
    content_type = upload.content_type or ""
    if content_type and content_type not in ALLOWED_DATASET_MIME_PREFIXES:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Unsupported dataset file type",
        )

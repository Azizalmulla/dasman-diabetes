from __future__ import annotations

import json
from datetime import UTC, datetime
from html import escape
from pathlib import Path
from typing import Any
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
from dasman.datasets.analysis import (
    DatasetAnalysisError,
    analysis_result_for_llm,
    run_dataset_analysis,
)
from dasman.datasets.profiler import dataset_profile_for_llm, profile_dataset_file
from dasman.db.models.content import AnalysisJob, Dataset, File
from dasman.db.models.enums import DatasetStatus, FileKind
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.db.session import get_db_session
from dasman.llm.prompts import PromptRegistry
from dasman.llm.provider import LLMMessage
from dasman.llm.registry import LLMRegistry, build_llm_registry
from dasman.schemas.analysis_job import (
    AnalysisJobCreateRequest,
    AnalysisJobListResponse,
    AnalysisJobOut,
    AnalysisJobResponse,
)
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


def get_llm_registry(settings: Settings = Depends(get_settings)) -> LLMRegistry:
    return build_llm_registry(settings)


def get_prompt_registry(settings: Settings = Depends(get_settings)) -> PromptRegistry:
    return PromptRegistry(settings.prompt_registry_path)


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
        raise HTTPException(
            status_code=status.HTTP_413_REQUEST_ENTITY_TOO_LARGE, detail="File too large"
        )

    storage_uri, sha256 = save_workspace_file(
        storage_root=settings.local_storage_root,
        workspace_id=workspace_id,
        filename=upload.filename or "dataset",
        content=content,
    )
    file_id = uuid4()
    file_record = File(
        id=file_id,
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
            metadata={
                "workspace_id": str(file_record.workspace_id),
                "status": dataset.status.value,
            },
            request=request,
        )
        await db.commit()
        raise


@router.post(
    "/datasets/{dataset_id}/analysis-jobs",
    response_model=AnalysisJobResponse,
    status_code=status.HTTP_201_CREATED,
)
async def create_analysis_job(
    dataset_id: UUID,
    payload: AnalysisJobCreateRequest,
    request: Request,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
    settings: Settings = Depends(get_settings),
    llm: LLMRegistry = Depends(get_llm_registry),
    prompts: PromptRegistry = Depends(get_prompt_registry),
) -> AnalysisJobResponse:
    dataset, file_record = await _dataset_with_file_or_404(db, dataset_id)
    workspace = await _get_workspace_or_404(db, file_record.workspace_id)
    await ensure_can_manage_workspace(db, user=current_user, workspace=workspace)
    if dataset.status != DatasetStatus.PROFILED or not dataset.profile_json:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail="Profile the dataset before running analysis jobs",
        )

    analysis_job = AnalysisJob(
        dataset_id=dataset.id,
        workspace_id=file_record.workspace_id,
        created_by=current_user.id,
        question=payload.natural_language_question,
        analysis_type=payload.analysis_type or "auto_suggest",
        selected_variables_json=payload.selected_variables,
        status="running",
        result_json=None,
        chart_files_json=[],
    )
    db.add(analysis_job)
    await db.flush()
    await write_audit_log(
        db,
        action="dataset.analysis.create",
        actor_kind="user",
        actor_user_id=current_user.id,
        entity_type="analysis_job",
        entity_id=analysis_job.id,
        metadata={
            "workspace_id": str(file_record.workspace_id),
            "dataset_id": str(dataset.id),
            "analysis_type": analysis_job.analysis_type,
            "selected_variable_count": len(payload.selected_variables),
        },
        request=request,
    )
    await db.flush()

    try:
        local_path = local_path_from_storage_uri(
            storage_root=settings.local_storage_root,
            storage_uri=file_record.storage_uri,
        )
        computed_result = run_dataset_analysis(
            local_path,
            question=payload.natural_language_question,
            analysis_type=payload.analysis_type,
            selected_variables=payload.selected_variables,
            profile=dataset.profile_json,
        )
        chart_files = _persist_chart_artifacts(
            db=db,
            settings=settings,
            workspace_id=file_record.workspace_id,
            current_user=current_user,
            analysis_job=analysis_job,
            computed_result=computed_result,
        )
        explanation = await _interpret_analysis_result(
            llm=llm,
            prompts=prompts,
            dataset_profile=dataset.profile_json,
            computed_result=computed_result,
            max_payload_chars=settings.max_llm_payload_chars,
        )
        analysis_job.analysis_type = computed_result["analysis_type"]
        analysis_job.selected_variables_json = computed_result["selected_variables"]
        analysis_job.result_json = {
            **computed_result,
            "gpt_interpretation": explanation,
            "gpt_payload_raw_rows_included": False,
        }
        analysis_job.chart_files_json = chart_files
        analysis_job.status = "completed"
        analysis_job.finished_at = datetime.now(UTC)
        await write_audit_log(
            db,
            action="dataset.analysis.complete",
            actor_kind="system",
            actor_user_id=current_user.id,
            entity_type="analysis_job",
            entity_id=analysis_job.id,
            metadata={
                "workspace_id": str(file_record.workspace_id),
                "dataset_id": str(dataset.id),
                "analysis_type": analysis_job.analysis_type,
                "status": analysis_job.status,
            },
            request=request,
        )
        await db.commit()
        await db.refresh(analysis_job)
        return AnalysisJobResponse(analysis_job=_analysis_job_out(analysis_job))
    except DatasetAnalysisError as exc:
        await _mark_analysis_job_failed(
            db=db,
            request=request,
            analysis_job=analysis_job,
            dataset=dataset,
            workspace_id=file_record.workspace_id,
            current_user=current_user,
            error=str(exc),
        )
        raise HTTPException(status_code=status.HTTP_400_BAD_REQUEST, detail=str(exc)) from exc
    except Exception as exc:
        await _mark_analysis_job_failed(
            db=db,
            request=request,
            analysis_job=analysis_job,
            dataset=dataset,
            workspace_id=file_record.workspace_id,
            current_user=current_user,
            error="Analysis job failed",
        )
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Analysis job failed",
        ) from exc


@router.get("/datasets/{dataset_id}/analysis-jobs", response_model=AnalysisJobListResponse)
async def list_analysis_jobs(
    dataset_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AnalysisJobListResponse:
    dataset, file_record = await _dataset_with_file_or_404(db, dataset_id)
    workspace = await _get_workspace_or_404(db, file_record.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    result = await db.execute(
        select(AnalysisJob)
        .where(AnalysisJob.dataset_id == dataset.id)
        .order_by(AnalysisJob.created_at.desc())
    )
    return AnalysisJobListResponse(
        analysis_jobs=[_analysis_job_out(job) for job in result.scalars().all()]
    )


@router.get("/analysis-jobs/{analysis_job_id}", response_model=AnalysisJobResponse)
async def get_analysis_job(
    analysis_job_id: UUID,
    current_user: User = Depends(get_current_user),
    db: AsyncSession = Depends(get_db_session),
) -> AnalysisJobResponse:
    analysis_job = await db.get(AnalysisJob, analysis_job_id)
    if analysis_job is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Analysis job not found")
    workspace = await _get_workspace_or_404(db, analysis_job.workspace_id)
    await ensure_can_read_workspace(db, user=current_user, workspace=workspace)
    return AnalysisJobResponse(analysis_job=_analysis_job_out(analysis_job))


async def _dataset_with_file_or_404(db: AsyncSession, dataset_id: UUID) -> tuple[Dataset, File]:
    result = await db.execute(
        select(Dataset, File).join(File, Dataset.file_id == File.id).where(Dataset.id == dataset_id)
    )
    row = result.one_or_none()
    if row is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Dataset not found")
    return row


def _analysis_job_out(analysis_job: AnalysisJob) -> AnalysisJobOut:
    return AnalysisJobOut(
        id=analysis_job.id,
        dataset_id=analysis_job.dataset_id,
        workspace_id=analysis_job.workspace_id,
        created_by=analysis_job.created_by,
        question=analysis_job.question,
        analysis_type=analysis_job.analysis_type,
        selected_variables_json=analysis_job.selected_variables_json,
        status=analysis_job.status,
        result_json=analysis_job.result_json,
        chart_files_json=analysis_job.chart_files_json,
        error=analysis_job.error,
        created_at=analysis_job.created_at,
        finished_at=analysis_job.finished_at,
    )


def _persist_chart_artifacts(
    *,
    db: AsyncSession,
    settings: Settings,
    workspace_id: UUID,
    current_user: User,
    analysis_job: AnalysisJob,
    computed_result: dict[str, Any],
) -> list[dict[str, Any]]:
    chart = computed_result.get("chart")
    if not isinstance(chart, dict):
        return []
    svg = _chart_to_svg(chart)
    if not svg:
        return []
    content = svg.encode("utf-8")
    storage_uri, sha256 = save_workspace_file(
        storage_root=settings.local_storage_root,
        workspace_id=workspace_id,
        filename=f"analysis-{analysis_job.id}.svg",
        content=content,
    )
    file_id = uuid4()
    file_record = File(
        id=file_id,
        workspace_id=workspace_id,
        uploaded_by=current_user.id,
        kind=FileKind.REPORT_ASSET,
        storage_uri=storage_uri,
        mime="image/svg+xml",
        size_bytes=len(content),
        sha256=sha256,
    )
    db.add(file_record)
    return [
        {
            "file_id": str(file_id),
            "storage_uri": storage_uri,
            "mime": "image/svg+xml",
            "filename": f"analysis-{analysis_job.id}.svg",
            "chart_type": chart.get("type"),
        }
    ]


def _chart_to_svg(chart: dict[str, Any]) -> str | None:
    chart_type = chart.get("type")
    if chart_type == "bar":
        return _bars_to_svg(chart.get("title"), chart.get("bars"))
    if chart_type == "histogram":
        return _bars_to_svg(chart.get("title"), chart.get("bins"))
    if chart_type == "scatter":
        return _scatter_to_svg(chart)
    return None


def _bars_to_svg(title: Any, bars_value: Any) -> str | None:
    if not isinstance(bars_value, list):
        return None
    bars = [
        {
            "label": str(item.get("label")),
            "count": float(item.get("count") or 0),
        }
        for item in bars_value
        if isinstance(item, dict)
    ][:20]
    if not bars:
        return None
    max_count = max([bar["count"] for bar in bars] + [1])
    rows = []
    for index, bar in enumerate(bars):
        y = 52 + index * 24
        width = max(2, int((bar["count"] / max_count) * 460))
        rows.append(
            f'<text x="16" y="{y + 13}" font-size="11" fill="#cbd5e1">'
            f"{escape(bar['label'][:40])}</text>"
        )
        rows.append(f'<rect x="170" y="{y}" width="{width}" height="16" fill="#67e8f9" rx="4" />')
        rows.append(
            f'<text x="{180 + width}" y="{y + 13}" font-size="11" fill="#cbd5e1">'
            f"{int(bar['count'])}</text>"
        )
    height = 80 + len(bars) * 24
    return (
        f'<svg xmlns="http://www.w3.org/2000/svg" width="700" height="{height}" '
        f'viewBox="0 0 700 {height}">'
        '<rect width="100%" height="100%" fill="#020617" />'
        f'<text x="16" y="28" font-size="18" fill="#f8fafc">{escape(str(title or "Chart"))}</text>'
        f"{''.join(rows)}</svg>"
    )


def _scatter_to_svg(chart: dict[str, Any]) -> str | None:
    cells_value = chart.get("cells")
    if not isinstance(cells_value, list):
        return None
    cells = [
        {
            "x_bin": int(item.get("x_bin")),
            "y_bin": int(item.get("y_bin")),
            "count": int(item.get("count") or 0),
        }
        for item in cells_value
        if isinstance(item, dict)
        and item.get("x_bin") is not None
        and item.get("y_bin") is not None
    ][:100]
    if not cells:
        return None
    max_count = max([cell["count"] for cell in cells] + [1])
    grid_bins = int(chart.get("grid_bins") or 10)
    circles = []
    for cell in cells:
        x = 70 + ((cell["x_bin"] + 0.5) / grid_bins) * 560
        y = 360 - ((cell["y_bin"] + 0.5) / grid_bins) * 300
        radius = 3 + (cell["count"] / max_count) * 8
        circles.append(
            f'<circle cx="{x:.2f}" cy="{y:.2f}" r="{radius:.2f}" fill="#67e8f9" opacity="0.75" />'
        )
    title = escape(str(chart.get("title") or "Scatter chart"))
    return (
        '<svg xmlns="http://www.w3.org/2000/svg" width="700" height="420" viewBox="0 0 700 420">'
        '<rect width="100%" height="100%" fill="#020617" />'
        f'<text x="16" y="28" font-size="18" fill="#f8fafc">{title}</text>'
        '<line x1="70" y1="360" x2="630" y2="360" stroke="#475569" />'
        '<line x1="70" y1="60" x2="70" y2="360" stroke="#475569" />'
        f"{''.join(circles)}</svg>"
    )


async def _interpret_analysis_result(
    *,
    llm: LLMRegistry,
    prompts: PromptRegistry,
    dataset_profile: dict[str, Any],
    computed_result: dict[str, Any],
    max_payload_chars: int,
) -> dict[str, Any]:
    prompt = prompts.get("dataset_analysis_interpretation")
    payload = {
        "dataset_profile": dataset_profile_for_llm(dataset_profile),
        "computed_result_json": analysis_result_for_llm(computed_result),
        "privacy_rules": {
            "raw_dataset_rows_sent_to_gpt": False,
            "full_dataset_sent_to_gpt": False,
            "only_computed_results_and_profile_summary": True,
        },
    }
    payload_json = json.dumps(payload, sort_keys=True)
    if len(payload_json) > max_payload_chars:
        raise DatasetAnalysisError(
            f"Analysis interpretation payload exceeds configured limit of {max_payload_chars} characters"
        )
    completion = await llm.provider.complete(
        model=llm.models.main,
        messages=[
            LLMMessage(role="system", content=prompt.template),
            LLMMessage(role="user", content=payload_json),
        ],
        response_format="json_object",
        temperature=0.2,
    )
    try:
        parsed = json.loads(completion.content)
    except json.JSONDecodeError:
        parsed = {}
    return _normalize_analysis_interpretation(parsed)


def _normalize_analysis_interpretation(output: dict[str, Any]) -> dict[str, Any]:
    return {
        "plain_language_summary": _safe_analysis_text(
            output.get("plain_language_summary"),
            "Python computed the requested exploratory dataset analysis.",
        ),
        "computed_findings": _safe_analysis_string_list(output.get("computed_findings")),
        "limitations": [
            *_safe_analysis_string_list(output.get("limitations")),
            "Exploratory analysis only; computed summaries do not establish causality or clinical proof.",
            "Phase 3B does not compute p-values or statistical significance tests.",
        ],
        "cleaning_or_quality_notes": _safe_analysis_string_list(
            output.get("cleaning_or_quality_notes")
        ),
        "suggested_next_analyses": _safe_analysis_string_list(
            output.get("suggested_next_analyses")
        ),
        "safety_note": _safe_analysis_text(
            output.get("safety_note"),
            "Research support only. Do not use this output for patient-specific conclusions.",
        ),
    }


def _safe_text(value: Any, fallback: str) -> str:
    if isinstance(value, str) and value.strip():
        return value.strip()
    return fallback


def _safe_string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


def _safe_analysis_text(value: Any, fallback: str) -> str:
    return _remove_significance_language(_safe_text(value, fallback))


def _safe_analysis_string_list(value: Any) -> list[str]:
    return [_remove_significance_language(item) for item in _safe_string_list(value)]


def _remove_significance_language(text: str) -> str:
    return (
        text.replace("statistically significant", "observed in this exploratory output")
        .replace("Statistically significant", "Observed in this exploratory output")
        .replace("significant", "notable")
        .replace("Significant", "Notable")
    )


async def _mark_analysis_job_failed(
    *,
    db: AsyncSession,
    request: Request,
    analysis_job: AnalysisJob,
    dataset: Dataset,
    workspace_id: UUID,
    current_user: User,
    error: str,
) -> None:
    analysis_job.status = "failed"
    analysis_job.error = error
    analysis_job.finished_at = datetime.now(UTC)
    await write_audit_log(
        db,
        action="dataset.analysis.fail",
        actor_kind="system",
        actor_user_id=current_user.id,
        entity_type="analysis_job",
        entity_id=analysis_job.id,
        metadata={
            "workspace_id": str(workspace_id),
            "dataset_id": str(dataset.id),
            "analysis_type": analysis_job.analysis_type,
            "status": analysis_job.status,
        },
        request=request,
    )
    await db.commit()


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

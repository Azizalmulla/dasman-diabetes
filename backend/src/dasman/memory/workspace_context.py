from __future__ import annotations

import json
from typing import Any
from uuid import UUID

from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.db.models.agent import AgentRun
from dasman.db.models.content import (
    AnalysisJob,
    Dataset,
    File,
    Image,
    LiteratureResult,
    Message,
    Report,
)
from dasman.db.models.workspace import WorkspaceResearchState
from dasman.evidence.status import resolve_evidence_status
from dasman.memory.context_budgeter import ContextBudgeter
from dasman.workflows import normalize_workflow_id

MEMORY_CONTEXT_MAX_CHARS = 8_000
EXCERPT_CHARS = 600

class WorkspaceContextBuilder:
    """Build a capped, metadata-only research context for a single workspace."""

    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def build(self, workspace_id: UUID) -> dict[str, Any]:
        state = await self._state(workspace_id)
        context = {
            "workspace_id": str(workspace_id),
            "research_state": _state_payload(state),
            "source_material": {
                "recent_messages": await self._recent_messages(workspace_id),
                "recent_agent_runs": await self._recent_agent_runs(workspace_id),
                "hypotheses": await self._hypotheses(workspace_id),
                "reports": await self._reports(workspace_id),
                "datasets": await self._datasets(workspace_id),
                "images": await self._images(workspace_id),
                "files": await self._files(workspace_id),
                "literature_results": await self._literature_results(workspace_id),
                "analysis_jobs": await self._analysis_jobs(workspace_id),
            },
            "live_counts": await self._live_counts(workspace_id),
            "safety_rules": {
                "workspace_scoped_only": True,
                "raw_dataset_rows_included": False,
                "raw_image_bytes_included": False,
                "api_keys_or_secrets_included": False,
                "backend_owned_sources_only": True,
            },
        }
        return _cap_context(context)

    async def _state(self, workspace_id: UUID) -> WorkspaceResearchState | None:
        result = await self.db.execute(
            select(WorkspaceResearchState).where(
                WorkspaceResearchState.workspace_id == workspace_id
            )
        )
        return result.scalar_one_or_none()

    async def _recent_messages(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(Message)
            .where(Message.workspace_id == workspace_id)
            .order_by(Message.created_at.desc())
            .limit(8)
        )
        messages = list(result.scalars())
        return [
            {
                "role": message.role.value,
                "excerpt": _truncate(message.content_md),
                "agent_run_id": str(message.agent_run_id) if message.agent_run_id else None,
                "created_at": message.created_at.isoformat(),
            }
            for message in reversed(messages)
        ]

    async def _recent_agent_runs(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(AgentRun)
            .where(AgentRun.workspace_id == workspace_id)
            .order_by(AgentRun.started_at.desc())
            .limit(8)
        )
        return [
            {
                "id": str(run.id),
                "mode": normalize_workflow_id(run.mode.value),
                "status": run.status.value,
                "prompt": _truncate(str(run.input_json.get("prompt") or "")),
                "original_user_prompt": _truncate(
                    str(run.input_json.get("original_user_prompt") or "")
                ),
                "resolved_prompt": _truncate(str(run.input_json.get("resolved_prompt") or "")),
                "evidence_status": resolve_evidence_status(agent_run=run),
                "started_at": run.started_at.isoformat(),
            }
            for run in result.scalars()
        ]

    async def _hypotheses(self, workspace_id: UUID) -> list[dict[str, Any]]:
        # Phase Memory-1 mostly uses workspace_research_state; persisted hypothesis rows are
        # included if future workflows populate them.
        from dasman.db.models.content import Hypothesis

        result = await self.db.execute(
            select(Hypothesis)
            .where(Hypothesis.workspace_id == workspace_id)
            .order_by(Hypothesis.created_at.desc())
            .limit(6)
        )
        return [
            {
                "id": str(item.id),
                "excerpt": _truncate(item.content_md),
                "scores": item.scores_json,
                "evidence": item.evidence_json,
                "status": item.status.value,
            }
            for item in result.scalars()
        ]

    async def _reports(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(Report)
            .where(Report.workspace_id == workspace_id)
            .order_by(Report.created_at.desc())
            .limit(6)
        )
        return [
            {
                "id": str(report.id),
                "kind": report.kind.value,
                "status": report.status.value,
                "excerpt": _truncate(report.content_md),
                "created_at": report.created_at.isoformat(),
            }
            for report in result.scalars()
        ]

    async def _datasets(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(Dataset, File)
            .join(File, Dataset.file_id == File.id)
            .where(File.workspace_id == workspace_id)
            .order_by(Dataset.created_at.desc())
            .limit(6)
        )
        return [
            {
                "dataset_id": str(dataset.id),
                "file_id": str(file_record.id),
                "filename": dataset.schema_json.get("filename"),
                "status": dataset.status.value,
                "profile_summary": _dataset_profile_summary(dataset.profile_json),
            }
            for dataset, file_record in result.all()
        ]

    async def _images(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(Image, File)
            .join(File, Image.file_id == File.id)
            .where(File.workspace_id == workspace_id)
            .order_by(Image.created_at.desc())
            .limit(6)
        )
        return [
            {
                "image_id": str(image.id),
                "file_id": str(file_record.id),
                "filename": image.metadata_json.get("filename"),
                "mime": file_record.mime,
                "size_bytes": file_record.size_bytes,
            }
            for image, file_record in result.all()
        ]

    async def _files(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(File)
            .where(File.workspace_id == workspace_id)
            .order_by(File.created_at.desc())
            .limit(8)
        )
        return [
            {
                "file_id": str(file_record.id),
                "kind": file_record.kind.value,
                "filename": _filename_from_storage_uri(file_record.storage_uri),
                "mime": file_record.mime,
                "size_bytes": file_record.size_bytes,
            }
            for file_record in result.scalars()
        ]

    async def _literature_results(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(LiteratureResult)
            .where(LiteratureResult.workspace_id == workspace_id)
            .order_by(LiteratureResult.retrieved_at.desc())
            .limit(5)
        )
        return [
            {
                "id": str(item.id),
                "source": item.source,
                "query": _truncate(item.query, 240),
                "item_count": len(item.items_json or []),
                "retrieved_at": item.retrieved_at.isoformat(),
            }
            for item in result.scalars()
        ]

    async def _analysis_jobs(self, workspace_id: UUID) -> list[dict[str, Any]]:
        result = await self.db.execute(
            select(AnalysisJob)
            .where(AnalysisJob.workspace_id == workspace_id)
            .order_by(AnalysisJob.created_at.desc())
            .limit(5)
        )
        return [
            {
                "id": str(job.id),
                "dataset_id": str(job.dataset_id),
                "question": _truncate(job.question, 240),
                "analysis_type": job.analysis_type,
                "status": job.status,
                "raw_rows_included": False,
            }
            for job in result.scalars()
        ]

    async def _live_counts(self, workspace_id: UUID) -> dict[str, int]:
        async def count(query) -> int:
            result = await self.db.execute(query)
            return int(result.scalar_one() or 0)

        return {
            "runs": await count(
                select(func.count()).select_from(AgentRun).where(AgentRun.workspace_id == workspace_id)
            ),
            "reports": await count(
                select(func.count()).select_from(Report).where(Report.workspace_id == workspace_id)
            ),
            "datasets": await count(
                select(func.count())
                .select_from(Dataset)
                .join(File, Dataset.file_id == File.id)
                .where(File.workspace_id == workspace_id)
            ),
            "images": await count(
                select(func.count())
                .select_from(Image)
                .join(File, Image.file_id == File.id)
                .where(File.workspace_id == workspace_id)
            ),
            "files": await count(
                select(func.count()).select_from(File).where(File.workspace_id == workspace_id)
            ),
            "literature_results": await count(
                select(func.count())
                .select_from(LiteratureResult)
                .where(LiteratureResult.workspace_id == workspace_id)
            ),
            "analysis_jobs": await count(
                select(func.count())
                .select_from(AnalysisJob)
                .where(AnalysisJob.workspace_id == workspace_id)
            ),
        }


def resolve_followup_prompt(prompt: str, memory_context: dict[str, Any]) -> str:
    return ContextBudgeter(memory_context).resolve_followup_prompt(prompt)


def _state_payload(state: WorkspaceResearchState | None) -> dict[str, Any]:
    if state is None:
        return {"has_memory": False}
    return {
        "has_memory": True,
        "current_research_goal": state.current_research_goal,
        "active_hypotheses": state.active_hypotheses_json[:5],
        "evidence_map": state.evidence_map_json,
        "mechanisms": state.mechanisms_json[:8],
        "artifacts": _semantic_artifacts(state.artifacts_json),
        "research_brain": _research_brain_payload(state.artifacts_json),
        "strongest_direction": state.strongest_direction_json,
        "open_questions": state.open_questions_json[:8],
        "next_steps": state.next_steps_json[:8],
        "updated_at": state.updated_at.isoformat(),
    }


def _cap_context(context: dict[str, Any]) -> dict[str, Any]:
    encoded = json.dumps(context, default=str)
    if len(encoded) <= MEMORY_CONTEXT_MAX_CHARS:
        return context
    context["source_material"] = {
        "recent_messages": context.get("source_material", {}).get("recent_messages", [])[-4:],
        "recent_agent_runs": context.get("source_material", {}).get("recent_agent_runs", [])[:4],
    }
    encoded = json.dumps(context, default=str)
    if len(encoded) <= MEMORY_CONTEXT_MAX_CHARS:
        return context
    state = context.get("research_state", {})
    if isinstance(state, dict):
        state["active_hypotheses"] = state.get("active_hypotheses", [])[:3]
        state["mechanisms"] = state.get("mechanisms", [])[:4]
        state["open_questions"] = state.get("open_questions", [])[:4]
        state["next_steps"] = state.get("next_steps", [])[:4]
    return context


def _semantic_artifacts(value: dict | None) -> dict[str, Any]:
    artifacts = value if isinstance(value, dict) else {}
    return {
        "generated_reports": list(artifacts.get("generated_reports") or [])[:8],
        "latest_outputs": list(artifacts.get("latest_outputs") or [])[:10],
        "creative_provenance": list(artifacts.get("creative_provenance") or [])[:8],
        "discovery_execution_brief": list(
            artifacts.get("discovery_execution_brief") or []
        )[:4],
    }


def _research_brain_payload(value: dict | None) -> dict[str, Any]:
    artifacts = value if isinstance(value, dict) else {}
    brain = artifacts.get("research_brain") if isinstance(artifacts.get("research_brain"), dict) else {}
    if not brain:
        return {"version": "2.0", "has_structured_memory": False}
    categories = [
        "research_focus",
        "active_hypotheses",
        "evidence_gaps",
        "datasets_and_modalities",
        "population_context",
        "methods_preferences",
        "rejected_or_weak_ideas",
        "promising_next_steps",
    ]
    return {
        "version": brain.get("version") or "2.0",
        "has_structured_memory": True,
        "memory_policy": brain.get("memory_policy") or {},
        **{category: list(brain.get(category) or [])[:8] for category in categories},
    }


def _truncate(value: str | None, max_chars: int = EXCERPT_CHARS) -> str:
    text = str(value or "").strip()
    return text if len(text) <= max_chars else f"{text[:max_chars].rstrip()}..."


def _dataset_profile_summary(profile: dict | None) -> dict[str, Any] | None:
    if not isinstance(profile, dict):
        return None
    return {
        "row_count": profile.get("row_count"),
        "column_count": profile.get("column_count"),
        "columns": profile.get("columns", [])[:20],
        "raw_rows_included": False,
    }


def _filename_from_storage_uri(storage_uri: str) -> str:
    name = storage_uri.rsplit("/", 1)[-1]
    parts = name.split("-", 1)
    return parts[1] if len(parts) == 2 else name

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.db.models.agent import AgentRun
from dasman.db.models.workspace import WorkspaceResearchState


async def update_memory_from_discovery_lab(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    agent_run: AgentRun,
    final_output: dict[str, Any],
    original_user_prompt: str,
    resolved_prompt: str,
) -> WorkspaceResearchState:
    state = await _get_or_create_state(db, workspace_id)
    state.current_research_goal = _text(
        final_output.get("research_goal_interpretation")
        or final_output.get("idea_interpretation")
        or resolved_prompt
        or original_user_prompt
    )
    state.active_hypotheses_json = _active_hypotheses(final_output)
    state.evidence_map_json = _evidence_map(final_output)
    state.mechanisms_json = _mechanisms(final_output)
    state.artifacts_json = _artifacts(agent_run, final_output)
    state.strongest_direction_json = _strongest_direction(final_output)
    state.open_questions_json = _open_questions(final_output)
    state.next_steps_json = _next_steps(final_output)
    state.updated_at = datetime.now(UTC)
    await db.flush()
    return state


async def _get_or_create_state(
    db: AsyncSession, workspace_id: UUID
) -> WorkspaceResearchState:
    result = await db.execute(
        select(WorkspaceResearchState).where(
            WorkspaceResearchState.workspace_id == workspace_id
        )
    )
    state = result.scalar_one_or_none()
    if state is not None:
        return state
    state = WorkspaceResearchState(
        workspace_id=workspace_id,
        active_hypotheses_json=[],
        evidence_map_json={},
        mechanisms_json=[],
        artifacts_json={},
        strongest_direction_json={},
        open_questions_json=[],
        next_steps_json=[],
    )
    db.add(state)
    await db.flush()
    return state


def _active_hypotheses(output: dict[str, Any]) -> list[dict[str, Any]]:
    hypotheses = output.get("generated_hypotheses")
    if not isinstance(hypotheses, list):
        hypotheses = output.get("hypotheses")
    if not isinstance(hypotheses, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in hypotheses[:8]:
        if not isinstance(item, dict):
            continue
        normalized.append(
            {
                "short_title": _text(item.get("short_title") or item.get("title")),
                "hypothesis": _text(item.get("hypothesis") or item.get("idea")),
                "hypothesis_type": _text(item.get("hypothesis_type")),
                "possible_mechanism": _text(item.get("possible_mechanism")),
                "novelty_score": item.get("novelty_score"),
                "impact_score": item.get("impact_score"),
                "feasibility_score": item.get("feasibility_score"),
                "evidence_strength": _text(item.get("evidence_strength")),
                "supporting_source_ids": _string_list(item.get("supporting_source_ids"))[:8],
                "required_data": _string_list(item.get("required_data"))[:8],
                "confounders": _string_list(item.get("confounders"))[:8],
                "next_experiment": _text(item.get("next_experiment")),
                "critic_review": _text(item.get("critic_review")),
                "validation_needed": _text(item.get("validation_needed")),
            }
        )
    return normalized


def _evidence_map(output: dict[str, Any]) -> dict[str, Any]:
    sources = output.get("sources_used")
    claims = output.get("evidence_backed_claims")
    gaps = output.get("unsupported_or_missing_evidence")
    source_items = sources if isinstance(sources, list) else []
    open_targets = [
        {
            "source_id": _text(source.get("source_id")),
            "title": _text(source.get("title")),
            "external_id": _text(source.get("external_id")),
            "url": source.get("url"),
        }
        for source in source_items
        if isinstance(source, dict) and source.get("source_type") == "open_targets"
    ][:10]
    return {
        "evidence_status": _text(output.get("evidence_status")),
        "supporting_claims": [
            {
                "claim": _text(claim.get("claim")),
                "source_ids": _string_list(claim.get("source_ids"))[:8],
                "confidence": _text(claim.get("confidence")),
            }
            for claim in (claims if isinstance(claims, list) else [])[:12]
            if isinstance(claim, dict)
        ],
        "sources": [
            {
                "source_id": _text(source.get("source_id")),
                "source_type": _text(source.get("source_type")),
                "title": _text(source.get("title")),
                "url": source.get("url"),
                "year_or_date": source.get("year_or_date"),
            }
            for source in source_items[:20]
            if isinstance(source, dict)
        ],
        "open_targets": open_targets,
        "limitations_or_weak_evidence": [
            {
                "gap": _text(gap.get("gap")),
                "why_it_matters": _text(gap.get("why_it_matters")),
            }
            for gap in (gaps if isinstance(gaps, list) else [])[:10]
            if isinstance(gap, dict)
        ],
    }


def _mechanisms(output: dict[str, Any]) -> list[dict[str, Any]]:
    mechanisms: list[dict[str, Any]] = []
    for hypothesis in _active_hypotheses(output):
        if hypothesis.get("possible_mechanism"):
            mechanisms.append(
                {
                    "source": hypothesis.get("short_title") or "hypothesis",
                    "mechanism": hypothesis["possible_mechanism"],
                }
            )
    reasoning = output.get("ai_generated_reasoning")
    for item in reasoning if isinstance(reasoning, list) else []:
        if not isinstance(item, dict):
            continue
        if item.get("reasoning_type") in {"mechanism", "cross_domain_link", "hypothesis"}:
            mechanisms.append(
                {
                    "source": _text(item.get("id") or item.get("reasoning_type")),
                    "mechanism": _text(item.get("idea")),
                    "speculative_level": _text(item.get("speculative_level")),
                    "validation": _text(item.get("what_would_validate_it")),
                }
            )
    return mechanisms[:12]


def _artifacts(agent_run: AgentRun, output: dict[str, Any]) -> dict[str, Any]:
    options = {}
    if isinstance(agent_run.input_json, dict):
        options = agent_run.input_json.get("options") or {}
    return {
        "agent_runs": [
            {
                "id": str(agent_run.id),
                "mode": agent_run.mode.value,
                "status": agent_run.status.value,
                "model_used": agent_run.model_used,
            }
        ],
        "used_datasets": _string_list(options.get("dataset_ids") or options.get("dataset_id")),
        "used_images": _string_list(options.get("image_ids") or options.get("image_id")),
        "used_files": _string_list(options.get("file_ids") or options.get("file_id")),
        "generated_reports": [],
        "raw_dataset_rows_included": False,
        "raw_image_bytes_included": False,
        "source_count": len(output.get("sources_used") or []),
    }


def _strongest_direction(output: dict[str, Any]) -> dict[str, Any]:
    program = output.get("research_program")
    if isinstance(program, dict):
        return {
            "direction": _text(program.get("strongest_research_direction")),
            "why_this_direction_wins": _text(program.get("why_this_direction_wins")),
            "recommended_first_study": _text(program.get("recommended_first_study")),
            "minimum_dataset_needed": _text(program.get("minimum_dataset_needed")),
            "possible_publication_angle": _text(program.get("possible_publication_angle")),
        }
    hypotheses = _active_hypotheses(output)
    return hypotheses[0] if hypotheses else {}


def _open_questions(output: dict[str, Any]) -> list[dict[str, str]]:
    gaps = output.get("unsupported_or_missing_evidence")
    questions = [
        {
            "question": _text(gap.get("gap")),
            "why_it_matters": _text(gap.get("why_it_matters")),
            "suggested_search_or_data_needed": _text(gap.get("suggested_search_or_data_needed")),
        }
        for gap in (gaps if isinstance(gaps, list) else [])[:10]
        if isinstance(gap, dict)
    ]
    return questions


def _next_steps(output: dict[str, Any]) -> list[str]:
    program = output.get("research_program")
    steps: list[str] = []
    if isinstance(program, dict):
        steps.extend(_string_list(program.get("next_3_steps")))
        first_study = _text(program.get("recommended_first_study"))
        if first_study:
            steps.append(first_study)
    for hypothesis in _active_hypotheses(output)[:3]:
        next_experiment = _text(hypothesis.get("next_experiment"))
        if next_experiment:
            steps.append(next_experiment)
    return steps[:10]


def _text(value: Any, max_chars: int = 1_000) -> str:
    text = str(value or "").strip()
    return text if len(text) <= max_chars else f"{text[:max_chars].rstrip()}..."


def _string_list(value: Any) -> list[str]:
    if value is None:
        return []
    if isinstance(value, list):
        return [_text(item, 500) for item in value if _text(item, 500)]
    text = _text(value, 500)
    return [text] if text else []

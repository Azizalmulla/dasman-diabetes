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
    return await update_memory_from_workflow(
        db,
        workspace_id=workspace_id,
        agent_run=agent_run,
        final_output=final_output,
        original_user_prompt=original_user_prompt,
        resolved_prompt=resolved_prompt,
    )


async def update_memory_from_workflow(
    db: AsyncSession,
    *,
    workspace_id: UUID,
    agent_run: AgentRun,
    final_output: dict[str, Any],
    original_user_prompt: str,
    resolved_prompt: str,
) -> WorkspaceResearchState:
    state = await _get_or_create_state(db, workspace_id)
    previous = _state_snapshot(state)
    current_goal = _current_goal(final_output, resolved_prompt, original_user_prompt)
    if current_goal:
        state.current_research_goal = current_goal

    active_hypotheses = _active_hypotheses(final_output)
    if active_hypotheses:
        state.active_hypotheses_json = active_hypotheses

    state.evidence_map_json = _merge_evidence_map(
        previous.get("evidence_map_json"), _evidence_map(final_output)
    )

    mechanisms = _mechanisms(final_output)
    if mechanisms:
        state.mechanisms_json = _dedupe_dicts(
            mechanisms + list(previous.get("mechanisms_json") or []),
            key="mechanism",
            limit=12,
        )

    state.artifacts_json = _merge_artifacts(
        previous.get("artifacts_json"), _artifacts(agent_run, final_output)
    )

    strongest_direction = _strongest_direction(final_output)
    if strongest_direction:
        state.strongest_direction_json = strongest_direction

    open_questions = _open_questions(final_output)
    if open_questions:
        state.open_questions_json = _dedupe_dicts(
            open_questions + list(previous.get("open_questions_json") or []),
            key="question",
            limit=12,
        )

    next_steps = _next_steps(final_output)
    if next_steps:
        state.next_steps_json = _dedupe_strings(
            next_steps + list(previous.get("next_steps_json") or []),
            limit=12,
        )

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
        hypotheses = output.get("research_hypotheses")
    if not isinstance(hypotheses, list):
        single = (
            output.get("hypothesis")
            or output.get("hypothesis_or_research_question")
            or output.get("research_question")
        )
        hypotheses = [{"hypothesis": single}] if single else []
    normalized: list[dict[str, Any]] = []
    for item in hypotheses[:8]:
        if not isinstance(item, dict):
            item = {"hypothesis": item}
        normalized.append(
            {
                "short_title": _text(item.get("short_title") or item.get("title")),
                "hypothesis": _text(item.get("hypothesis") or item.get("idea")),
                "hypothesis_type": _text(item.get("hypothesis_type")),
                "possible_mechanism": _text(
                    item.get("possible_mechanism")
                    or item.get("mechanism")
                    or output.get("methods_or_context")
                ),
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
    gaps = (
        output.get("unsupported_or_missing_evidence")
        or output.get("research_gaps")
        or output.get("underexplored_gaps")
    )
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
                "gap": _text(gap.get("gap") or gap.get("issue") or gap.get("limitation")),
                "why_it_matters": _text(gap.get("why_it_matters")),
            }
            for gap in (gaps if isinstance(gaps, list) else [])[:10]
            if isinstance(gap, dict)
        ]
        + [{"gap": item, "why_it_matters": ""} for item in _string_list(output.get("limitations"))],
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
    for item in _string_list(output.get("cross_attachment_connections")):
        mechanisms.append({"source": "combined_attachment", "mechanism": item})
    for item in _string_list(output.get("possible_research_relevance")):
        mechanisms.append({"source": "imaging", "mechanism": item})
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
        "generated_reports": [
            {
                "agent_run_id": str(agent_run.id),
                "report_type": _text(output.get("report_type")),
                "title": _text(output.get("report_title")),
            }
        ]
        if output.get("report_title")
        else [],
        "raw_dataset_rows_included": False,
        "raw_image_bytes_included": False,
        "source_count": len(output.get("sources_used") or []),
        "latest_outputs": [
            {
                "agent_run_id": str(agent_run.id),
                "mode": agent_run.mode.value,
                "summary": _artifact_summary(output),
            }
        ],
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
    if output.get("final_recommendation"):
        recommendation = output.get("final_recommendation")
        if isinstance(recommendation, dict):
            return {
                "direction": _text(output.get("idea_interpretation")),
                "why_this_direction_wins": _text(recommendation.get("reason")),
                "recommendation": _text(recommendation.get("recommendation")),
            }
    if output.get("study_title"):
        return {
            "direction": _text(output.get("study_title")),
            "why_this_direction_wins": _text(output.get("background_rationale")),
            "recommended_first_study": _text(output.get("study_design_type")),
            "possible_publication_angle": _text(output.get("publication_angle")),
        }
    if output.get("report_title"):
        return {
            "direction": _text(output.get("objective") or output.get("report_title")),
            "why_this_direction_wins": _text(output.get("executive_summary")),
            "recommended_first_study": _text(output.get("methods_or_study_design")),
            "possible_publication_angle": _text(output.get("expected_contribution")),
        }
    return hypotheses[0] if hypotheses else {}


def _open_questions(output: dict[str, Any]) -> list[dict[str, str]]:
    gaps = (
        output.get("unsupported_or_missing_evidence")
        or output.get("research_gaps")
        or output.get("underexplored_gaps")
    )
    questions = [
        {
            "question": _text(gap.get("gap")),
            "why_it_matters": _text(gap.get("why_it_matters")),
            "suggested_search_or_data_needed": _text(gap.get("suggested_search_or_data_needed")),
        }
        for gap in (gaps if isinstance(gaps, list) else [])[:10]
        if isinstance(gap, dict)
    ]
    questions.extend(
        {"question": item, "why_it_matters": "", "suggested_search_or_data_needed": ""}
        for item in _string_list(output.get("suggested_follow_up_questions"))
    )
    questions.extend(
        {"question": item, "why_it_matters": "", "suggested_search_or_data_needed": ""}
        for item in _string_list(output.get("possible_follow_up_questions"))
    )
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
    steps.extend(_string_list(output.get("next_steps")))
    steps.extend(_string_list(output.get("recommended_next_steps")))
    steps.extend(_string_list(output.get("suggested_next_steps")))
    steps.extend(_string_list(output.get("suggested_analyses")))
    steps.extend(_string_list(output.get("suggested_review_points")))
    return steps[:10]


def _current_goal(
    output: dict[str, Any], resolved_prompt: str, original_user_prompt: str
) -> str:
    return _text(
        output.get("research_goal_interpretation")
        or output.get("idea_interpretation")
        or output.get("question_interpretation")
        or output.get("research_question")
        or output.get("objective")
        or output.get("dataset_overview")
        or output.get("overall_summary")
        or output.get("document_summary")
        or resolved_prompt
        or original_user_prompt
    )


def _state_snapshot(state: WorkspaceResearchState) -> dict[str, Any]:
    return {
        "active_hypotheses_json": list(state.active_hypotheses_json or []),
        "evidence_map_json": dict(state.evidence_map_json or {}),
        "mechanisms_json": list(state.mechanisms_json or []),
        "artifacts_json": dict(state.artifacts_json or {}),
        "strongest_direction_json": dict(state.strongest_direction_json or {}),
        "open_questions_json": list(state.open_questions_json or []),
        "next_steps_json": list(state.next_steps_json or []),
    }


def _merge_evidence_map(previous: Any, current: dict[str, Any]) -> dict[str, Any]:
    previous_map = previous if isinstance(previous, dict) else {}
    return {
        "evidence_status": current.get("evidence_status") or previous_map.get("evidence_status"),
        "supporting_claims": _dedupe_dicts(
            list(current.get("supporting_claims") or [])
            + list(previous_map.get("supporting_claims") or []),
            key="claim",
            limit=16,
        ),
        "sources": _dedupe_dicts(
            list(current.get("sources") or []) + list(previous_map.get("sources") or []),
            key="source_id",
            limit=24,
        ),
        "open_targets": _dedupe_dicts(
            list(current.get("open_targets") or [])
            + list(previous_map.get("open_targets") or []),
            key="external_id",
            limit=12,
        ),
        "limitations_or_weak_evidence": _dedupe_dicts(
            list(current.get("limitations_or_weak_evidence") or [])
            + list(previous_map.get("limitations_or_weak_evidence") or []),
            key="gap",
            limit=16,
        ),
    }


def _merge_artifacts(previous: Any, current: dict[str, Any]) -> dict[str, Any]:
    previous_map = previous if isinstance(previous, dict) else {}
    merged: dict[str, Any] = {
        "agent_runs": _dedupe_dicts(
            list(current.get("agent_runs") or []) + list(previous_map.get("agent_runs") or []),
            key="id",
            limit=12,
        ),
        "used_datasets": _dedupe_strings(
            list(current.get("used_datasets") or []) + list(previous_map.get("used_datasets") or []),
            limit=12,
        ),
        "used_images": _dedupe_strings(
            list(current.get("used_images") or []) + list(previous_map.get("used_images") or []),
            limit=12,
        ),
        "used_files": _dedupe_strings(
            list(current.get("used_files") or []) + list(previous_map.get("used_files") or []),
            limit=12,
        ),
        "generated_reports": _dedupe_dicts(
            list(current.get("generated_reports") or [])
            + list(previous_map.get("generated_reports") or []),
            key="agent_run_id",
            limit=8,
        ),
        "latest_outputs": _dedupe_dicts(
            list(current.get("latest_outputs") or [])
            + list(previous_map.get("latest_outputs") or []),
            key="agent_run_id",
            limit=10,
        ),
        "raw_dataset_rows_included": False,
        "raw_image_bytes_included": False,
    }
    return merged


def _artifact_summary(output: dict[str, Any]) -> str:
    return _text(
        output.get("overall_summary")
        or output.get("executive_summary")
        or output.get("document_summary")
        or output.get("dataset_overview")
        or output.get("image_quality")
        or output.get("question_interpretation")
        or output.get("idea_interpretation")
        or output.get("research_question"),
        600,
    )


def _dedupe_dicts(items: list[dict[str, Any]], *, key: str, limit: int) -> list[dict[str, Any]]:
    seen: set[str] = set()
    deduped: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        value = _text(item.get(key) or item)
        if not value or value in seen:
            continue
        seen.add(value)
        deduped.append(item)
        if len(deduped) >= limit:
            break
    return deduped


def _dedupe_strings(items: list[Any], *, limit: int) -> list[str]:
    seen: set[str] = set()
    deduped: list[str] = []
    for item in items:
        text = _text(item, 500)
        if not text or text in seen:
            continue
        seen.add(text)
        deduped.append(text)
        if len(deduped) >= limit:
            break
    return deduped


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

from __future__ import annotations

from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.db.models.agent import AgentRun
from dasman.db.models.workspace import WorkspaceResearchState
from dasman.evidence.status import resolve_evidence_status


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
    execution = _execution_brief(output)
    execution_hypotheses = [
        execution.get("primary_hypothesis"),
        execution.get("secondary_hypothesis"),
        execution.get("intervention_or_modification_hypothesis"),
    ]
    execution_items = [
        {
            "short_title": _text(item.get("label")),
            "hypothesis": _text(item.get("hypothesis")),
            "hypothesis_type": "evidence_inspired",
            "possible_mechanism": _text(
                " -> ".join(_string_list(execution.get("mechanistic_model", {}).get("steps")))
            ),
            "evidence_strength": _text(
                execution.get("scientific_rigor_panel", {}).get("evidence_strength")
            ),
            "next_experiment": _text(
                execution.get("execution_roadmap", {}).get("pilot_study")
            ),
            "validation_needed": _text(
                execution.get("clinical_translation_pathway", {}).get("validation_required")
            ),
        }
        for item in execution_hypotheses
        if isinstance(item, dict) and _text(item.get("hypothesis"))
    ]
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
                "creative_leap_type": _text(item.get("creative_leap_type")),
                "evidence_basis": _string_list(item.get("evidence_basis"))[:8],
                "mechanism_basis": _text(item.get("mechanism_basis")),
                "speculation_level": _text(
                    item.get("speculation_level") or item.get("speculative_level")
                ),
                "falsification_path": _text(
                    item.get("falsification_path") or item.get("falsification_test")
                ),
                "translation_stage": _text(item.get("translation_stage")),
                "unresolved_assumptions": _string_list(item.get("unresolved_assumptions"))[:8],
            }
        )
    speculative = output.get("speculative_testable_hypotheses")
    for item in (speculative if isinstance(speculative, list) else [])[:4]:
        if not isinstance(item, dict):
            continue
        hypothesis = _text(item.get("hypothesis"))
        if not hypothesis:
            continue
        normalized.append(
            {
                "short_title": _text(item.get("research_direction") or hypothesis, 160),
                "hypothesis": hypothesis,
                "hypothesis_type": "speculative_testable",
                "possible_mechanism": _text(item.get("mechanism_basis")),
                "evidence_strength": "speculative",
                "supporting_source_ids": _string_list(item.get("evidence_basis"))[:8],
                "next_experiment": _text(
                    item.get("validation_path") or item.get("falsification_test")
                ),
                "validation_needed": _text(item.get("validation_path")),
                "creative_leap_type": _text(item.get("creative_leap_type")),
                "evidence_basis": _string_list(item.get("evidence_basis"))[:8],
                "mechanism_basis": _text(item.get("mechanism_basis")),
                "speculation_level": _text(item.get("speculation_level")),
                "falsification_path": _text(item.get("falsification_test")),
                "translation_stage": _text(item.get("translation_stage")),
                "unresolved_assumptions": _string_list(item.get("unresolved_assumptions"))[:8],
            }
        )
    return _dedupe_dicts(execution_items + normalized, key="hypothesis", limit=12)


def _evidence_map(output: dict[str, Any]) -> dict[str, Any]:
    sources = output.get("sources_used")
    claims = output.get("evidence_backed_claims")
    evidence_ledger = output.get("evidence_ledger")
    gaps = (
        output.get("unsupported_or_missing_evidence")
        or output.get("negative_space_gaps")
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
    execution = _execution_brief(output)
    execution_evidence_map = [
        {
            "claim": _text(item.get("claim")),
            "supporting_source_ids": _string_list(item.get("supporting_source_ids"))[:8],
            "supporting_sources": list(item.get("supporting_sources") or [])[:8]
            if isinstance(item.get("supporting_sources"), list)
            else [],
            "evidence_strength": _text(item.get("evidence_strength")),
            "evidence_tier": _text(item.get("evidence_tier")),
            "species_context": _text(item.get("species_context")),
            "gap": _text(item.get("gap")),
            "how_this_study_fills_the_gap": _text(item.get("how_this_study_fills_the_gap")),
        }
        for item in (
            execution.get("evidence_map") if isinstance(execution.get("evidence_map"), list) else []
        )[:12]
        if isinstance(item, dict)
    ]
    return {
        "evidence_status": resolve_evidence_status(output=output),
        "execution_evidence_map": execution_evidence_map,
        "supporting_claims": [
            {
                "claim": _text(claim.get("claim")),
                "source_ids": _string_list(claim.get("source_ids"))[:8],
                "confidence": _text(claim.get("confidence")),
            }
            for claim in (claims if isinstance(claims, list) else [])[:12]
            if isinstance(claim, dict)
        ],
        "evidence_ledger": [
            {
                "finding": _text(item.get("finding")),
                "evidence_role": _text(item.get("evidence_role")),
                "source_ids": _string_list(item.get("source_ids"))[:8],
                "confidence": _text(item.get("confidence")),
                "evidence_tier": _text(item.get("evidence_tier")),
                "species_context": _text(item.get("species_context")),
                "what_it_does_not_prove": _text(item.get("what_it_does_not_prove")),
                "translation_limitation": _text(item.get("translation_limitation")),
                "dataset_reuse_opportunity": _text(item.get("dataset_reuse_opportunity")),
                "imaging_source_type": _text(item.get("imaging_source_type")),
            }
            for item in (evidence_ledger if isinstance(evidence_ledger, list) else [])[:12]
            if isinstance(item, dict)
        ],
        "sources": [
            {
                "source_id": _text(source.get("source_id")),
                "source_type": _text(source.get("source_type")),
                "title": _text(source.get("title")),
                "url": source.get("url"),
                "year_or_date": source.get("year_or_date"),
                "evidence_tier": _text(source.get("evidence_tier")),
                "species_context": _text(source.get("species_context")),
                "translation_limitation": _text(source.get("translation_limitation")),
                "imaging_source_type": _text(source.get("imaging_source_type")),
                "dataset_reuse_opportunity": _text(source.get("dataset_reuse_opportunity")),
                "access_notes": _text(source.get("access_notes")),
                "license_notes": _text(source.get("license_notes")),
            }
            for source in source_items[:20]
            if isinstance(source, dict)
        ],
        "human_evidence": _sources_by_tier(source_items, "human_evidence"),
        "animal_model_evidence": _sources_by_tier(source_items, "animal_model_evidence"),
        "mechanism_evidence": _sources_by_tier(source_items, "mechanism_evidence"),
        "in_vitro_cell_evidence": _sources_by_tier(source_items, "in_vitro_cell_evidence"),
        "imaging_dataset_evidence": _sources_by_tier(source_items, "imaging_dataset_evidence"),
        "dataset_reuse_opportunities": _dataset_reuse_opportunities(source_items, evidence_ledger),
        "translation_limitations": _translation_limitations(source_items, evidence_ledger),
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
    execution = _execution_brief(output)
    mechanistic_model = execution.get("mechanistic_model")
    if isinstance(mechanistic_model, dict):
        steps = _string_list(mechanistic_model.get("steps"))
        if steps:
            mechanisms.append(
                {
                    "source": "discovery_execution_brief",
                    "mechanism": " -> ".join(steps),
                    "ordered_steps": steps[:8],
                    "pathway_or_process": "mechanistic_model",
                    "evidence_tier": "mechanism_evidence",
                }
            )
    mechanism_map = output.get("mechanism_map")
    for item in mechanism_map if isinstance(mechanism_map, list) else []:
        if not isinstance(item, dict):
            continue
        mechanisms.append(
            {
                "source": "mechanism_map",
                "mechanism": _text(item.get("mechanism")),
                "pathway_or_process": _text(item.get("pathway_or_process")),
                "relevant_targets_or_genes": _string_list(item.get("relevant_targets_or_genes"))[:8],
                "open_targets_source_ids": _string_list(item.get("open_targets_source_ids"))[:8],
                "biomarker_implication": _text(item.get("biomarker_implication")),
                "translation_limitation": _text(item.get("translation_limitation")),
                "evidence_tier": "mechanism_evidence",
            }
        )
    leaps = output.get("mechanistic_leaps")
    for item in leaps if isinstance(leaps, list) else []:
        if not isinstance(item, dict):
            continue
        mechanisms.append(
            {
                "source": "mechanistic_leap",
                "mechanism": _text(item.get("leap")),
                "creative_leap_type": _text(item.get("creative_leap_type")),
                "evidence_basis": _string_list(item.get("evidence_basis"))[:8],
                "mechanism_basis": _text(item.get("mechanism_basis")),
                "speculative_level": _text(item.get("speculation_level")),
                "falsification_path": _text(item.get("falsification_path")),
                "unresolved_assumptions": _string_list(item.get("unresolved_assumptions"))[:8],
            }
        )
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
    execution = _execution_brief(output)
    return {
        "generated_reports": [
            {
                "agent_run_id": str(agent_run.id),
                "report_type": _text(output.get("report_type")),
                "title": _text(output.get("report_title")),
            }
        ]
        if output.get("report_title")
        else [],
        "latest_outputs": [
            {
                "agent_run_id": str(agent_run.id),
                "mode": agent_run.mode.value,
                "summary": _artifact_summary(output),
            }
        ],
        "creative_provenance": _creative_provenance(agent_run, output),
        "discovery_execution_brief": [
            {
                "agent_run_id": str(agent_run.id),
                "research_thesis": _text(execution.get("research_thesis")),
                "evidence_map": list(execution.get("evidence_map") or [])[:8]
                if isinstance(execution.get("evidence_map"), list)
                else [],
                "primary_hypothesis": execution.get("primary_hypothesis") or {},
                "mechanistic_model": execution.get("mechanistic_model") or {},
                "operational_study_design": execution.get("operational_study_design") or {},
                "ai_data_science_plan": execution.get("ai_data_science_plan") or {},
                "scientific_rigor_panel": execution.get("scientific_rigor_panel") or {},
                "execution_roadmap": execution.get("execution_roadmap") or {},
            }
        ]
        if execution
        else [],
    }


def _strongest_direction(output: dict[str, Any]) -> dict[str, Any]:
    execution = _execution_brief(output)
    if execution:
        return {
            "direction": _text(execution.get("research_thesis")),
            "why_this_direction_wins": _text(execution.get("dasman_gcc_relevance")),
            "recommended_first_study": _text(
                execution.get("execution_roadmap", {}).get("pilot_study")
                or execution.get("operational_study_design", {}).get("feasibility_notes")
            ),
            "minimum_dataset_needed": _text(
                execution.get("operational_study_design", {}).get("required_dataset")
            ),
            "possible_publication_angle": _text(
                execution.get("execution_roadmap", {}).get("publication_path")
            ),
            "scientific_rigor_panel": execution.get("scientific_rigor_panel") or {},
        }
    program = output.get("research_program")
    if isinstance(program, dict):
        strongest = {
            "direction": _text(program.get("strongest_research_direction")),
            "why_this_direction_wins": _text(program.get("why_this_direction_wins")),
            "recommended_first_study": _text(program.get("recommended_first_study")),
            "minimum_dataset_needed": _text(program.get("minimum_dataset_needed")),
            "possible_publication_angle": _text(program.get("possible_publication_angle")),
        }
        translation_path = output.get("translation_path")
        if isinstance(translation_path, dict):
            strongest["translation_path"] = {
                "current_stage": _text(translation_path.get("current_stage")),
                "next_translation_step": _text(translation_path.get("next_translation_step")),
            }
        gcc_kuwait_opportunity = output.get("gcc_kuwait_opportunity")
        if isinstance(gcc_kuwait_opportunity, dict):
            strongest["gcc_kuwait_opportunity"] = _text(
                gcc_kuwait_opportunity.get("opportunity")
            )
        return strongest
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
        or output.get("negative_space_gaps")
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
    questions.extend(
        {
            "question": _text(item.get("gap")),
            "why_it_matters": _text(item.get("research_opportunity")),
            "suggested_search_or_data_needed": _text(item.get("data_or_search_needed")),
        }
        for item in (
            output.get("negative_space_gaps")
            if isinstance(output.get("negative_space_gaps"), list)
            else []
        )
        if isinstance(item, dict)
    )
    return questions


def _next_steps(output: dict[str, Any]) -> list[str]:
    program = output.get("research_program")
    steps: list[str] = []
    execution = _execution_brief(output)
    roadmap = execution.get("execution_roadmap") if execution else {}
    if execution and isinstance(roadmap, dict):
        steps.extend(
            _text(roadmap.get(key))
            for key in ["pilot_study", "main_cohort", "intervention_trial", "publication_path"]
        )
    if isinstance(program, dict):
        steps.extend(_string_list(program.get("next_3_steps")))
        first_study = _text(program.get("recommended_first_study"))
        if first_study:
            steps.append(first_study)
    for hypothesis in _active_hypotheses(output)[:3]:
        next_experiment = _text(hypothesis.get("next_experiment"))
        if next_experiment:
            steps.append(next_experiment)
    validation_ladder = output.get("validation_ladder")
    steps.extend(
        _text(item.get("test"))
        for item in (validation_ladder if isinstance(validation_ladder, list) else [])[:4]
        if isinstance(item, dict)
    )
    falsification_tests = output.get("falsification_tests")
    steps.extend(
        _text(item.get("what_would_disprove_it"))
        for item in (falsification_tests if isinstance(falsification_tests, list) else [])[:4]
        if isinstance(item, dict)
    )
    translation_path = output.get("translation_path")
    if isinstance(translation_path, dict):
        steps.append(_text(translation_path.get("next_translation_step")))
    steps.extend(_string_list(output.get("next_steps")))
    steps.extend(_string_list(output.get("recommended_next_steps")))
    steps.extend(_string_list(output.get("suggested_next_steps")))
    steps.extend(_string_list(output.get("suggested_analyses")))
    steps.extend(_string_list(output.get("suggested_review_points")))
    return steps[:10]


def _current_goal(
    output: dict[str, Any], resolved_prompt: str, original_user_prompt: str
) -> str:
    execution = _execution_brief(output)
    return _text(
        execution.get("research_thesis")
        or output.get("research_thesis")
        or output.get("research_goal_interpretation")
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


def _execution_brief(output: dict[str, Any]) -> dict[str, Any]:
    value = output.get("discovery_execution_brief")
    if isinstance(value, dict):
        return value
    if not output.get("research_thesis"):
        return {}
    keys = {
        "research_thesis",
        "dasman_gcc_relevance",
        "evidence_map",
        "primary_hypothesis",
        "secondary_hypothesis",
        "intervention_or_modification_hypothesis",
        "mechanistic_model",
        "operational_study_design",
        "ai_data_science_plan",
        "scientific_rigor_panel",
        "clinical_translation_pathway",
        "execution_roadmap",
        "limitations",
        "exportable_outputs",
    }
    brief = {key: output.get(key) for key in keys if output.get(key) not in (None, "", [], {})}
    return brief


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


def _sources_by_tier(source_items: list[Any], tier: str) -> list[dict[str, str]]:
    return [
        {
            "source_id": _text(source.get("source_id")),
            "source_type": _text(source.get("source_type")),
            "title": _text(source.get("title")),
            "species_context": _text(source.get("species_context")),
            "translation_limitation": _text(source.get("translation_limitation")),
            "imaging_source_type": _text(source.get("imaging_source_type")),
            "dataset_reuse_opportunity": _text(source.get("dataset_reuse_opportunity")),
            "access_notes": _text(source.get("access_notes")),
            "license_notes": _text(source.get("license_notes")),
        }
        for source in source_items[:20]
        if isinstance(source, dict) and source.get("evidence_tier") == tier
    ][:10]


def _dataset_reuse_opportunities(source_items: list[Any], evidence_ledger: Any) -> list[dict[str, str]]:
    opportunities = [
        {
            "source_id": _text(source.get("source_id")),
            "title": _text(source.get("title")),
            "imaging_source_type": _text(source.get("imaging_source_type")),
            "dataset_reuse_opportunity": _text(source.get("dataset_reuse_opportunity")),
            "access_notes": _text(source.get("access_notes")),
            "license_notes": _text(source.get("license_notes")),
            "translation_limitation": _text(source.get("translation_limitation")),
        }
        for source in source_items
        if isinstance(source, dict) and source.get("dataset_reuse_opportunity")
    ]
    opportunities.extend(
        {
            "source_id": ",".join(_string_list(item.get("source_ids"))[:4]),
            "title": _text(item.get("finding")),
            "imaging_source_type": _text(item.get("imaging_source_type")),
            "dataset_reuse_opportunity": _text(item.get("dataset_reuse_opportunity")),
            "access_notes": "",
            "license_notes": "",
            "translation_limitation": _text(item.get("translation_limitation")),
        }
        for item in (evidence_ledger if isinstance(evidence_ledger, list) else [])
        if isinstance(item, dict) and item.get("dataset_reuse_opportunity")
    )
    return _dedupe_dicts(opportunities, key="source_id", limit=12)


def _translation_limitations(source_items: list[Any], evidence_ledger: Any) -> list[str]:
    limitations = [
        _text(source.get("translation_limitation"))
        for source in source_items
        if isinstance(source, dict) and source.get("translation_limitation")
    ]
    limitations.extend(
        _text(item.get("translation_limitation"))
        for item in (evidence_ledger if isinstance(evidence_ledger, list) else [])
        if isinstance(item, dict) and item.get("translation_limitation")
    )
    return _dedupe_strings(limitations, limit=12)


def _merge_evidence_map(previous: Any, current: dict[str, Any]) -> dict[str, Any]:
    previous_map = previous if isinstance(previous, dict) else {}
    return {
        "evidence_status": current.get("evidence_status") or previous_map.get("evidence_status"),
        "execution_evidence_map": _dedupe_dicts(
            list(current.get("execution_evidence_map") or [])
            + list(previous_map.get("execution_evidence_map") or []),
            key="claim",
            limit=16,
        ),
        "supporting_claims": _dedupe_dicts(
            list(current.get("supporting_claims") or [])
            + list(previous_map.get("supporting_claims") or []),
            key="claim",
            limit=16,
        ),
        "evidence_ledger": _dedupe_dicts(
            list(current.get("evidence_ledger") or [])
            + list(previous_map.get("evidence_ledger") or []),
            key="finding",
            limit=16,
        ),
        "sources": _dedupe_dicts(
            list(current.get("sources") or []) + list(previous_map.get("sources") or []),
            key="source_id",
            limit=24,
        ),
        "human_evidence": _dedupe_dicts(
            list(current.get("human_evidence") or [])
            + list(previous_map.get("human_evidence") or []),
            key="source_id",
            limit=12,
        ),
        "animal_model_evidence": _dedupe_dicts(
            list(current.get("animal_model_evidence") or [])
            + list(previous_map.get("animal_model_evidence") or []),
            key="source_id",
            limit=12,
        ),
        "mechanism_evidence": _dedupe_dicts(
            list(current.get("mechanism_evidence") or [])
            + list(previous_map.get("mechanism_evidence") or []),
            key="source_id",
            limit=12,
        ),
        "in_vitro_cell_evidence": _dedupe_dicts(
            list(current.get("in_vitro_cell_evidence") or [])
            + list(previous_map.get("in_vitro_cell_evidence") or []),
            key="source_id",
            limit=12,
        ),
        "imaging_dataset_evidence": _dedupe_dicts(
            list(current.get("imaging_dataset_evidence") or [])
            + list(previous_map.get("imaging_dataset_evidence") or []),
            key="source_id",
            limit=12,
        ),
        "dataset_reuse_opportunities": _dedupe_dicts(
            list(current.get("dataset_reuse_opportunities") or [])
            + list(previous_map.get("dataset_reuse_opportunities") or []),
            key="source_id",
            limit=12,
        ),
        "translation_limitations": _dedupe_strings(
            list(current.get("translation_limitations") or [])
            + list(previous_map.get("translation_limitations") or []),
            limit=16,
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
        "creative_provenance": _dedupe_dicts(
            list(current.get("creative_provenance") or [])
            + list(previous_map.get("creative_provenance") or []),
            key="provenance_key",
            limit=16,
        ),
        "discovery_execution_brief": _dedupe_dicts(
            list(current.get("discovery_execution_brief") or [])
            + list(previous_map.get("discovery_execution_brief") or []),
            key="agent_run_id",
            limit=8,
        ),
    }
    return merged


def _creative_provenance(agent_run: AgentRun, output: dict[str, Any]) -> list[dict[str, Any]]:
    provenance: list[dict[str, Any]] = []
    for item in output.get("mechanistic_leaps") if isinstance(output.get("mechanistic_leaps"), list) else []:
        if not isinstance(item, dict):
            continue
        leap = _text(item.get("leap"), 300)
        if not leap:
            continue
        provenance.append(
            {
                "provenance_key": f"{agent_run.id}:leap:{leap}",
                "agent_run_id": str(agent_run.id),
                "creative_leap_type": _text(item.get("creative_leap_type")),
                "evidence_basis": _string_list(item.get("evidence_basis"))[:8],
                "mechanism_basis": _text(item.get("mechanism_basis")),
                "speculation_level": _text(item.get("speculation_level")),
                "falsification_path": _text(item.get("falsification_path")),
                "translation_stage": "",
                "unresolved_assumptions": _string_list(item.get("unresolved_assumptions"))[:8],
                "summary": leap,
            }
        )
    speculative = output.get("speculative_testable_hypotheses")
    for item in speculative if isinstance(speculative, list) else []:
        if not isinstance(item, dict):
            continue
        hypothesis = _text(item.get("hypothesis"), 300)
        if not hypothesis:
            continue
        provenance.append(
            {
                "provenance_key": f"{agent_run.id}:hypothesis:{hypothesis}",
                "agent_run_id": str(agent_run.id),
                "creative_leap_type": _text(item.get("creative_leap_type")),
                "evidence_basis": _string_list(item.get("evidence_basis"))[:8],
                "mechanism_basis": _text(item.get("mechanism_basis")),
                "speculation_level": _text(item.get("speculation_level")),
                "falsification_path": _text(item.get("falsification_test")),
                "translation_stage": _text(item.get("translation_stage")),
                "unresolved_assumptions": _string_list(item.get("unresolved_assumptions"))[:8],
                "summary": hypothesis,
            }
        )
    return provenance[:12]


def _artifact_summary(output: dict[str, Any]) -> str:
    return _text(
        _execution_brief(output).get("research_thesis")
        or output.get("research_thesis")
        or output.get("overall_summary")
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

from __future__ import annotations

import json
from dataclasses import dataclass
from typing import Any

from dasman.db.models.enums import AgentRunMode
from dasman.workflows import normalize_workflow_id, prompt_budget_for_mode

ROUTER_CONTEXT_BUDGET_CHARS = 6_000
FOLLOW_UP_CONTEXT_BUDGET_CHARS = 4_000


@dataclass(frozen=True)
class BudgetedPrompt:
    original_user_prompt: str
    resolved_prompt: str
    prompt: str
    context: dict[str, Any]
    budget_chars: int


class ContextBudgeter:
    """Build compact, source-preserving context for routing and workflow prompts."""

    def __init__(self, memory_context: dict[str, Any]) -> None:
        self.memory_context = memory_context

    def resolve_followup_prompt(self, prompt: str) -> str:
        text = prompt.strip()
        if not text or not _looks_like_followup(text):
            return text
        state = self._semantic_state()
        if not state.get("has_memory"):
            return text
        anchors = self._anchors_for_followup()
        if not anchors:
            return text
        payload = {
            "original_follow_up": text,
            "referenced_research_state": anchors,
            "instruction": (
                "Use this compact workspace memory to resolve pronouns such as this idea, "
                "the idea, strongest hypothesis, or previous output."
            ),
        }
        suffix = _to_budgeted_json(payload, FOLLOW_UP_CONTEXT_BUDGET_CHARS)
        return f"{text}\n\nResolved workspace reference:\n{suffix}"

    def for_intent_routing(
        self,
        *,
        original_user_prompt: str,
        resolved_prompt: str,
        attachments: list[dict[str, Any]],
        recent_chat: list[dict[str, Any]] | None = None,
    ) -> BudgetedPrompt:
        context = {
            "original_user_prompt": original_user_prompt.strip(),
            "resolved_prompt": resolved_prompt.strip(),
            "research_state": self._compact_research_state(),
            "current_thread_recent_chat": recent_chat or [],
            "recent_workflows": self._recent_workflows(limit=4),
            "attached_file_metadata_only": attachments[:5],
            "safety_rules": self._safety_rules(),
        }
        prompt = _append_context(
            resolved_prompt.strip(),
            "Compact workspace context for intent routing",
            context,
            ROUTER_CONTEXT_BUDGET_CHARS,
        )
        return BudgetedPrompt(
            original_user_prompt=original_user_prompt.strip(),
            resolved_prompt=resolved_prompt.strip(),
            prompt=prompt,
            context=context,
            budget_chars=ROUTER_CONTEXT_BUDGET_CHARS,
        )

    def for_agent_prompt(
        self,
        *,
        mode: AgentRunMode | str,
        original_user_prompt: str,
        resolved_prompt: str,
    ) -> BudgetedPrompt:
        normalized_mode = normalize_workflow_id(mode)
        budget = prompt_budget_for_mode(normalized_mode)
        context = {
            "original_user_prompt": original_user_prompt.strip(),
            "resolved_prompt": resolved_prompt.strip(),
            "workflow_id": normalized_mode,
            "research_state": self._compact_research_state(),
            "relevant_sources": self._source_refs(limit=12),
            "recent_workflows": self._recent_workflows(limit=3),
            "safety_rules": self._safety_rules(),
        }
        prompt = _append_context(
            resolved_prompt.strip(),
            "Compact workspace context for this workflow",
            context,
            budget,
        )
        return BudgetedPrompt(
            original_user_prompt=original_user_prompt.strip(),
            resolved_prompt=resolved_prompt.strip(),
            prompt=prompt,
            context=context,
            budget_chars=budget,
        )

    def _semantic_state(self) -> dict[str, Any]:
        state = self.memory_context.get("research_state")
        return state if isinstance(state, dict) else {"has_memory": False}

    def _compact_research_state(self) -> dict[str, Any]:
        state = self._semantic_state()
        if not state.get("has_memory"):
            return {"has_memory": False}
        return {
            "has_memory": True,
            "current_research_goal": _truncate(state.get("current_research_goal"), 700),
            "research_brain": _compact_research_brain(state.get("research_brain")),
            "strongest_direction": _compact_mapping(
                state.get("strongest_direction"),
                [
                    "direction",
                    "strongest_research_direction",
                    "hypothesis",
                    "why_this_direction_wins",
                    "recommended_first_study",
                    "possible_publication_angle",
                    "translation_path",
                    "gcc_kuwait_opportunity",
                ],
                500,
            ),
            "active_hypotheses": [
                _compact_mapping(
                    item,
                    [
                        "short_title",
                        "hypothesis",
                        "possible_mechanism",
                        "evidence_strength",
                        "supporting_source_ids",
                        "next_experiment",
                        "creative_leap_type",
                        "speculation_level",
                        "falsification_path",
                        "translation_stage",
                    ],
                    420,
                )
                for item in _as_list(state.get("active_hypotheses"))[:3]
            ],
            "mechanisms": [
                _compact_mapping(
                    item,
                    [
                        "source",
                        "mechanism",
                        "pathway_or_process",
                        "creative_leap_type",
                        "speculative_level",
                        "falsification_path",
                    ],
                    320,
                )
                for item in _as_list(state.get("mechanisms"))[:5]
            ],
            "tiered_evidence": {
                "execution_evidence_map": [
                    _compact_mapping(
                        item,
                        [
                            "claim",
                            "evidence_strength",
                            "evidence_tier",
                            "species_context",
                            "gap",
                            "how_this_study_fills_the_gap",
                        ],
                        360,
                    )
                    for item in _as_list(
                        state.get("evidence_map", {}).get("execution_evidence_map")
                        if isinstance(state.get("evidence_map"), dict)
                        else []
                    )[:4]
                ],
                "human_evidence": [
                    _compact_mapping(item, ["source_id", "title", "species_context"], 220)
                    for item in _as_list(
                        state.get("evidence_map", {}).get("human_evidence")
                        if isinstance(state.get("evidence_map"), dict)
                        else []
                    )[:3]
                ],
                "animal_model_evidence": [
                    _compact_mapping(
                        item,
                        ["source_id", "title", "species_context", "translation_limitation"],
                        260,
                    )
                    for item in _as_list(
                        state.get("evidence_map", {}).get("animal_model_evidence")
                        if isinstance(state.get("evidence_map"), dict)
                        else []
                    )[:3]
                ],
                "mechanism_evidence": [
                    _compact_mapping(item, ["source_id", "title", "species_context"], 220)
                    for item in _as_list(
                        state.get("evidence_map", {}).get("mechanism_evidence")
                        if isinstance(state.get("evidence_map"), dict)
                        else []
                    )[:3]
                ],
                "translation_limitations": [
                    _truncate(item, 220)
                    for item in _as_list(
                        state.get("evidence_map", {}).get("translation_limitations")
                        if isinstance(state.get("evidence_map"), dict)
                        else []
                    )[:4]
                ],
                "imaging_dataset_evidence": [
                    _compact_mapping(
                        item,
                        [
                            "source_id",
                            "title",
                            "imaging_source_type",
                            "dataset_reuse_opportunity",
                            "translation_limitation",
                        ],
                        280,
                    )
                    for item in _as_list(
                        state.get("evidence_map", {}).get("imaging_dataset_evidence")
                        if isinstance(state.get("evidence_map"), dict)
                        else []
                    )[:3]
                ],
            },
            "creative_provenance": [
                _compact_mapping(
                    item,
                    [
                        "summary",
                        "creative_leap_type",
                        "speculation_level",
                        "mechanism_basis",
                        "falsification_path",
                        "translation_stage",
                    ],
                    320,
                )
                for item in _as_list(
                    state.get("artifacts", {}).get("creative_provenance")
                    if isinstance(state.get("artifacts"), dict)
                    else []
                )[:4]
            ],
            "discovery_execution_brief": [
                _compact_mapping(
                    item,
                    [
                        "research_thesis",
                        "primary_hypothesis",
                        "mechanistic_model",
                        "operational_study_design",
                        "ai_data_science_plan",
                        "scientific_rigor_panel",
                        "execution_roadmap",
                    ],
                    700,
                )
                for item in _as_list(
                    state.get("artifacts", {}).get("discovery_execution_brief")
                    if isinstance(state.get("artifacts"), dict)
                    else []
                )[:2]
            ],
            "open_questions": [
                _compact_mapping(item, ["question", "why_it_matters"], 300)
                for item in _as_list(state.get("open_questions"))[:5]
            ],
            "next_steps": [_truncate(item, 220) for item in _as_list(state.get("next_steps"))[:5]],
            "source_ids": [source.get("source_id") for source in self._source_refs(limit=16)],
        }

    def _anchors_for_followup(self) -> dict[str, Any]:
        compact = self._compact_research_state()
        return {
            "current_research_goal": compact.get("current_research_goal"),
            "research_brain": compact.get("research_brain"),
            "strongest_direction": compact.get("strongest_direction"),
            "active_hypotheses": compact.get("active_hypotheses", [])[:2],
            "creative_provenance": compact.get("creative_provenance", [])[:2],
            "discovery_execution_brief": compact.get("discovery_execution_brief", [])[:1],
            "open_questions": compact.get("open_questions", [])[:3],
            "next_steps": compact.get("next_steps", [])[:3],
            "source_ids": compact.get("source_ids", [])[:10],
        }

    def _source_refs(self, *, limit: int) -> list[dict[str, Any]]:
        state = self._semantic_state()
        evidence = state.get("evidence_map") if isinstance(state, dict) else {}
        sources = evidence.get("sources") if isinstance(evidence, dict) else []
        refs: list[dict[str, Any]] = []
        for source in _as_list(sources):
            if not isinstance(source, dict):
                continue
            source_id = str(source.get("source_id") or "").strip()
            if not source_id:
                continue
            refs.append(
                {
                    "source_id": source_id,
                    "source_type": source.get("source_type"),
                    "title": _truncate(source.get("title"), 180),
                    "year_or_date": source.get("year_or_date"),
                    "evidence_tier": source.get("evidence_tier"),
                    "species_context": source.get("species_context"),
                    "imaging_source_type": source.get("imaging_source_type"),
                }
            )
            if len(refs) >= limit:
                break
        return refs

    def _recent_workflows(self, *, limit: int) -> list[dict[str, Any]]:
        material = self.memory_context.get("source_material")
        recent = material.get("recent_agent_runs") if isinstance(material, dict) else []
        return [
            {
                "id": item.get("id"),
                "mode": normalize_workflow_id(item.get("mode")),
                "status": item.get("status"),
                "original_user_prompt": _truncate(item.get("original_user_prompt"), 220),
            }
            for item in _as_list(recent)[:limit]
            if isinstance(item, dict)
        ]

    def _safety_rules(self) -> dict[str, Any]:
        return {
            "workspace_scoped_only": True,
            "raw_dataset_rows_included": False,
            "raw_image_bytes_included": False,
            "api_keys_or_secrets_included": False,
            "backend_owned_sources_only": True,
        }


FOLLOW_UP_REFERENCES = {
    "this idea",
    "that idea",
    "the idea",
    "it",
    "this",
    "that",
    "previous output",
    "last output",
    "above",
    "strongest one",
    "best one",
    "strongest hypothesis",
    "best hypothesis",
    "strongest direction",
    "best direction",
}


def _looks_like_followup(prompt: str) -> bool:
    text = f" {prompt.lower()} "
    return any(f" {phrase} " in text for phrase in FOLLOW_UP_REFERENCES)


def _append_context(prompt: str, label: str, context: dict[str, Any], budget_chars: int) -> str:
    context_json = _to_budgeted_json(context, max(0, budget_chars - len(prompt) - len(label) - 12))
    combined = f"{prompt}\n\n{label}:\n{context_json}"
    if len(combined) <= budget_chars:
        return combined
    available = max(500, budget_chars - len(prompt) - len(label) - 20)
    return f"{prompt}\n\n{label}:\n{context_json[:available].rstrip()}..."


def _to_budgeted_json(value: dict[str, Any], budget_chars: int) -> str:
    compact = json.dumps(value, ensure_ascii=False, default=str, separators=(",", ":"))
    if len(compact) <= budget_chars:
        return compact
    pruned = dict(value)
    for key in ("recent_workflows", "attached_file_metadata_only", "relevant_sources"):
        if key in pruned and isinstance(pruned[key], list):
            pruned[key] = pruned[key][:2]
    state = pruned.get("research_state")
    if isinstance(state, dict):
        state["active_hypotheses"] = _as_list(state.get("active_hypotheses"))[:1]
        state["mechanisms"] = _as_list(state.get("mechanisms"))[:2]
        state["open_questions"] = _as_list(state.get("open_questions"))[:2]
        state["next_steps"] = _as_list(state.get("next_steps"))[:2]
    compact = json.dumps(pruned, ensure_ascii=False, default=str, separators=(",", ":"))
    return compact if len(compact) <= budget_chars else f"{compact[: max(0, budget_chars - 3)].rstrip()}..."


def _compact_mapping(value: Any, keys: list[str], max_chars: int) -> dict[str, Any]:
    if not isinstance(value, dict):
        return {}
    compact: dict[str, Any] = {}
    for key in keys:
        item = value.get(key)
        if isinstance(item, list):
            compact[key] = [_truncate(part, max_chars // 2) for part in item[:8]]
        elif item not in (None, "", [], {}):
            compact[key] = _truncate(item, max_chars)
    return compact


def _compact_research_brain(value: Any) -> dict[str, Any]:
    if not isinstance(value, dict) or not value.get("has_structured_memory"):
        return {"has_structured_memory": False}

    def compact_items(category: str, limit: int) -> list[dict[str, Any]]:
        return [
            _compact_mapping(
                item,
                ["statement", "confidence", "source", "metadata"],
                360,
            )
            for item in _as_list(value.get(category))[:limit]
            if isinstance(item, dict)
        ]

    return {
        "has_structured_memory": True,
        "research_focus": compact_items("research_focus", 3),
        "active_hypotheses": compact_items("active_hypotheses", 4),
        "evidence_gaps": compact_items("evidence_gaps", 4),
        "datasets_and_modalities": compact_items("datasets_and_modalities", 4),
        "population_context": compact_items("population_context", 3),
        "methods_preferences": compact_items("methods_preferences", 4),
        "rejected_or_weak_ideas": compact_items("rejected_or_weak_ideas", 3),
        "promising_next_steps": compact_items("promising_next_steps", 5),
    }


def _as_list(value: Any) -> list[Any]:
    return value if isinstance(value, list) else []


def _truncate(value: Any, max_chars: int) -> str:
    text = str(value or "").strip()
    return text if len(text) <= max_chars else f"{text[:max_chars].rstrip()}..."

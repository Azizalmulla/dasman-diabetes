from __future__ import annotations

import json
from typing import Any

from dasman.llm.prompts import PromptRegistry
from dasman.llm.provider import LLMMessage
from dasman.llm.registry import LLMRegistry
from dasman.schemas.intent import IntentConfidence, IntentTool
from dasman.workflows import normalize_workflow_id

TEXT_WORKFLOW_TOOLS = {
    IntentTool.DISCOVERY_LAB,
    IntentTool.LITERATURE_INTELLIGENCE,
    IntentTool.NOVELTY_RADAR,
    IntentTool.EXPERIMENT_DESIGNER,
    IntentTool.REPORT_BUILDER,
}

RUNNABLE_WORKFLOW_TOOLS = TEXT_WORKFLOW_TOOLS | {
    IntentTool.DATASET_EXPLORER,
    IntentTool.IMAGING_ASSISTANT,
    IntentTool.PDF_INTELLIGENCE,
    IntentTool.COMBINED_ATTACHMENT_INTELLIGENCE,
}

ALLOWED_TOOLS = RUNNABLE_WORKFLOW_TOOLS | {
    IntentTool.CONVERSATIONAL_ANSWER,
    IntentTool.ASK_CLARIFICATION,
}

LITERATURE_FOCUS_AREAS = {
    "broad_overview",
    "recent_evidence",
    "contradictions",
    "research_gaps",
    "clinical_trials_landscape",
    "gcc_kuwait_relevance",
}

STUDY_PREFERENCES = {
    "observational",
    "retrospective",
    "prospective",
    "pilot",
    "let_ai_choose",
}

REPORT_TYPES = {
    "research_proposal",
    "study_design_report",
    "literature_intelligence_brief",
    "novelty_assessment_report",
    "executive_summary",
    "conference_abstract",
    "internal_research_memo",
}

CREATIVITY_LEVELS = {"conservative", "balanced", "wild"}
EXECUTION_TIMINGS = {"answer_now", "ask_first", "run_workflow_now"}


class IntentRouterError(RuntimeError):
    """Raised when the router cannot produce a safe validated decision."""


async def classify_intent(
    *,
    llm_registry: LLMRegistry,
    prompt_registry: PromptRegistry,
    prompt: str,
) -> tuple[dict[str, Any], str]:
    template = prompt_registry.get("intent_router")
    completion = await llm_registry.provider.complete(
        model=llm_registry.models.router_planner,
        messages=[
            LLMMessage(role="system", content=template.template),
            LLMMessage(role="user", content=prompt.strip()),
        ],
        response_format="json",
        temperature=0.0,
        model_role="router",
    )
    return _parse_router_payload(completion.content), completion.model


def _parse_router_payload(content: str) -> dict[str, Any]:
    try:
        payload = json.loads(content)
    except json.JSONDecodeError as exc:
        raise IntentRouterError("Router returned invalid JSON") from exc
    if not isinstance(payload, dict):
        raise IntentRouterError("Router returned a non-object payload")
    return payload


def normalize_router_payload(payload: dict[str, Any], *, original_prompt: str) -> dict[str, Any]:
    tool_choice = payload.get("tool_choice")
    if not isinstance(tool_choice, dict):
        raise IntentRouterError("Router response did not include a tool_choice object")

    tool_name = tool_choice.get("name")
    if not isinstance(tool_name, str):
        raise IntentRouterError("Router response did not include a tool name")
    if tool_name == "plain_chat":
        tool_name = IntentTool.CONVERSATIONAL_ANSWER.value
    try:
        tool = IntentTool(normalize_workflow_id(tool_name))
    except ValueError as exc:
        raise IntentRouterError("Router selected an unsupported tool") from exc
    if tool not in ALLOWED_TOOLS:
        raise IntentRouterError("Router selected a disallowed tool")

    arguments = tool_choice.get("arguments")
    if not isinstance(arguments, dict):
        arguments = {}

    confidence_raw = payload.get("confidence")
    try:
        confidence = IntentConfidence(str(confidence_raw))
    except ValueError:
        confidence = IntentConfidence.LOW

    rationale = payload.get("rationale")
    rationale_text = str(rationale or "Routed by workflow intent classifier.")[:240]
    execution = payload.get("execution")
    execution = execution if isinstance(execution, dict) else {}
    execution_timing = _allowed_string(
        execution,
        "timing",
        EXECUTION_TIMINGS,
        _default_execution_timing(tool),
    )
    user_requested_no_full_workflow = bool(execution.get("user_requested_no_full_workflow"))
    should_start_agent_run = execution.get("should_start_agent_run")
    should_start_agent_run = (
        should_start_agent_run
        if isinstance(should_start_agent_run, bool)
        else tool in RUNNABLE_WORKFLOW_TOOLS and execution_timing == "run_workflow_now"
    )
    if tool in {IntentTool.CONVERSATIONAL_ANSWER, IntentTool.ASK_CLARIFICATION}:
        should_start_agent_run = False
        execution_timing = "ask_first" if tool == IntentTool.ASK_CLARIFICATION else "answer_now"
    elif execution_timing != "run_workflow_now":
        should_start_agent_run = False

    prompt = _arg_string(arguments, "prompt") or original_prompt.strip()
    normalized_args: dict[str, Any] = {"prompt": prompt}

    if tool == IntentTool.DISCOVERY_LAB:
        normalized_args["creativity_level"] = _allowed_string(
            arguments, "creativity_level", CREATIVITY_LEVELS, "balanced"
        )
    elif tool == IntentTool.LITERATURE_INTELLIGENCE:
        normalized_args["focus_area"] = _allowed_string(
            arguments, "focus_area", LITERATURE_FOCUS_AREAS, "broad_overview"
        )
    elif tool == IntentTool.NOVELTY_RADAR:
        normalized_args["strictness_level"] = _allowed_string(
            arguments, "strictness_level", CREATIVITY_LEVELS, "balanced"
        )
    elif tool == IntentTool.EXPERIMENT_DESIGNER:
        normalized_args["study_preference"] = _allowed_string(
            arguments, "study_preference", STUDY_PREFERENCES, "let_ai_choose"
        )
    elif tool == IntentTool.REPORT_BUILDER:
        normalized_args["report_type"] = _allowed_string(
            arguments, "report_type", REPORT_TYPES, "research_proposal"
        )
    elif tool == IntentTool.DATASET_EXPLORER:
        normalized_args["dataset_id"] = _arg_string(arguments, "dataset_id")
    elif tool == IntentTool.IMAGING_ASSISTANT:
        normalized_args["image_id"] = _arg_string(arguments, "image_id")
    elif tool == IntentTool.PDF_INTELLIGENCE:
        normalized_args["file_id"] = _arg_string(arguments, "file_id")
    elif tool == IntentTool.COMBINED_ATTACHMENT_INTELLIGENCE:
        normalized_args["attachment_ids"] = arguments.get("attachment_ids")
    elif tool == IntentTool.CONVERSATIONAL_ANSWER:
        pass
    elif tool == IntentTool.ASK_CLARIFICATION:
        normalized_args["question"] = (
            _arg_string(arguments, "question")
            or "Which research workflow should I use for this request?"
        )

    return {
        "tool": tool,
        "confidence": confidence,
        "rationale": rationale_text,
        "execution_timing": execution_timing,
        "should_start_agent_run": bool(should_start_agent_run),
        "user_requested_no_full_workflow": user_requested_no_full_workflow,
        "arguments": normalized_args,
    }


def _arg_string(arguments: dict[str, Any], name: str) -> str | None:
    value = arguments.get(name)
    if value is None:
        return None
    text = str(value).strip()
    return text or None


def _allowed_string(
    arguments: dict[str, Any],
    name: str,
    allowed: set[str],
    default: str,
) -> str:
    value = _arg_string(arguments, name)
    return value if value in allowed else default


def _default_execution_timing(tool: IntentTool) -> str:
    if tool == IntentTool.CONVERSATIONAL_ANSWER:
        return "answer_now"
    if tool == IntentTool.ASK_CLARIFICATION:
        return "ask_first"
    return "run_workflow_now"

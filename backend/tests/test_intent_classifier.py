import pytest

from dasman.api.routers.intent import (
    _preflight_question_for_deep_workflow,
    _response_for_router_execution_decision,
    _response_style_for_tool,
    _should_route_conversational,
)
from dasman.agents.intent_classifier import IntentRouterError, normalize_router_payload
from dasman.schemas.intent import IntentAttachmentItem, IntentAttachmentType, IntentConfidence, IntentTool


def test_normalize_router_payload_accepts_one_tool_choice() -> None:
    payload = {
        "tool_choice": {
            "name": "literature_intelligence",
            "arguments": {
                "prompt": "What does the literature say about HbA1c variability?",
                "focus_area": "research_gaps",
            },
        },
        "confidence": "high",
        "rationale": "literature-review phrasing",
    }

    normalized = normalize_router_payload(payload, original_prompt="original")

    assert normalized["tool"] == IntentTool.LITERATURE_INTELLIGENCE
    assert normalized["confidence"] == IntentConfidence.HIGH
    assert normalized["arguments"]["focus_area"] == "research_gaps"


def test_normalize_router_payload_rejects_disallowed_tool() -> None:
    payload = {
        "tool_choice": {
            "name": "run_everything",
            "arguments": {"prompt": "do all the workflows"},
        },
        "confidence": "high",
        "rationale": "bad tool",
    }

    with pytest.raises(IntentRouterError):
        normalize_router_payload(payload, original_prompt="original")


def test_normalize_router_payload_does_not_accept_multi_tool_shape() -> None:
    payload = {
        "tool_choice": [
            {"name": "discovery_lab", "arguments": {"prompt": "ideas"}},
            {"name": "novelty_radar", "arguments": {"prompt": "novelty"}},
        ],
        "confidence": "high",
        "rationale": "multi-step",
    }

    with pytest.raises(IntentRouterError):
        normalize_router_payload(payload, original_prompt="original")


def test_normalize_router_payload_defaults_invalid_options() -> None:
    payload = {
        "tool_choice": {
            "name": "report_builder",
            "arguments": {"prompt": "write a report", "report_type": "unsupported"},
        },
        "confidence": "medium",
        "rationale": "report phrasing",
    }

    normalized = normalize_router_payload(payload, original_prompt="original")

    assert normalized["tool"] == IntentTool.REPORT_BUILDER
    assert normalized["arguments"]["report_type"] == "research_proposal"


def test_normalize_router_payload_accepts_short_workflow_ids() -> None:
    payload = {
        "tool_choice": {
            "name": "novelty",
            "arguments": {"prompt": "is this novel?"},
        },
        "confidence": "high",
        "rationale": "novelty phrasing",
    }

    normalized = normalize_router_payload(payload, original_prompt="original")

    assert normalized["tool"] == IntentTool.NOVELTY_RADAR


def test_normalize_router_payload_accepts_conversational_answer() -> None:
    payload = {
        "tool_choice": {
            "name": "conversational_answer",
            "arguments": {"prompt": "What does CGM variability mean?"},
        },
        "confidence": "high",
        "rationale": "normal question",
    }

    normalized = normalize_router_payload(payload, original_prompt="original")

    assert normalized["tool"] == IntentTool.CONVERSATIONAL_ANSWER
    assert normalized["arguments"]["prompt"] == "What does CGM variability mean?"
    assert normalized["execution_timing"] == "answer_now"
    assert normalized["should_start_agent_run"] is False


def test_normalize_router_payload_preserves_gpt_execution_decision() -> None:
    payload = {
        "execution": {
            "timing": "answer_now",
            "should_start_agent_run": False,
            "user_requested_no_full_workflow": True,
            "reason": "User wants direction selection before a full brief.",
        },
        "tool_choice": {
            "name": "discovery",
            "arguments": {
                "prompt": (
                    "Think through diabetes complications directions in Kuwait before writing "
                    "a full brief."
                ),
                "creativity_level": "balanced",
            },
        },
        "confidence": "high",
        "rationale": "strategic preflight",
    }

    normalized = normalize_router_payload(payload, original_prompt="original")

    assert normalized["tool"] == IntentTool.DISCOVERY_LAB
    assert normalized["execution_timing"] == "answer_now"
    assert normalized["should_start_agent_run"] is False
    assert normalized["user_requested_no_full_workflow"] is True


def test_gpt_answer_now_decision_overrides_workflow_start() -> None:
    normalized = {
        "tool": IntentTool.DISCOVERY_LAB,
        "confidence": IntentConfidence.HIGH,
        "rationale": "User asked to think through direction first.",
        "execution_timing": "answer_now",
        "should_start_agent_run": False,
        "user_requested_no_full_workflow": True,
        "arguments": {"prompt": "Help me choose the best direction first."},
    }
    response = _response_for_router_execution_decision(
        normalized=normalized,
        payload=type(
            "Payload",
            (),
            {
                "prompt": (
                    "I want to do something with diabetes complications in Kuwait, maybe using "
                    "CGM or imaging, but I’m not sure what angle makes sense. Can you help me "
                    "think through the best direction first instead of writing a full research "
                    "brief immediately?"
                )
            },
        )(),
        attachments=[],
        router_model="gpt-5.5",
    )

    assert response is not None
    assert response.intent == IntentTool.CONVERSATIONAL_ANSWER
    assert response.execution_timing == "answer_now"
    assert response.should_start_agent_run is False
    assert response.suggested_run is None


def test_direct_image_question_routes_conversationally() -> None:
    attachment = IntentAttachmentItem(
        id="00000000-0000-0000-0000-000000000001",
        type=IntentAttachmentType.IMAGE,
        filename="figure.png",
        mime="image/png",
        size_bytes=12,
        file_id="00000000-0000-0000-0000-000000000002",
    )

    assert _should_route_conversational("What do you see here?", [attachment])
    style = _response_style_for_tool(
        IntentTool.CONVERSATIONAL_ANSWER,
        "What do you see here?",
        attachments=[attachment],
    )
    assert style["mode"] == "quick_image_explanation"
    assert style["presentation"] == "chat"


def test_vague_deep_research_prompt_gets_preflight_question() -> None:
    question = _preflight_question_for_deep_workflow(
        tool=IntentTool.DISCOVERY_LAB,
        prompt="Give me a new diabetes research idea",
        memory_context={"research_state": {"has_memory": False}},
        attachments=[],
    )

    assert question is not None
    assert "sharper research frame" in question


def test_specific_deep_research_prompt_skips_preflight_question() -> None:
    question = _preflight_question_for_deep_workflow(
        tool=IntentTool.DISCOVERY_LAB,
        prompt=(
            "Find an underexplored diabetes complications idea for Kuwait using CGM, labs, "
            "and retinal imaging data."
        ),
        memory_context={"research_state": {"has_memory": False}},
        attachments=[],
    )

    assert question is None

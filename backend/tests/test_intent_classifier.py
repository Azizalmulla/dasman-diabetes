import pytest

from dasman.agents.intent_classifier import IntentRouterError, normalize_router_payload
from dasman.schemas.intent import IntentConfidence, IntentTool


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

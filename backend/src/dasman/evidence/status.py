from __future__ import annotations

from enum import StrEnum
from typing import Any


class EvidenceStatus(StrEnum):
    PENDING = "pending"
    REAL_EXTERNAL_EVIDENCE = "real_external_evidence"
    PARTIAL_EXTERNAL_EVIDENCE = "partial_external_evidence"
    NO_EXTERNAL_EVIDENCE_FOUND = "no_external_evidence_found"
    EXTERNAL_EVIDENCE_TOOLS_FAILED = "external_evidence_tools_failed"
    STUBBED_EXAMPLE_EVIDENCE = "stubbed_example_evidence"
    UNKNOWN = "unknown"


def resolve_evidence_status(
    *,
    output: dict[str, Any] | None = None,
    agent_run: Any | None = None,
    tool_results: list[Any] | None = None,
) -> str:
    if output:
        status = _status_from_mapping(output)
        if status:
            return status
    if agent_run is not None:
        status = _status_from_agent_run(agent_run)
        if status:
            return status
    if tool_results is not None:
        return _status_from_tool_results(tool_results)
    return EvidenceStatus.UNKNOWN.value


def _status_from_mapping(value: dict[str, Any]) -> str | None:
    status = value.get("evidence_status")
    if isinstance(status, str) and status.strip():
        return _normalize_status(status)
    return None


def _status_from_agent_run(agent_run: Any) -> str | None:
    steps = getattr(agent_run, "steps", None)
    if steps:
        for step in reversed(list(steps)):
            output = getattr(step, "output_json", None)
            if isinstance(output, dict):
                status = _status_from_mapping(output)
                if status:
                    return status
    input_json = getattr(agent_run, "input_json", None)
    if isinstance(input_json, dict):
        status = _status_from_mapping(input_json)
        if status and status != EvidenceStatus.PENDING.value:
            return status
    return None


def _status_from_tool_results(results: list[Any]) -> str:
    items = [item for result in results for item in getattr(result, "items", [])]
    errors = [result for result in results if getattr(result, "error", None)]
    if not items:
        return EvidenceStatus.NO_EXTERNAL_EVIDENCE_FOUND.value
    if errors:
        return EvidenceStatus.PARTIAL_EXTERNAL_EVIDENCE.value
    return EvidenceStatus.REAL_EXTERNAL_EVIDENCE.value


def _normalize_status(status: str) -> str:
    normalized = status.strip()
    allowed = {item.value for item in EvidenceStatus}
    return normalized if normalized in allowed else EvidenceStatus.UNKNOWN.value

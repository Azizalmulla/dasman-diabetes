from __future__ import annotations

from dataclasses import dataclass

from dasman.db.models.enums import AgentRunMode


@dataclass(frozen=True)
class WorkflowDefinition:
    mode: AgentRunMode
    display_name: str
    legacy_ids: tuple[str, ...]
    prompt_budget_chars: int


WORKFLOWS: dict[AgentRunMode, WorkflowDefinition] = {
    AgentRunMode.DISCOVERY_LAB: WorkflowDefinition(
        AgentRunMode.DISCOVERY_LAB,
        "Discovery Lab",
        ("discovery_lab",),
        10_000,
    ),
    AgentRunMode.LITERATURE_INTELLIGENCE: WorkflowDefinition(
        AgentRunMode.LITERATURE_INTELLIGENCE,
        "Literature Intelligence",
        ("literature_intelligence",),
        10_000,
    ),
    AgentRunMode.NOVELTY_RADAR: WorkflowDefinition(
        AgentRunMode.NOVELTY_RADAR,
        "Novelty Radar",
        ("novelty_radar",),
        9_000,
    ),
    AgentRunMode.EXPERIMENT_DESIGNER: WorkflowDefinition(
        AgentRunMode.EXPERIMENT_DESIGNER,
        "Experiment Designer",
        ("experiment_designer",),
        9_000,
    ),
    AgentRunMode.REPORT_BUILDER: WorkflowDefinition(
        AgentRunMode.REPORT_BUILDER,
        "Report Builder",
        ("report_builder",),
        10_000,
    ),
    AgentRunMode.DATASET_EXPLORER: WorkflowDefinition(
        AgentRunMode.DATASET_EXPLORER,
        "Dataset Explorer",
        ("dataset_explorer",),
        8_000,
    ),
    AgentRunMode.IMAGING_ASSISTANT: WorkflowDefinition(
        AgentRunMode.IMAGING_ASSISTANT,
        "Imaging Assistant",
        ("imaging_assistant",),
        8_000,
    ),
    AgentRunMode.PDF_INTELLIGENCE: WorkflowDefinition(
        AgentRunMode.PDF_INTELLIGENCE,
        "PDF Intelligence",
        ("pdf_intelligence",),
        8_000,
    ),
    AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE: WorkflowDefinition(
        AgentRunMode.COMBINED_ATTACHMENT_INTELLIGENCE,
        "Combined Attachment Intelligence",
        ("combined_attachment_intelligence",),
        8_000,
    ),
}

LEGACY_WORKFLOW_IDS = {
    legacy_id: workflow.mode
    for workflow in WORKFLOWS.values()
    for legacy_id in workflow.legacy_ids
}
WORKFLOW_DISPLAY_NAMES = {
    workflow.mode.value: workflow.display_name for workflow in WORKFLOWS.values()
}


def normalize_workflow_id(value: object) -> str:
    text = str(value or "").strip()
    if not text:
        return text
    if text in LEGACY_WORKFLOW_IDS:
        return LEGACY_WORKFLOW_IDS[text].value
    return text


def workflow_display_name(value: object) -> str:
    normalized = normalize_workflow_id(value)
    return WORKFLOW_DISPLAY_NAMES.get(normalized, normalized.replace("_", " ").title())


def prompt_budget_for_mode(mode: AgentRunMode | str) -> int:
    normalized = AgentRunMode(normalize_workflow_id(mode))
    return WORKFLOWS[normalized].prompt_budget_chars

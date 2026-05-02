from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from dasman.workflows import normalize_workflow_id


class IntentTool(StrEnum):
    DISCOVERY_LAB = "discovery"
    LITERATURE_INTELLIGENCE = "literature"
    NOVELTY_RADAR = "novelty"
    EXPERIMENT_DESIGNER = "experiment"
    REPORT_BUILDER = "report"
    DATASET_EXPLORER = "dataset"
    IMAGING_ASSISTANT = "imaging"
    PDF_INTELLIGENCE = "pdf"
    COMBINED_ATTACHMENT_INTELLIGENCE = "combined"
    CONVERSATIONAL_ANSWER = "conversational_answer"
    ASK_CLARIFICATION = "ask_clarification"


class IntentConfidence(StrEnum):
    LOW = "low"
    MEDIUM = "medium"
    HIGH = "high"


class IntentAttachmentType(StrEnum):
    IMAGE = "image"
    DATASET = "dataset"
    PDF = "pdf"
    OTHER = "other"


class IntentAttachmentItem(BaseModel):
    model_config = ConfigDict(extra="forbid")

    id: UUID
    type: IntentAttachmentType
    filename: str
    mime: str
    size_bytes: int = Field(ge=0)
    file_id: UUID | None = None


class IntentAttachmentContext(BaseModel):
    model_config = ConfigDict(extra="forbid")

    dataset_id: UUID | None = None
    image_id: UUID | None = None
    file_id: UUID | None = None
    attachments: list[IntentAttachmentItem] = Field(default_factory=list, max_length=5)


class IntentClassifyRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    workspace_id: UUID
    chat_thread_id: UUID | None = None
    prompt: str = Field(min_length=1, max_length=20000)
    attached: IntentAttachmentContext = Field(default_factory=IntentAttachmentContext)
    forced_tool: IntentTool | None = None

    @field_validator("forced_tool", mode="before")
    @classmethod
    def normalize_forced_tool(cls, value: object) -> object:
        if value is None:
            return value
        normalized = normalize_workflow_id(value)
        return normalized if normalized != str(value) else value


class IntentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str
    creativity_level: str = "balanced"
    prompt: str
    options: dict[str, Any] = Field(default_factory=dict)

    @field_validator("mode", mode="before")
    @classmethod
    def normalize_mode(cls, value: object) -> object:
        return normalize_workflow_id(value)


class IntentClassifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentTool
    confidence: IntentConfidence
    rationale: str
    execution_timing: str = "run_workflow_now"
    should_start_agent_run: bool = True
    user_requested_no_full_workflow: bool = False
    response_style: dict[str, Any] = Field(default_factory=dict)
    missing_inputs: list[str] = Field(default_factory=list)
    clarification_question: str | None = None
    suggested_run: IntentRunRequest | None = None
    router_model: str | None = None

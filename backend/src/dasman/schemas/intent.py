from enum import StrEnum
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class IntentTool(StrEnum):
    DISCOVERY_LAB = "discovery_lab"
    LITERATURE_INTELLIGENCE = "literature_intelligence"
    NOVELTY_RADAR = "novelty_radar"
    EXPERIMENT_DESIGNER = "experiment_designer"
    REPORT_BUILDER = "report_builder"
    DATASET_EXPLORER = "dataset_explorer"
    IMAGING_ASSISTANT = "imaging_assistant"
    PDF_INTELLIGENCE = "pdf_intelligence"
    COMBINED_ATTACHMENT_INTELLIGENCE = "combined_attachment_intelligence"
    PLAIN_CHAT = "plain_chat"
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
    prompt: str = Field(min_length=1, max_length=20000)
    attached: IntentAttachmentContext = Field(default_factory=IntentAttachmentContext)
    forced_tool: IntentTool | None = None


class IntentRunRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: str
    creativity_level: str = "balanced"
    prompt: str
    options: dict[str, Any] = Field(default_factory=dict)


class IntentClassifyResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    intent: IntentTool
    confidence: IntentConfidence
    rationale: str
    missing_inputs: list[str] = Field(default_factory=list)
    clarification_question: str | None = None
    suggested_run: IntentRunRequest | None = None
    router_model: str | None = None

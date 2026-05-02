from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from dasman.schemas.intent import IntentAttachmentContext
from dasman.schemas.message import MessageOut


class ResponseRecommendation(BaseModel):
    model_config = ConfigDict(extra="forbid")

    label: str = Field(default="Recommendation", max_length=80)
    text: str = Field(max_length=800)


class StructuredResponseBlock(BaseModel):
    model_config = ConfigDict(extra="allow")

    type: Literal[
        "text",
        "comparison_card",
        "candidate_card",
        "issue_card",
        "observation_card",
        "score_card",
    ]
    title: str | None = Field(default=None, max_length=160)
    text: str | None = Field(default=None, max_length=1600)
    verdict: str | None = Field(default=None, max_length=120)
    why: str | None = Field(default=None, max_length=1200)
    risk: str | None = Field(default=None, max_length=1200)
    score: str | int | float | None = None
    novelty_score: str | int | float | None = None
    feasibility_score: str | int | float | None = None
    testability_score: str | int | float | None = None
    dasman_fit_score: str | int | float | None = None
    mechanism: str | None = Field(default=None, max_length=1200)
    falsification_test: str | None = Field(default=None, max_length=1200)
    validation_path: str | None = Field(default=None, max_length=1200)
    visible_finding: str | None = Field(default=None, max_length=1200)
    confidence: str | None = Field(default=None, max_length=120)
    cannot_infer: str | None = Field(default=None, max_length=1200)
    research_relevance: str | None = Field(default=None, max_length=1200)
    useful_metadata: str | None = Field(default=None, max_length=1200)
    suggested_fix: str | None = Field(default=None, max_length=1200)
    items: list[str] = Field(default_factory=list, max_length=8)


class StructuredResponse(BaseModel):
    model_config = ConfigDict(extra="forbid")

    response_kind: Literal[
        "conversational",
        "quick_answer",
        "strategic_preflight",
        "brainstorm",
        "wild_testable",
        "critique",
        "image_pdf_dataset_chat",
    ] = "conversational"
    title: str | None = Field(default=None, max_length=160)
    summary: str = Field(default="", max_length=1600)
    blocks: list[StructuredResponseBlock] = Field(default_factory=list, max_length=8)
    recommendation: ResponseRecommendation | None = None
    next_move: str | None = Field(default=None, max_length=800)


class ConversationalAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=20000)
    attached: IntentAttachmentContext = Field(default_factory=IntentAttachmentContext)
    chat_thread_id: UUID | None = None


class ConversationalAnswerResponse(BaseModel):
    message: MessageOut

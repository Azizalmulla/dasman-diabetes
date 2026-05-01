from datetime import datetime
from decimal import Decimal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, field_validator

from dasman.db.models.enums import AgentRunMode, CreativityLevel
from dasman.workflows import normalize_workflow_id


class AgentRunCreateRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    mode: AgentRunMode = AgentRunMode.DISCOVERY_LAB
    creativity_level: CreativityLevel = CreativityLevel.BALANCED
    prompt: str = Field(min_length=1, max_length=20000)
    options: dict = Field(default_factory=dict)
    chat_thread_id: UUID | None = None

    @field_validator("mode", mode="before")
    @classmethod
    def normalize_mode(cls, value: object) -> object:
        return normalize_workflow_id(value)


class ToolCallOut(BaseModel):
    id: UUID
    agent_step_id: UUID
    tool_name: str
    is_stubbed: bool
    input_json: dict
    output_json: dict | None
    latency_ms: int | None
    estimated_cost: Decimal | None
    error: str | None
    created_at: datetime


class AgentStepOut(BaseModel):
    id: UUID
    agent_run_id: UUID
    ordinal: int
    agent_name: str
    input_json: dict
    output_json: dict | None
    status: str
    prompt_name: str | None
    prompt_version: str | None
    started_at: datetime | None
    finished_at: datetime | None
    error: str | None
    tool_calls: list[ToolCallOut] = Field(default_factory=list)


class AgentRunOut(BaseModel):
    id: UUID
    workspace_id: UUID
    started_by: UUID | None
    chat_thread_id: UUID | None
    mode: str
    creativity_level: str
    input_json: dict
    status: str
    model_profile: str | None
    model_used: str | None
    input_tokens: int
    output_tokens: int
    estimated_cost: Decimal
    started_at: datetime
    finished_at: datetime | None
    error: str | None
    steps: list[AgentStepOut] = Field(default_factory=list)


class AgentRunResponse(BaseModel):
    agent_run: AgentRunOut

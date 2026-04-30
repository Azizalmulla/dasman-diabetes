from pydantic import BaseModel, ConfigDict, Field

from dasman.schemas.intent import IntentAttachmentContext
from dasman.schemas.message import MessageOut


class ConversationalAnswerRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")

    prompt: str = Field(min_length=1, max_length=20000)
    attached: IntentAttachmentContext = Field(default_factory=IntentAttachmentContext)


class ConversationalAnswerResponse(BaseModel):
    message: MessageOut

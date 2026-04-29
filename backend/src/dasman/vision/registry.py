from __future__ import annotations

from dasman.config import Settings
from dasman.vision.openai_provider import OpenAIVisionProvider
from dasman.vision.provider import VisionProvider


def build_vision_provider(settings: Settings) -> VisionProvider:
    return OpenAIVisionProvider(settings)

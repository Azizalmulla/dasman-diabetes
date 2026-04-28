from dataclasses import dataclass

from dasman.config import Settings
from dasman.llm.openai_provider import OpenAIProvider
from dasman.llm.provider import LLMProvider


@dataclass(frozen=True)
class ModelRegistry:
    main: str
    router_planner: str
    critic: str
    safety: str


@dataclass(frozen=True)
class LLMRegistry:
    provider: LLMProvider
    models: ModelRegistry


def build_llm_registry(settings: Settings) -> LLMRegistry:
    return LLMRegistry(
        provider=OpenAIProvider(settings),
        models=ModelRegistry(
            main=settings.openai_model_main,
            router_planner=settings.openai_model_router,
            critic=settings.openai_model_critic,
            safety=settings.openai_model_safety,
        ),
    )

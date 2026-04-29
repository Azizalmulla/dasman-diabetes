import pytest

from dasman.config import Settings
from dasman.llm.openai_provider import OpenAIProvider
from dasman.llm.provider import LLMConfigurationError, LLMMessage
from dasman.vision.openai_provider import OpenAIVisionProvider


@pytest.mark.asyncio
async def test_openai_provider_requires_api_key() -> None:
    provider = OpenAIProvider(Settings(openai_api_key=None))

    with pytest.raises(LLMConfigurationError):
        await provider.complete(
            model="gpt-5.5",
            messages=[LLMMessage(role="user", content="hello")],
        )


@pytest.mark.asyncio
async def test_openai_provider_requires_model_config() -> None:
    provider = OpenAIProvider(Settings(openai_api_key="test-key", openai_model_main=""))

    with pytest.raises(LLMConfigurationError):
        await provider.complete(
            model="",
            messages=[LLMMessage(role="user", content="hello")],
        )


def test_openai_provider_uses_model_specific_reasoning_effort_and_timeout() -> None:
    settings = Settings(
        openai_api_key="test-key",
        openai_model_main="gpt-5.5",
        openai_model_router="gpt-5.5-router",
        openai_model_critic="gpt-5.5-critic",
        openai_model_safety="gpt-5.5-safety",
        openai_timeout_router_seconds=12,
        openai_timeout_main_seconds=345,
        openai_timeout_critic_seconds=67,
        openai_timeout_safety_seconds=45,
        openai_reasoning_effort_router="low",
        openai_reasoning_effort_main="medium",
        openai_reasoning_effort_critic="medium",
        openai_reasoning_effort_safety="low",
    )
    provider = OpenAIProvider(settings)

    assert provider._timeout_for_model(settings.openai_model_router) == 12
    assert provider._timeout_for_model(settings.openai_model_main) == 345
    assert provider._timeout_for_model(settings.openai_model_critic) == 67
    assert provider._timeout_for_model(settings.openai_model_safety) == 45
    assert provider._reasoning_effort_for_model(settings.openai_model_router) == "low"
    assert provider._reasoning_effort_for_model(settings.openai_model_main) == "medium"


@pytest.mark.asyncio
async def test_openai_vision_provider_requires_vision_config(tmp_path) -> None:
    image_path = tmp_path / "image.png"
    image_path.write_bytes(b"image")
    provider = OpenAIVisionProvider(Settings(openai_api_key="test-key", openai_model_vision=""))

    with pytest.raises(LLMConfigurationError):
        await provider.analyze_image(
            model="",
            image_path=image_path,
            mime="image/png",
            prompt="Analyze safely.",
        )

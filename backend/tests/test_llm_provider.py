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

import pytest

from dasman.config import Settings
from dasman.llm.openai_provider import OpenAIProvider
from dasman.llm.provider import LLMConfigurationError, LLMMessage


@pytest.mark.asyncio
async def test_openai_provider_requires_api_key() -> None:
    provider = OpenAIProvider(Settings(openai_api_key=None))

    with pytest.raises(LLMConfigurationError):
        await provider.complete(
            model="gpt-5.5",
            messages=[LLMMessage(role="user", content="hello")],
        )

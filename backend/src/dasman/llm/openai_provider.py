from __future__ import annotations

import httpx

from dasman.config import Settings
from dasman.llm.provider import LLMCompletion, LLMConfigurationError, LLMMessage, LLMProviderError


class OpenAIProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def complete(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        response_format: str | None = None,
        temperature: float = 0.2,
    ) -> LLMCompletion:
        try:
            self.settings.validate_llm_runtime()
        except RuntimeError as exc:
            raise LLMConfigurationError(str(exc)) from exc

        payload: dict = {
            "model": model,
            "messages": [
                {"role": message.role, "content": message.content} for message in messages
            ],
            "temperature": temperature,
        }
        if response_format == "json":
            payload["response_format"] = {"type": "json_object"}

        try:
            async with httpx.AsyncClient(timeout=60) as client:
                response = await client.post(
                    f"{self.settings.openai_base_url.rstrip('/')}/chat/completions",
                    headers={
                        "authorization": f"Bearer {self.settings.openai_api_key}",
                        "content-type": "application/json",
                    },
                    json=payload,
                )
                response.raise_for_status()
        except httpx.HTTPError as exc:
            raise LLMProviderError(f"OpenAI provider request failed: {exc}") from exc

        data = response.json()
        usage = data.get("usage", {})
        choice = data.get("choices", [{}])[0]
        content = choice.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise LLMProviderError("OpenAI provider returned an empty completion")

        return LLMCompletion(
            content=content,
            model=data.get("model", model),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )

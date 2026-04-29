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

        if _uses_responses_api(model):
            return await self._complete_with_responses_api(
                model=model,
                messages=messages,
                response_format=response_format,
            )
        return await self._complete_with_chat_completions(
            model=model,
            messages=messages,
            response_format=response_format,
            temperature=temperature,
        )

    async def _complete_with_chat_completions(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        response_format: str | None,
        temperature: float,
    ) -> LLMCompletion:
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
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                f"OpenAI provider request failed (transport error: {type(exc).__name__})"
            ) from exc

        if response.status_code == 401:
            raise LLMConfigurationError(
                "OpenAI provider rejected the API key. Verify OPENAI_API_KEY in .env."
            )
        if response.status_code == 404 or response.status_code == 400:
            raise LLMConfigurationError(
                f"OpenAI provider rejected the configured model '{model}'. "
                "Set OPENAI_MODEL_MAIN/ROUTER/CRITIC/SAFETY in .env to a model "
                "available to your OpenAI account."
            )
        if response.status_code >= 400:
            raise LLMProviderError(
                f"OpenAI provider returned HTTP {response.status_code}"
            )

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

    async def _complete_with_responses_api(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        response_format: str | None,
    ) -> LLMCompletion:
        payload: dict = {
            "model": model,
            "input": [
                {"role": message.role, "content": message.content} for message in messages
            ],
            "reasoning": {"effort": "medium"},
        }
        if response_format == "json":
            payload["text"] = {"format": {"type": "json_object"}}

        response = await self._post_openai(
            endpoint="responses",
            payload=payload,
            model=model,
            provider_label="OpenAI provider",
            config_hint=(
                "Set OPENAI_MODEL_MAIN/ROUTER/CRITIC/SAFETY in .env to a "
                "Responses API model available to your OpenAI account."
            ),
        )

        data = response.json()
        content = _response_output_text(data)
        if not content:
            raise LLMProviderError("OpenAI provider returned an empty completion")
        usage = data.get("usage", {})
        return LLMCompletion(
            content=content,
            model=data.get("model", model),
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
        )

    async def _post_openai(
        self,
        *,
        endpoint: str,
        payload: dict,
        model: str,
        provider_label: str,
        config_hint: str,
    ) -> httpx.Response:
        try:
            async with httpx.AsyncClient(timeout=90) as client:
                response = await client.post(
                    f"{self.settings.openai_base_url.rstrip('/')}/{endpoint}",
                    headers={
                        "authorization": f"Bearer {self.settings.openai_api_key}",
                        "content-type": "application/json",
                    },
                    json=payload,
                )
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                f"{provider_label} request failed (transport error: {type(exc).__name__})"
            ) from exc

        if response.status_code == 401:
            raise LLMConfigurationError(
                f"{provider_label} rejected the API key. Verify OPENAI_API_KEY in .env."
            )
        if response.status_code in {400, 404}:
            raise LLMConfigurationError(
                f"{provider_label} rejected the configured model '{model}' "
                f"for /v1/{endpoint}. {config_hint}"
            )
        if response.status_code >= 400:
            raise LLMProviderError(f"{provider_label} returned HTTP {response.status_code}")
        return response


def _uses_responses_api(model: str) -> bool:
    normalized = model.lower()
    return normalized.startswith("gpt-5")


def _response_output_text(data: dict) -> str:
    output_text = data.get("output_text")
    if isinstance(output_text, str) and output_text.strip():
        return output_text

    parts: list[str] = []
    for item in data.get("output", []):
        if not isinstance(item, dict):
            continue
        for content in item.get("content", []):
            if not isinstance(content, dict):
                continue
            text = content.get("text")
            if isinstance(text, str):
                parts.append(text)
    return "\n".join(parts).strip()

from __future__ import annotations

import base64

import httpx

from dasman.config import Settings
from dasman.llm.provider import (
    LLMCompletion,
    LLMConfigurationError,
    LLMFileInput,
    LLMImageInput,
    LLMMessage,
    LLMProviderError,
)

READ_TIMEOUT_RETRY_ATTEMPTS = 1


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

    async def complete_with_files(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        files: list[LLMFileInput],
        response_format: str | None = None,
    ) -> LLMCompletion:
        return await self.complete_with_attachments(
            model=model,
            system_prompt=system_prompt,
            user_prompt=user_prompt,
            files=files,
            images=[],
            response_format=response_format,
        )

    async def complete_with_attachments(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        files: list[LLMFileInput] | None = None,
        images: list[LLMImageInput] | None = None,
        response_format: str | None = None,
    ) -> LLMCompletion:
        try:
            self.settings.validate_llm_runtime()
        except RuntimeError as exc:
            raise LLMConfigurationError(str(exc)) from exc
        if not _uses_responses_api(model):
            raise LLMConfigurationError(
                "File and image inputs require a Responses API model such as GPT-5.5."
            )

        content: list[dict] = [{"type": "input_text", "text": user_prompt}]
        for file_input in files or []:
            encoded = base64.b64encode(file_input.path.read_bytes()).decode("ascii")
            content.append(
                {
                    "type": "input_file",
                    "filename": file_input.filename,
                    "file_data": f"data:{file_input.mime};base64,{encoded}",
                    "detail": "low",
                }
            )
        for image_input in images or []:
            encoded = base64.b64encode(image_input.path.read_bytes()).decode("ascii")
            content.append(
                {
                    "type": "input_image",
                    "image_url": f"data:{image_input.mime};base64,{encoded}",
                    "detail": "high",
                }
            )

        payload: dict = {
            "model": model,
            "input": [
                {"role": "system", "content": system_prompt},
                {"role": "user", "content": content},
            ],
            "reasoning": {"effort": self._reasoning_effort_for_model(model)},
        }
        if response_format == "json":
            payload["text"] = {"format": _responses_json_object_format()}

        response = await self._post_openai(
            endpoint="responses",
            payload=payload,
            model=model,
            provider_label="OpenAI provider",
            config_hint=(
                "Set OPENAI_MODEL_MAIN in .env to a Responses API model that supports file and image inputs."
            ),
            timeout_seconds=self._timeout_for_model(model),
        )
        data = response.json()
        content_text = _response_output_text(data)
        if not content_text:
            raise LLMProviderError("OpenAI provider returned an empty attachment-input completion")
        usage = data.get("usage", {})
        return LLMCompletion(
            content=content_text,
            model=data.get("model", model),
            input_tokens=int(usage.get("input_tokens") or 0),
            output_tokens=int(usage.get("output_tokens") or 0),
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

        response = await self._post_openai(
            endpoint="chat/completions",
            payload=payload,
            model=model,
            provider_label="OpenAI provider",
            config_hint=(
                "Set OPENAI_MODEL_MAIN/ROUTER/CRITIC/SAFETY in .env to a "
                "Chat Completions model available to your OpenAI account."
            ),
            timeout_seconds=self._timeout_for_model(model),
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
            "reasoning": {"effort": self._reasoning_effort_for_model(model)},
        }
        if response_format == "json":
            payload["text"] = {"format": _responses_json_object_format()}

        response = await self._post_openai(
            endpoint="responses",
            payload=payload,
            model=model,
            provider_label="OpenAI provider",
            config_hint=(
                "Set OPENAI_MODEL_MAIN/ROUTER/CRITIC/SAFETY in .env to a "
                "Responses API model available to your OpenAI account."
            ),
            timeout_seconds=self._timeout_for_model(model),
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

    def _timeout_for_model(self, model: str) -> float:
        if model == self.settings.openai_model_router:
            return self.settings.openai_timeout_router_seconds
        if model == self.settings.openai_model_critic:
            return self.settings.openai_timeout_critic_seconds
        if model == self.settings.openai_model_safety:
            return self.settings.openai_timeout_safety_seconds
        return self.settings.openai_timeout_main_seconds

    def _reasoning_effort_for_model(self, model: str) -> str:
        if model == self.settings.openai_model_router:
            return self.settings.openai_reasoning_effort_router
        if model == self.settings.openai_model_critic:
            return self.settings.openai_reasoning_effort_critic
        if model == self.settings.openai_model_safety:
            return self.settings.openai_reasoning_effort_safety
        return self.settings.openai_reasoning_effort_main

    async def _post_openai(
        self,
        *,
        endpoint: str,
        payload: dict,
        model: str,
        provider_label: str,
        config_hint: str,
        timeout_seconds: float,
    ) -> httpx.Response:
        for attempt in range(READ_TIMEOUT_RETRY_ATTEMPTS + 1):
            try:
                async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                    response = await client.post(
                        f"{self.settings.openai_base_url.rstrip('/')}/{endpoint}",
                        headers={
                            "authorization": f"Bearer {self.settings.openai_api_key}",
                            "content-type": "application/json",
                        },
                        json=payload,
                    )
                break
            except httpx.ReadTimeout as exc:
                if attempt < READ_TIMEOUT_RETRY_ATTEMPTS:
                    continue
                raise LLMProviderError(
                    f"{provider_label} request timed out while waiting for OpenAI."
                ) from exc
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


def _responses_json_object_format() -> dict:
    return {
        "type": "json_schema",
        "name": "dasman_json_object",
        "schema": {"type": "object", "additionalProperties": True},
        "strict": False,
    }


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

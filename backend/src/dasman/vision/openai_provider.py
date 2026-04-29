from __future__ import annotations

import base64
from pathlib import Path

import httpx

from dasman.config import Settings
from dasman.llm.provider import LLMConfigurationError, LLMProviderError
from dasman.llm.openai_provider import (
    READ_TIMEOUT_RETRY_ATTEMPTS,
    _responses_json_object_format,
    _response_output_text,
    _safe_openai_error_hint,
    _uses_responses_api,
)
from dasman.vision.provider import VisionCompletion


class OpenAIVisionProvider:
    def __init__(self, settings: Settings) -> None:
        self.settings = settings

    async def analyze_image(
        self,
        *,
        model: str,
        image_path: Path,
        mime: str,
        prompt: str,
    ) -> VisionCompletion:
        return await self.analyze_images(model=model, images=[(image_path, mime)], prompt=prompt)

    async def analyze_images(
        self,
        *,
        model: str,
        images: list[tuple[Path, str]],
        prompt: str,
    ) -> VisionCompletion:
        try:
            self.settings.validate_vision_runtime()
        except RuntimeError as exc:
            raise LLMConfigurationError(str(exc)) from exc

        encoded_images = [
            (base64.b64encode(image_path.read_bytes()).decode("ascii"), mime)
            for image_path, mime in images
        ]
        if _uses_responses_api(model):
            return await self._analyze_with_responses_api(
                model=model,
                encoded_images=encoded_images,
                prompt=prompt,
            )
        return await self._analyze_with_chat_completions(
            model=model,
            encoded_images=encoded_images,
            prompt=prompt,
        )

    async def _analyze_with_chat_completions(
        self,
        *,
        model: str,
        encoded_images: list[tuple[str, str]],
        prompt: str,
    ) -> VisionCompletion:
        content: list[dict] = [{"type": "text", "text": prompt}]
        for encoded_image, mime in encoded_images:
            content.append(
                {
                    "type": "image_url",
                    "image_url": {"url": f"data:{mime};base64,{encoded_image}"},
                }
            )
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": content,
                }
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }

        response = await self._post_openai(
            endpoint="chat/completions",
            payload=payload,
            model=model,
            provider_label="OpenAI vision provider",
            config_hint=(
                "Set OPENAI_MODEL_VISION in .env to a vision-capable model "
                "available to your OpenAI account."
            ),
            timeout_seconds=self.settings.openai_timeout_vision_seconds,
        )

        data = response.json()
        usage = data.get("usage", {})
        choice = data.get("choices", [{}])[0]
        content = choice.get("message", {}).get("content")
        if not isinstance(content, str) or not content.strip():
            raise LLMProviderError("OpenAI vision provider returned an empty completion")

        return VisionCompletion(
            content=content,
            model=data.get("model", model),
            input_tokens=int(usage.get("prompt_tokens") or 0),
            output_tokens=int(usage.get("completion_tokens") or 0),
        )

    async def _analyze_with_responses_api(
        self,
        *,
        model: str,
        encoded_images: list[tuple[str, str]],
        prompt: str,
    ) -> VisionCompletion:
        content: list[dict] = [{"type": "input_text", "text": prompt}]
        for encoded_image, mime in encoded_images:
            content.append(
                {
                    "type": "input_image",
                    "image_url": f"data:{mime};base64,{encoded_image}",
                    "detail": "high",
                }
            )
        payload = {
            "model": model,
            "input": [
                {
                    "role": "user",
                    "content": content,
                }
            ],
            "reasoning": {"effort": self.settings.openai_reasoning_effort_vision},
            "text": {"format": _responses_json_object_format()},
        }
        response = await self._post_openai(
            endpoint="responses",
            payload=payload,
            model=model,
            provider_label="OpenAI vision provider",
            config_hint=(
                "Set OPENAI_MODEL_VISION in .env to a vision-capable Responses API "
                "model available to your OpenAI account."
            ),
            timeout_seconds=self.settings.openai_timeout_vision_seconds,
        )

        data = response.json()
        content = _response_output_text(data)
        if not content:
            raise LLMProviderError("OpenAI vision provider returned an empty completion")
        usage = data.get("usage", {})
        return VisionCompletion(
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
            error_hint = _safe_openai_error_hint(response)
            raise LLMConfigurationError(
                f"{provider_label} rejected the configured model '{model}' "
                f"for /v1/{endpoint}. {error_hint} {config_hint}"
            )
        if response.status_code >= 400:
            error_hint = _safe_openai_error_hint(response)
            raise LLMProviderError(
                f"{provider_label} returned HTTP {response.status_code}. {error_hint}"
            )
        return response

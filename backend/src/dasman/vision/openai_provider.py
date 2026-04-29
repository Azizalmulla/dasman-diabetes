from __future__ import annotations

import base64
from collections.abc import Callable
from pathlib import Path

import httpx

from dasman.config import Settings
from dasman.llm.provider import LLMConfigurationError, LLMProviderError
from dasman.llm.openai_provider import (
    READ_TIMEOUT_RETRY_ATTEMPTS,
    _responses_json_object_format,
    _response_output_text,
)
from dasman.vision.provider import IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE, VisionCompletion

RESPONSES_IMAGE_MIME_TYPES = {"image/png", "image/jpeg", "image/webp"}
IMAGE_SIGNATURES = {
    "image/png": b"\x89PNG\r\n\x1a\n",
    "image/jpeg": b"\xff\xd8\xff",
    "image/webp": b"RIFF",
}


class OpenAIVisionProvider:
    def __init__(
        self,
        settings: Settings,
        *,
        transport_factory: Callable[[], httpx.AsyncBaseTransport] | None = None,
    ) -> None:
        self.settings = settings
        self.transport_factory = transport_factory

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

        image_data_urls = [_image_data_url(image_path=image_path, mime=mime) for image_path, mime in images]
        return await self._analyze_with_responses_api(
            model=model,
            image_data_urls=image_data_urls,
            prompt=prompt,
        )

    async def _analyze_with_responses_api(
        self,
        *,
        model: str,
        image_data_urls: list[str],
        prompt: str,
    ) -> VisionCompletion:
        content: list[dict] = [{"type": "input_text", "text": prompt}]
        for image_data_url in image_data_urls:
            content.append(
                {
                    "type": "input_image",
                    "image_url": image_data_url,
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
            provider_label="OpenAI vision provider",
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
        provider_label: str,
        timeout_seconds: float,
    ) -> httpx.Response:
        for attempt in range(READ_TIMEOUT_RETRY_ATTEMPTS + 1):
            try:
                transport = self.transport_factory() if self.transport_factory else None
                async with httpx.AsyncClient(timeout=timeout_seconds, transport=transport) as client:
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
            raise LLMConfigurationError(IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE)
        if response.status_code in {400, 404}:
            raise LLMConfigurationError(IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE)
        if response.status_code >= 400:
            raise LLMProviderError(f"{provider_label} returned HTTP {response.status_code}.")
        return response


def _image_data_url(*, image_path: Path, mime: str) -> str:
    normalized_mime = _normalized_image_mime(mime)
    image_bytes = image_path.read_bytes()
    detected_mime = _detect_image_mime(image_bytes)
    if normalized_mime not in RESPONSES_IMAGE_MIME_TYPES or detected_mime != normalized_mime:
        raise LLMConfigurationError(IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE)
    encoded = base64.b64encode(image_bytes).decode("ascii")
    return f"data:{normalized_mime};base64,{encoded}"


def _normalized_image_mime(mime: str) -> str:
    normalized = (mime or "").strip().lower()
    if normalized == "image/jpg":
        return "image/jpeg"
    return normalized


def _detect_image_mime(image_bytes: bytes) -> str | None:
    if image_bytes.startswith(IMAGE_SIGNATURES["image/png"]):
        return "image/png"
    if image_bytes.startswith(IMAGE_SIGNATURES["image/jpeg"]):
        return "image/jpeg"
    if image_bytes.startswith(IMAGE_SIGNATURES["image/webp"]) and image_bytes[8:12] == b"WEBP":
        return "image/webp"
    return None

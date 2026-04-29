from __future__ import annotations

import base64
from pathlib import Path

import httpx

from dasman.config import Settings
from dasman.llm.provider import LLMConfigurationError, LLMProviderError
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
        try:
            self.settings.validate_vision_runtime()
        except RuntimeError as exc:
            raise LLMConfigurationError(str(exc)) from exc

        encoded_image = base64.b64encode(image_path.read_bytes()).decode("ascii")
        payload = {
            "model": model,
            "messages": [
                {
                    "role": "user",
                    "content": [
                        {"type": "text", "text": prompt},
                        {
                            "type": "image_url",
                            "image_url": {"url": f"data:{mime};base64,{encoded_image}"},
                        },
                    ],
                }
            ],
            "response_format": {"type": "json_object"},
            "temperature": 0.2,
        }

        try:
            async with httpx.AsyncClient(timeout=90) as client:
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
            raise LLMProviderError(f"OpenAI vision provider request failed: {exc}") from exc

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

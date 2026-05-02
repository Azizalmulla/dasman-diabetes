from __future__ import annotations

import base64
import json
from collections.abc import AsyncIterator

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
        model_role: str | None = None,
    ) -> LLMCompletion:
        try:
            self.settings.validate_llm_runtime()
        except RuntimeError as exc:
            raise LLMConfigurationError(str(exc)) from exc

        if _uses_responses_api(model):
            return await self._complete_with_responses_api(
                model=model,
                model_role=model_role,
                messages=messages,
                response_format=response_format,
            )
        return await self._complete_with_chat_completions(
            model=model,
            model_role=model_role,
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
        model_role: str | None = None,
    ) -> LLMCompletion:
        return await self.complete_with_attachments(
            model=model,
            model_role=model_role,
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
        model_role: str | None = None,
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
            "reasoning": {"effort": self._reasoning_effort_for_role(model_role)},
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
            timeout_seconds=self._timeout_for_role(model_role),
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

    async def stream_complete(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float = 0.2,
        model_role: str | None = None,
    ) -> AsyncIterator[str]:
        try:
            self.settings.validate_llm_runtime()
        except RuntimeError as exc:
            raise LLMConfigurationError(str(exc)) from exc

        if _uses_responses_api(model):
            payload: dict = {
                "model": model,
                "input": [
                    {"role": message.role, "content": message.content} for message in messages
                ],
                "reasoning": {"effort": self._reasoning_effort_for_role(model_role)},
                "stream": True,
            }
            async for delta in self._stream_openai(
                endpoint="responses",
                payload=payload,
                model=model,
                provider_label="OpenAI provider",
                config_hint="Set OPENAI_MODEL_MAIN in .env to a streaming-capable Responses API model.",
                timeout_seconds=self._timeout_for_role(model_role),
                parser=_responses_stream_delta,
            ):
                yield delta
            return

        payload = {
            "model": model,
            "messages": [
                {"role": message.role, "content": message.content} for message in messages
            ],
            "temperature": temperature,
            "stream": True,
        }
        async for delta in self._stream_openai(
            endpoint="chat/completions",
            payload=payload,
            model=model,
            provider_label="OpenAI provider",
            config_hint="Set OPENAI_MODEL_MAIN in .env to a streaming-capable Chat Completions model.",
            timeout_seconds=self._timeout_for_role(model_role),
            parser=_chat_completions_stream_delta,
        ):
            yield delta

    async def stream_complete_with_attachments(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        files: list[LLMFileInput] | None = None,
        images: list[LLMImageInput] | None = None,
        model_role: str | None = None,
    ) -> AsyncIterator[str]:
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
            "reasoning": {"effort": self._reasoning_effort_for_role(model_role)},
            "stream": True,
        }
        async for delta in self._stream_openai(
            endpoint="responses",
            payload=payload,
            model=model,
            provider_label="OpenAI provider",
            config_hint="Set OPENAI_MODEL_MAIN in .env to a streaming-capable Responses API model.",
            timeout_seconds=self._timeout_for_role(model_role),
            parser=_responses_stream_delta,
        ):
            yield delta

    async def _complete_with_chat_completions(
        self,
        *,
        model: str,
        model_role: str | None,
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
            timeout_seconds=self._timeout_for_role(model_role),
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
        model_role: str | None,
        messages: list[LLMMessage],
        response_format: str | None,
    ) -> LLMCompletion:
        payload: dict = {
            "model": model,
            "input": [
                {"role": message.role, "content": message.content} for message in messages
            ],
            "reasoning": {"effort": self._reasoning_effort_for_role(model_role)},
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
            timeout_seconds=self._timeout_for_role(model_role),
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

    def _timeout_for_role(self, model_role: str | None) -> float:
        role = _normalized_model_role(model_role)
        if role == "router":
            return self.settings.openai_timeout_router_seconds
        if role == "critic":
            return self.settings.openai_timeout_critic_seconds
        if role == "safety":
            return self.settings.openai_timeout_safety_seconds
        return self.settings.openai_timeout_main_seconds

    def _reasoning_effort_for_role(self, model_role: str | None) -> str:
        role = _normalized_model_role(model_role)
        if role == "router":
            return self.settings.openai_reasoning_effort_router
        if role == "critic":
            return self.settings.openai_reasoning_effort_critic
        if role == "safety":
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

    async def _stream_openai(
        self,
        *,
        endpoint: str,
        payload: dict,
        model: str,
        provider_label: str,
        config_hint: str,
        timeout_seconds: float,
        parser,
    ) -> AsyncIterator[str]:
        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                async with client.stream(
                    "POST",
                    f"{self.settings.openai_base_url.rstrip('/')}/{endpoint}",
                    headers={
                        "authorization": f"Bearer {self.settings.openai_api_key}",
                        "content-type": "application/json",
                    },
                    json=payload,
                ) as response:
                    if response.status_code == 401:
                        raise LLMConfigurationError(
                            f"{provider_label} rejected the API key. Verify OPENAI_API_KEY in .env."
                        )
                    if response.status_code in {400, 404}:
                        error_body = await response.aread()
                        error_hint = _safe_openai_error_hint_from_bytes(error_body)
                        raise LLMConfigurationError(
                            f"{provider_label} rejected the configured model '{model}' "
                            f"for /v1/{endpoint}. {error_hint} {config_hint}"
                        )
                    if response.status_code >= 400:
                        error_body = await response.aread()
                        error_hint = _safe_openai_error_hint_from_bytes(error_body)
                        raise LLMProviderError(
                            f"{provider_label} returned HTTP {response.status_code}. {error_hint}"
                        )
                    async for line in response.aiter_lines():
                        if not line.startswith("data: "):
                            continue
                        payload_text = line.removeprefix("data: ").strip()
                        if not payload_text or payload_text == "[DONE]":
                            continue
                        try:
                            data = json.loads(payload_text)
                        except json.JSONDecodeError:
                            continue
                        delta = parser(data)
                        if delta:
                            yield delta
        except httpx.ReadTimeout as exc:
            raise LLMProviderError(
                f"{provider_label} request timed out while streaming from OpenAI."
            ) from exc
        except httpx.HTTPError as exc:
            raise LLMProviderError(
                f"{provider_label} streaming request failed (transport error: {type(exc).__name__})"
            ) from exc


def _uses_responses_api(model: str) -> bool:
    normalized = model.lower()
    return normalized.startswith("gpt-5")


def _normalized_model_role(model_role: str | None) -> str:
    role = (model_role or "main").lower().replace("-", "_")
    if role in {"router", "planner", "router_planner"}:
        return "router"
    if role in {"critic", "safety", "main"}:
        return role
    return "main"


def _responses_json_object_format() -> dict:
    return {
        "type": "json_schema",
        "name": "dasman_json_object",
        "schema": {"type": "object", "properties": {}, "additionalProperties": True},
        "strict": False,
    }


def _safe_openai_error_hint(response: httpx.Response) -> str:
    try:
        error = response.json().get("error", {})
    except ValueError:
        return ""
    if not isinstance(error, dict):
        return ""
    parts = []
    code = error.get("code")
    param = error.get("param")
    message = error.get("message")
    if code:
        parts.append(f"code={code}")
    if param:
        parts.append(f"param={param}")
    if isinstance(message, str) and message:
        parts.append(f"message={message[:240]}")
    return f"OpenAI error ({'; '.join(parts)})." if parts else ""


def _safe_openai_error_hint_from_bytes(content: bytes) -> str:
    try:
        error = json.loads(content.decode("utf-8")).get("error", {})
    except (UnicodeDecodeError, ValueError, AttributeError):
        return ""
    if not isinstance(error, dict):
        return ""
    parts = []
    code = error.get("code")
    param = error.get("param")
    message = error.get("message")
    if code:
        parts.append(f"code={code}")
    if param:
        parts.append(f"param={param}")
    if isinstance(message, str) and message:
        parts.append(f"message={message[:240]}")
    return f"OpenAI error ({'; '.join(parts)})." if parts else ""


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


def _responses_stream_delta(data: dict) -> str:
    if data.get("type") == "response.output_text.delta":
        delta = data.get("delta")
        return delta if isinstance(delta, str) else ""
    return ""


def _chat_completions_stream_delta(data: dict) -> str:
    choices = data.get("choices")
    if not isinstance(choices, list) or not choices:
        return ""
    delta = choices[0].get("delta", {}).get("content")
    return delta if isinstance(delta, str) else ""

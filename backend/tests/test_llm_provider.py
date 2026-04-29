import base64
import json

import httpx
import pytest

from dasman.config import Settings
from dasman.llm.openai_provider import OpenAIProvider
from dasman.llm.provider import LLMConfigurationError, LLMMessage
from dasman.vision.openai_provider import OpenAIVisionProvider
from dasman.vision.provider import IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE

PNG_BYTES = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAABgAAAAYCAIAAABvFaqvAAAAKElEQVR4nGP4sKXnQ0UP5SQDVUwBkgyjLhp10aiLRl006qJRF5FNAgBtBqi9UjPZMgAAAABJRU5ErkJggg=="
)
JPEG_BYTES = base64.b64decode(
    "/9j/4AAQSkZJRgABAQAASABIAAD/4QBMRXhpZgAATU0AKgAAAAgAAYdpAAQAAAABAAAAGgAAAAAAA6ABAAMAAAABAAEAAKACAAQAAAABAAAAGKADAAQAAAABAAAAGAAAAAD/7QA4UGhvdG9zaG9wIDMuMAA4QklNBAQAAAAAAAA4QklNBCUAAAAAABDUHYzZjwCyBOmACZjs+EJ+/8AAEQgAGAAYAwEiAAIRAQMRAf/EAB8AAAEFAQEBAQEBAAAAAAAAAAABAgMEBQYHCAkKC//EALUQAAIBAwMCBAMFBQQEAAABfQECAwAEEQUSITFBBhNRYQcicRQygZGhCCNCscEVUtHwJDNicoIJChYXGBkaJSYnKCkqNDU2Nzg5OkNERUZHSElKU1RVVldYWVpjZGVmZ2hpanN0dXZ3eHl6g4SFhoeIiYqSk5SVlpeYmZqio6Slpqeoqaqys7S1tre4ubrCw8TFxsfIycrS09TV1tfY2drh4uPk5ebn6Onq8fLz9PX29/j5+v/EAB8BAAMBAQEBAQEBAQEAAAAAAAABAgMEBQYHCAkKC//EALURAAIBAgQEAwQHBQQEAAECdwABAgMRBAUhMQYSQVEHYXETIjKBCBRCkaGxwQkjM1LwFWJy0QoWJDThJfEXGBkaJicoKSo1Njc4OTpDREVGR0hJSlNUVVZXWFlaY2RlZmdoaWpzdHV2d3h5eoKDhIWGh4iJipKTlJWWl5iZmqKjpKWmp6ipqrKztLW2t7i5usLDxMXGx8jJytLT1NXW19jZ2uLj5OXm5+jp6vLz9PX29/j5+v/bAEMAAgICAgICAwICAwUDAwMFBgUFBQUGCAYGBgYGCAoICAgICAgKCgoKCgoKCgwMDAwMDA4ODg4ODw8PDw8PDw8PD//bAEMBAgICBAQEBwQEBxALCQsQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEBAQEP/dAAQAAv/aAAwDAQACEQMRAD8A+vvvf7W78c5/76znd/tZ3fx7/wDSD73+1u/HOf8AvrOd3+1nd/Hv/wBIPvf7W78c5/76znd/tZ3fx7/9IPvf7W78c5/76znd/tZ3fx7/APSPy8/rgPvf7W78c5/76znd/tZ3fx7/APSD7F/06/8AkD/7io+9/tbvxzn/AL6znd/tZ3fx7/8ASD7F/wBOv/kD/wC4qAP/0Pr773+1u/HOf++s53f7Wd38e/8A0g+9/tbvxzn/AL6znd/tZ3fx7/8ASCy/5df+2H/tlRZf8uv/AGw/9sq/Lz+uA+9/tbvxzn/vrOd3+1nd/Hv/ANIPsX/Tr/5A/wDuKiy/5df+2H/tlXo1AH//2Q=="
)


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


def test_openai_provider_uses_role_specific_reasoning_effort_and_timeout() -> None:
    settings = Settings(
        openai_api_key="test-key",
        openai_model_main="gpt-5.5",
        openai_model_router="gpt-5.5",
        openai_model_critic="gpt-5.5",
        openai_model_safety="gpt-5.5",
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

    assert provider._timeout_for_role("router") == 12
    assert provider._timeout_for_role("main") == 345
    assert provider._timeout_for_role("critic") == 67
    assert provider._timeout_for_role("safety") == 45
    assert provider._reasoning_effort_for_role("router") == "low"
    assert provider._reasoning_effort_for_role("main") == "medium"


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


@pytest.mark.asyncio
async def test_openai_vision_provider_uses_responses_input_image_data_urls(tmp_path) -> None:
    requests: list[dict] = []

    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(json.loads(request.content.decode()))
        return httpx.Response(
            200,
            json={
                "model": "gpt-5.5",
                "output_text": '{"image_quality":"adequate","limitations":["research only"]}',
                "usage": {"input_tokens": 12, "output_tokens": 8},
            },
        )

    png_path = tmp_path / "image.png"
    jpg_path = tmp_path / "image.jpg"
    png_path.write_bytes(PNG_BYTES)
    jpg_path.write_bytes(JPEG_BYTES)
    provider = OpenAIVisionProvider(
        Settings(openai_api_key="test-key", openai_model_vision="gpt-5.5"),
        transport_factory=lambda: httpx.MockTransport(handler),
    )

    completion = await provider.analyze_images(
        model="gpt-5.5",
        images=[(png_path, "image/png"), (jpg_path, "image/jpeg")],
        prompt="Analyze safely.",
    )

    assert completion.model == "gpt-5.5"
    payload = requests[0]
    assert payload["model"] == "gpt-5.5"
    content = payload["input"][0]["content"]
    assert content[0] == {"type": "input_text", "text": "Analyze safely."}
    assert content[1]["type"] == "input_image"
    assert content[1]["image_url"].startswith("data:image/png;base64,")
    assert content[2]["type"] == "input_image"
    assert content[2]["image_url"].startswith("data:image/jpeg;base64,")
    assert "input_file" not in json.dumps(payload)
    assert str(png_path) not in json.dumps(payload)
    assert str(jpg_path) not in json.dumps(payload)


@pytest.mark.asyncio
async def test_openai_vision_provider_rejects_mime_mismatch_without_calling_openai(
    tmp_path,
) -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(200, json={})

    image_path = tmp_path / "image.png"
    image_path.write_bytes(PNG_BYTES)
    provider = OpenAIVisionProvider(
        Settings(openai_api_key="test-key", openai_model_vision="gpt-5.5"),
        transport_factory=lambda: httpx.MockTransport(handler),
    )

    with pytest.raises(LLMConfigurationError, match=IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE):
        await provider.analyze_image(
            model="gpt-5.5",
            image_path=image_path,
            mime="image/jpeg",
            prompt="Analyze safely.",
        )
    assert calls == 0


@pytest.mark.asyncio
async def test_openai_vision_provider_model_rejection_is_clean(tmp_path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            400,
            json={
                "error": {
                    "message": "raw provider error that should not be surfaced",
                    "code": "invalid_value",
                    "param": "input",
                }
            },
        )

    image_path = tmp_path / "image.png"
    image_path.write_bytes(PNG_BYTES)
    provider = OpenAIVisionProvider(
        Settings(openai_api_key="test-key", openai_model_vision="gpt-5.5"),
        transport_factory=lambda: httpx.MockTransport(handler),
    )

    with pytest.raises(LLMConfigurationError) as exc_info:
        await provider.analyze_image(
            model="gpt-5.5",
            image_path=image_path,
            mime="image/png",
            prompt="Analyze safely.",
        )
    assert str(exc_info.value) == IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE

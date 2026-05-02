from __future__ import annotations

from collections.abc import AsyncIterator
from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


class LLMProviderError(RuntimeError):
    """Base error for LLM provider failures."""


class LLMConfigurationError(LLMProviderError):
    """Raised when a provider is not configured for runtime calls."""


@dataclass(frozen=True)
class LLMMessage:
    role: str
    content: str


@dataclass(frozen=True)
class LLMCompletion:
    content: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


@dataclass(frozen=True)
class LLMFileInput:
    path: Path
    filename: str
    mime: str


@dataclass(frozen=True)
class LLMImageInput:
    path: Path
    mime: str
    filename: str | None = None


class LLMProvider(Protocol):
    async def complete(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        response_format: str | None = None,
        temperature: float = 0.2,
        model_role: str | None = None,
    ) -> LLMCompletion:
        """Return a model completion. All vendor calls must go through this method."""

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
        """Return a model completion with explicit file inputs."""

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
        """Return a model completion with explicit file and image inputs."""

    def stream_complete(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        temperature: float = 0.2,
        model_role: str | None = None,
    ) -> AsyncIterator[str]:
        """Stream plain text deltas for a model completion."""

    def stream_complete_with_attachments(
        self,
        *,
        model: str,
        system_prompt: str,
        user_prompt: str,
        files: list[LLMFileInput] | None = None,
        images: list[LLMImageInput] | None = None,
        model_role: str | None = None,
    ) -> AsyncIterator[str]:
        """Stream plain text deltas with explicit file and image inputs."""

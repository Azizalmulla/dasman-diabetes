from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path
from typing import Protocol


IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE = (
    "Image analysis is not configured for this model. Please check vision model settings."
)


@dataclass(frozen=True)
class VisionCompletion:
    content: str
    model: str
    input_tokens: int = 0
    output_tokens: int = 0


class VisionProvider(Protocol):
    async def analyze_image(
        self,
        *,
        model: str,
        image_path: Path,
        mime: str,
        prompt: str,
    ) -> VisionCompletion:
        """Return structured visual-analysis JSON for one uploaded image."""

    async def analyze_images(
        self,
        *,
        model: str,
        images: list[tuple[Path, str]],
        prompt: str,
    ) -> VisionCompletion:
        """Return structured visual-analysis JSON for one or more uploaded images."""

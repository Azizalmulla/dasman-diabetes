from __future__ import annotations

from dataclasses import dataclass
from pathlib import Path


@dataclass(frozen=True)
class PromptTemplate:
    name: str
    version: str
    template: str


class PromptRegistry:
    def __init__(self, prompt_dir: str) -> None:
        configured_path = Path(prompt_dir)
        self.prompt_dir = configured_path if configured_path.exists() else Path("docs/prompts")
        self._prompts = self._load_prompts()

    def get(self, name: str) -> PromptTemplate:
        prompt = self._prompts.get(name)
        if prompt is None:
            raise KeyError(f"Prompt not found: {name}")
        return prompt

    def _load_prompts(self) -> dict[str, PromptTemplate]:
        prompts: dict[str, PromptTemplate] = {}
        for path in self.prompt_dir.glob("*_v*.md"):
            stem = path.stem
            name, version = stem.rsplit("_", 1)
            prompts[name] = PromptTemplate(name=name, version=version, template=path.read_text())
        return prompts

from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from dasman.db.models.agent import AgentRun, AgentStep, ToolCall
from dasman.db.models.enums import RunStatus, StepStatus
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.llm.prompts import PromptRegistry, PromptTemplate
from dasman.llm.provider import LLMMessage, LLMProviderError
from dasman.llm.registry import LLMRegistry

CITATION_LIKE_PATTERNS = [
    re.compile(r"\bPMID\s*:?\s*\d+\b", re.IGNORECASE),
    re.compile(r"\bdoi\s*:?\s*10\.\S+\b", re.IGNORECASE),
    re.compile(r"\b10\.\d{4,9}/\S+\b", re.IGNORECASE),
    re.compile(r"\bNCT\d{8}\b", re.IGNORECASE),
    re.compile(r"https?://\S+", re.IGNORECASE),
    re.compile(r"\b[A-Z][A-Za-z-]+ et al\."),
]
CITATION_REPLACEMENT = "[removed citation-like claim: evidence is stubbed/example only]"
DISALLOWED_CITATION_KEYS = {
    "authors",
    "citation",
    "citations",
    "doi",
    "pmid",
    "pubmed_id",
    "reference",
    "references",
    "study_title",
    "paper_title",
    "url",
}


@dataclass
class AgentContext:
    db: AsyncSession
    workspace: Workspace
    user: User
    llm: LLMRegistry
    prompts: PromptRegistry


class DiscoveryLabOrchestrator:
    def __init__(self, context: AgentContext) -> None:
        self.context = context

    async def run(self, agent_run: AgentRun, *, prompt: str, creativity_level: str) -> dict[str, Any]:
        try:
            router_output = await self._run_llm_step(
                agent_run,
                ordinal=1,
                agent_name="router",
                prompt_name="router",
                model=self.context.llm.models.router_planner,
                user_payload={"prompt": prompt},
            )
            planner_output = await self._run_llm_step(
                agent_run,
                ordinal=2,
                agent_name="planner",
                prompt_name="planner",
                model=self.context.llm.models.router_planner,
                user_payload={"prompt": prompt, "router_output": router_output},
            )
            evidence_output = await self._run_stub_evidence_step(
                agent_run,
                ordinal=3,
                prompt=prompt,
                planner_output=planner_output,
            )
            synthesis_output = await self._run_llm_step(
                agent_run,
                ordinal=4,
                agent_name="synthesis",
                prompt_name="discovery_synthesis",
                model=self.context.llm.models.main,
                user_payload={
                    "prompt": prompt,
                    "creativity_level": creativity_level,
                    "planner_output": planner_output,
                    "stubbed_evidence": evidence_output,
                    "required_evidence_status": "stubbed_example_evidence",
                },
            )
            synthesis_output = _normalize_discovery_output(
                synthesis_output,
                prompt=prompt,
                creativity_level=creativity_level,
            )
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=5,
                agent_name="critic",
                prompt_name="critic",
                model=self.context.llm.models.critic,
                user_payload=synthesis_output,
            )
            final_output = _apply_critic_reviews(synthesis_output, critic_output)
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=6,
                agent_name="safety",
                prompt_name="safety",
                model=self.context.llm.models.safety,
                user_payload=final_output,
            )
            final_output["safety_review"] = _remove_citation_like_claims(safety_output)
            final_output["evidence_status"] = "stubbed_example_evidence"
            final_output.setdefault("overall_limitations", []).append(
                "Evidence is stubbed/example evidence. No real literature search was performed."
            )
            await self._record_final_step(agent_run, final_output)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise

    async def _run_llm_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        agent_name: str,
        prompt_name: str,
        model: str,
        user_payload: dict[str, Any],
    ) -> dict[str, Any]:
        prompt_template = self.context.prompts.get(prompt_name)
        started_at = datetime.now(UTC)
        step = AgentStep(
            agent_run_id=agent_run.id,
            ordinal=ordinal,
            agent_name=agent_name,
            input_json=user_payload,
            status=StepStatus.RUNNING,
            prompt_name=prompt_template.name,
            prompt_version=prompt_template.version,
            started_at=started_at,
        )
        self.context.db.add(step)
        await self.context.db.flush()

        try:
            completion = await self.context.llm.provider.complete(
                model=model,
                messages=[
                    LLMMessage(role="system", content=prompt_template.template),
                    LLMMessage(role="user", content=json.dumps(user_payload, default=str)),
                ],
                response_format="json",
                temperature=0.4,
            )
            output = _loads_json_object(completion.content)
        except Exception as exc:
            step.status = StepStatus.FAILED
            step.error = str(exc)
            step.finished_at = datetime.now(UTC)
            raise

        step.output_json = output
        step.status = StepStatus.SUCCEEDED
        step.finished_at = datetime.now(UTC)
        agent_run.input_tokens += completion.input_tokens
        agent_run.output_tokens += completion.output_tokens
        # Estimated cost remains 0 until a model pricing table is introduced.
        agent_run.model_used = completion.model
        return output

    async def _run_stub_evidence_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        prompt: str,
        planner_output: dict[str, Any],
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        output = {
            "source": "stub",
            "is_stubbed": True,
            "evidence_status": "stubbed_example_evidence",
            "warning": (
                "Stubbed/example evidence only. Not real PubMed, Semantic Scholar, "
                "ClinicalTrials.gov, Open Targets, Monarch, guideline, or literature evidence."
            ),
            "items": [],
        }
        step = AgentStep(
            agent_run_id=agent_run.id,
            ordinal=ordinal,
            agent_name="stub_evidence",
            input_json={"prompt": prompt, "planner_output": planner_output},
            output_json=output,
            status=StepStatus.SUCCEEDED,
            started_at=now,
            finished_at=now,
        )
        self.context.db.add(step)
        await self.context.db.flush()
        self.context.db.add(
            ToolCall(
                agent_step_id=step.id,
                tool_name="stub_research_evidence",
                is_stubbed=True,
                input_json={"prompt": prompt},
                output_json=output,
                latency_ms=0,
                estimated_cost=Decimal("0"),
            )
        )
        return output

    async def _record_final_step(self, agent_run: AgentRun, final_output: dict[str, Any]) -> None:
        now = datetime.now(UTC)
        self.context.db.add(
            AgentStep(
                agent_run_id=agent_run.id,
                ordinal=7,
                agent_name="final_response",
                input_json={"assembled_from_steps": True},
                output_json=final_output,
                status=StepStatus.SUCCEEDED,
                prompt_name=None,
                prompt_version=None,
                started_at=now,
                finished_at=now,
            )
        )


def _loads_json_object(content: str) -> dict[str, Any]:
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMProviderError("LLM did not return valid JSON") from exc
    if not isinstance(parsed, dict):
        raise LLMProviderError("LLM JSON response must be an object")
    return parsed


def _normalize_discovery_output(
    output: dict[str, Any],
    *,
    prompt: str,
    creativity_level: str,
) -> dict[str, Any]:
    output.setdefault("research_goal_interpretation", prompt)
    output["creativity_level"] = creativity_level
    output["evidence_status"] = "stubbed_example_evidence"
    hypotheses = output.setdefault("generated_hypotheses", [])
    if not isinstance(hypotheses, list):
        output["generated_hypotheses"] = []
    for hypothesis in output["generated_hypotheses"]:
        if isinstance(hypothesis, dict):
            hypothesis.setdefault("critic_review", "Pending critic review.")
    output.setdefault("overall_limitations", [])
    output.setdefault("suggested_next_steps", [])
    return _remove_citation_like_claims(output)


def _apply_critic_reviews(synthesis: dict[str, Any], critic: dict[str, Any]) -> dict[str, Any]:
    critic = _remove_citation_like_claims(critic)
    reviews = critic.get("critic_reviews", [])
    hypotheses = synthesis.get("generated_hypotheses", [])
    if isinstance(reviews, list) and isinstance(hypotheses, list):
        for review in reviews:
            if not isinstance(review, dict):
                continue
            index = review.get("hypothesis_index")
            if isinstance(index, int) and 0 <= index < len(hypotheses) and isinstance(
                hypotheses[index], dict
            ):
                hypotheses[index]["critic_review"] = review
    synthesis["critic_summary"] = critic.get("overall_critique", "")
    return synthesis


def _remove_citation_like_claims(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _remove_citation_like_claims(item)
            for key, item in value.items()
            if key.lower() not in DISALLOWED_CITATION_KEYS
        }
    if isinstance(value, list):
        return [_remove_citation_like_claims(item) for item in value]
    if isinstance(value, str):
        cleaned = value
        for pattern in CITATION_LIKE_PATTERNS:
            cleaned = pattern.sub(CITATION_REPLACEMENT, cleaned)
        return cleaned
    return value


def render_discovery_markdown(output: dict[str, Any]) -> str:
    lines = [
        "## Discovery Lab Result",
        "",
        "**Evidence status:** Evidence is stubbed/example evidence. No real literature search was "
        "performed. No real literature, clinical-trials, "
        "guideline, Open Targets, Monarch, or external scientific search was performed.",
        "",
        f"**Research goal interpretation:** {output.get('research_goal_interpretation', '')}",
        f"**Creativity level:** {output.get('creativity_level', '')}",
        "",
        "### Generated Hypotheses",
    ]
    for index, hypothesis in enumerate(output.get("generated_hypotheses", []), start=1):
        if not isinstance(hypothesis, dict):
            continue
        lines.extend(
            [
                "",
                f"#### {index}. {hypothesis.get('hypothesis', 'Untitled hypothesis')}",
                f"- Why it matters: {hypothesis.get('why_it_matters', '')}",
                f"- Possible mechanism: {hypothesis.get('possible_mechanism', '')}",
                (
                    "- Scores: "
                    f"novelty {hypothesis.get('novelty_score', '')}, "
                    f"impact {hypothesis.get('impact_score', '')}, "
                    f"feasibility {hypothesis.get('feasibility_score', '')}"
                ),
                f"- Evidence strength: {hypothesis.get('evidence_strength', '')}",
                f"- Required data: {', '.join(map(str, hypothesis.get('required_data', [])))}",
                f"- Confounders: {', '.join(map(str, hypothesis.get('confounders', [])))}",
                f"- Next experiment: {hypothesis.get('next_experiment', '')}",
                f"- Critic review: {hypothesis.get('critic_review', '')}",
            ]
        )
    lines.extend(
        [
            "",
            "### Overall Limitations",
            *[f"- {item}" for item in output.get("overall_limitations", [])],
            "",
            "### Suggested Next Steps",
            *[f"- {item}" for item in output.get("suggested_next_steps", [])],
        ]
    )
    return "\n".join(lines)

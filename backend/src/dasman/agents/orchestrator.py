from __future__ import annotations

import json
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any

from sqlalchemy.ext.asyncio import AsyncSession

from dasman.config import Settings
from dasman.db.models.agent import AgentRun, AgentStep, ToolCall
from dasman.db.models.enums import RunStatus, StepStatus
from dasman.db.models.user import User
from dasman.db.models.workspace import Workspace
from dasman.evidence.adapters import (
    ExternalEvidenceToolset,
    all_tools_failed,
    evidence_status_for_results,
)
from dasman.evidence.schema import EvidenceToolResult, ExternalEvidenceItem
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
CITATION_REPLACEMENT = "[removed unverified source claim]"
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
    settings: Settings
    evidence_toolset: ExternalEvidenceToolset | None = None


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
            evidence_output = await self._run_evidence_step(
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
                    "external_evidence": evidence_output,
                    "allowed_sources": evidence_output["sources"],
                    "required_evidence_status": evidence_output["evidence_status"],
                },
            )
            evidence_items = _evidence_items_from_output(evidence_output)
            synthesis_output = _normalize_discovery_output(
                synthesis_output,
                prompt=prompt,
                creativity_level=creativity_level,
                evidence_status=evidence_output["evidence_status"],
                evidence_items=evidence_items,
            )
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=5,
                agent_name="critic",
                prompt_name="critic",
                model=self.context.llm.models.critic,
                user_payload=synthesis_output,
            )
            final_output = _apply_critic_reviews(
                synthesis_output,
                critic_output,
                evidence_items=evidence_items,
            )
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=6,
                agent_name="safety",
                prompt_name="safety",
                model=self.context.llm.models.safety,
                user_payload=final_output,
            )
            final_output["safety_review"] = _sanitize_unapproved_source_claims(
                safety_output,
                evidence_items=evidence_items,
            )
            final_output["evidence_status"] = evidence_output["evidence_status"]
            final_output["sources_used"] = evidence_output["sources"]
            final_output["tool_warnings"] = evidence_output["tool_warnings"]
            final_output.setdefault("overall_limitations", []).append(
                _evidence_limitation_for_status(evidence_output["evidence_status"])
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

    async def _run_evidence_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        prompt: str,
        planner_output: dict[str, Any],
    ) -> dict[str, Any]:
        if self.context.settings.enable_real_evidence_tools:
            return await self._run_real_evidence_step(
                agent_run,
                ordinal=ordinal,
                prompt=prompt,
                planner_output=planner_output,
            )
        return await self._run_stub_evidence_step(
            agent_run,
            ordinal=ordinal,
            prompt=prompt,
            planner_output=planner_output,
        )

    async def _run_real_evidence_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        prompt: str,
        planner_output: dict[str, Any],
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        step = AgentStep(
            agent_run_id=agent_run.id,
            ordinal=ordinal,
            agent_name="external_evidence",
            input_json={"prompt": prompt, "planner_output": planner_output},
            status=StepStatus.RUNNING,
            started_at=now,
        )
        self.context.db.add(step)
        await self.context.db.flush()
        if self.context.evidence_toolset is None:
            step.status = StepStatus.FAILED
            step.error = "Real evidence tools are enabled but no evidence toolset is configured"
            step.finished_at = datetime.now(UTC)
            raise RuntimeError(step.error)

        query = _evidence_query(prompt, planner_output)
        results = await self.context.evidence_toolset.search_all(query)
        if all_tools_failed(results):
            step.status = StepStatus.FAILED
            step.error = "All external evidence tools failed"
            step.output_json = _evidence_output(
                results,
                evidence_status="external_evidence_tools_failed",
                total_source_cap=self.context.settings.external_evidence_total_source_cap,
            )
            step.finished_at = datetime.now(UTC)
            await self._record_tool_calls(step, results)
            raise RuntimeError(step.error)

        output = _evidence_output(
            results,
            evidence_status=evidence_status_for_results(results),
            total_source_cap=self.context.settings.external_evidence_total_source_cap,
        )
        step.output_json = output
        step.status = StepStatus.SUCCEEDED
        step.finished_at = datetime.now(UTC)
        await self._record_tool_calls(step, results)
        return output

    async def _record_tool_calls(self, step: AgentStep, results: list[EvidenceToolResult]) -> None:
        for result in results:
            self.context.db.add(
                ToolCall(
                    agent_step_id=step.id,
                    tool_name=result.tool_name,
                    is_stubbed=False,
                    input_json={"query": result.query, "max_results": result.max_results},
                    output_json=result.to_output_json() if result.succeeded else None,
                    latency_ms=result.latency_ms,
                    estimated_cost=Decimal("0"),
                    error=result.error,
                )
            )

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
            "sources": [],
            "tool_warnings": [
                (
                    "Evidence is stubbed/example evidence. No real literature search was performed. "
                    "Enable real evidence tools to query PubMed, Semantic Scholar, and ClinicalTrials.gov."
                )
            ],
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
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    output.setdefault("research_goal_interpretation", prompt)
    output["creativity_level"] = creativity_level
    output["evidence_status"] = evidence_status
    hypotheses = output.setdefault("generated_hypotheses", [])
    if not isinstance(hypotheses, list):
        output["generated_hypotheses"] = []
    for hypothesis in output["generated_hypotheses"]:
        if isinstance(hypothesis, dict):
            hypothesis.setdefault("critic_review", "Pending critic review.")
            hypothesis.setdefault("hypothesis_basis", "ai_generated_hypothesis")
            hypothesis["source_ids"] = _validated_source_ids(
                hypothesis.get("source_ids"),
                evidence_items=evidence_items,
            )
            if hypothesis["source_ids"] and hypothesis["hypothesis_basis"] != "evidence_grounded":
                hypothesis["hypothesis_basis"] = "evidence_grounded"
            if hypothesis["hypothesis_basis"] == "evidence_grounded" and not hypothesis["source_ids"]:
                hypothesis["hypothesis_basis"] = "ai_generated_hypothesis"
            if hypothesis["hypothesis_basis"] != "evidence_grounded":
                hypothesis["source_ids"] = []
    output.setdefault("overall_limitations", [])
    output.setdefault("suggested_next_steps", [])
    return _sanitize_unapproved_source_claims(output, evidence_items=evidence_items)


def _apply_critic_reviews(
    synthesis: dict[str, Any],
    critic: dict[str, Any],
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    critic = _sanitize_unapproved_source_claims(critic, evidence_items=evidence_items)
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


def _evidence_query(prompt: str, planner_output: dict[str, Any]) -> str:
    queries = planner_output.get("evidence_queries") or planner_output.get("stub_evidence_queries")
    if isinstance(queries, list) and queries:
        normalized_queries = [str(query).strip() for query in queries if str(query).strip()]
        if normalized_queries:
            return " OR ".join(normalized_queries[:3])
    return prompt.strip()


def _evidence_output(
    results: list[EvidenceToolResult],
    *,
    evidence_status: str,
    total_source_cap: int = 12,
) -> dict[str, Any]:
    all_sources = [item.to_dict() for result in results for item in result.items]
    sources = all_sources[:total_source_cap]
    tool_warnings = [
        f"{result.tool_name} failed: {result.error}" for result in results if result.error
    ]
    return {
        "evidence_status": evidence_status,
        "sources": sources,
        "tool_warnings": tool_warnings,
        "source_counts": {
            "total_returned": len(all_sources),
            "total_passed_to_gpt": len(sources),
            **{
                result.source_type: len(result.items)
                for result in results
            },
        },
        "tools": [_tool_summary(result) for result in results],
    }


def _tool_summary(result: EvidenceToolResult) -> dict[str, Any]:
    return {
        "source_type": result.source_type,
        "source_name": result.tool_name,
        "query": result.query,
        "max_results": result.max_results,
        "result_count": len(result.items),
        "error": result.error,
        "latency_ms": result.latency_ms,
    }


def _evidence_items_from_output(output: dict[str, Any]) -> list[ExternalEvidenceItem]:
    items: list[ExternalEvidenceItem] = []
    for item in output.get("sources", []):
        if not isinstance(item, dict):
            continue
        items.append(
            ExternalEvidenceItem(
                source_type=item["source_type"],
                source_name=item.get("source_name") or "",
                title=item.get("title") or "",
                abstract_or_summary=item.get("abstract_or_summary"),
                authors=item.get("authors") or [],
                year_or_date=item.get("year_or_date"),
                url=item.get("url"),
                external_id=item.get("external_id"),
                doi=item.get("doi"),
                journal_or_venue=item.get("journal_or_venue"),
                trial_status=item.get("trial_status"),
                conditions=item.get("conditions") or [],
                interventions=item.get("interventions") or [],
                relevance_reason=item.get("relevance_reason"),
            )
        )
    return items


def _sanitize_unapproved_source_claims(value: Any, *, evidence_items: list[ExternalEvidenceItem]) -> Any:
    allowed_claims = _allowed_source_claims(evidence_items)
    return _remove_citation_like_claims(value, allowed_claims=allowed_claims)


def _allowed_source_claims(evidence_items: list[ExternalEvidenceItem]) -> set[str]:
    allowed: set[str] = set()
    for item in evidence_items:
        for raw_value in [
            item.source_key,
            item.title,
            item.external_id,
            item.doi,
            item.url,
            item.journal_or_venue,
        ]:
            if raw_value:
                allowed.add(_normalize_claim(raw_value))
        if item.source_type == "pubmed" and item.external_id:
            allowed.add(_normalize_claim(f"PMID: {item.external_id}"))
        for author in item.authors:
            allowed.add(_normalize_claim(author))
    return allowed


def _validated_source_ids(value: Any, *, evidence_items: list[ExternalEvidenceItem]) -> list[str]:
    allowed_source_ids = {item.source_key for item in evidence_items}
    if not isinstance(value, list):
        return []
    return [
        source_id
        for source_id in (str(item) for item in value)
        if source_id in allowed_source_ids
    ]


def _remove_disallowed_source_fields(value: Any) -> Any:
    if isinstance(value, dict):
        return {
            key: _remove_disallowed_source_fields(item)
            for key, item in value.items()
            if key.lower() not in DISALLOWED_CITATION_KEYS
        }
    if isinstance(value, list):
        return [_remove_disallowed_source_fields(item) for item in value]
    return value


def _remove_citation_like_claims(value: Any, *, allowed_claims: set[str]) -> Any:
    value = _remove_disallowed_source_fields(value)
    if isinstance(value, dict):
        return {
            key: _remove_citation_like_claims(item, allowed_claims=allowed_claims)
            for key, item in value.items()
        }
    if isinstance(value, list):
        return [
            _remove_citation_like_claims(item, allowed_claims=allowed_claims)
            for item in value
        ]
    if isinstance(value, str):
        cleaned = value
        for pattern in CITATION_LIKE_PATTERNS:
            cleaned = pattern.sub(
                lambda match: match.group(0)
                if _normalize_claim(match.group(0)) in allowed_claims
                else CITATION_REPLACEMENT,
                cleaned,
            )
        return cleaned
    return value


def _normalize_claim(value: str) -> str:
    return value.strip().strip(".,;:()[]{}<>").lower()


def _evidence_limitation_for_status(evidence_status: str) -> str:
    if evidence_status == "real_external_evidence":
        return (
            "Evidence is limited to returned external PubMed, Semantic Scholar, "
            "and ClinicalTrials.gov sources."
        )
    if evidence_status == "partial_external_evidence":
        return "Evidence is partial because at least one external evidence tool failed."
    if evidence_status == "no_external_evidence_found":
        return "No useful external evidence sources were returned; hypotheses are research ideas only."
    return "Evidence is stubbed/example evidence. No real literature search was performed."


def render_discovery_markdown(output: dict[str, Any]) -> str:
    evidence_status = output.get("evidence_status", "unknown")
    lines = [
        "## Discovery Lab Result",
        "",
        f"**Evidence status:** {evidence_status}",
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
                f"- Basis: {hypothesis.get('hypothesis_basis', 'ai_generated_hypothesis')}",
                f"- Source IDs: {', '.join(map(str, hypothesis.get('source_ids', []))) or 'none'}",
                f"- Required data: {', '.join(map(str, hypothesis.get('required_data', [])))}",
                f"- Confounders: {', '.join(map(str, hypothesis.get('confounders', [])))}",
                f"- Next experiment: {hypothesis.get('next_experiment', '')}",
                f"- Critic review: {hypothesis.get('critic_review', '')}",
            ]
        )
    lines.extend(
        [
            "",
            "### Sources Used",
            *_render_sources(output.get("sources_used", [])),
            "",
            "### Tool Warnings",
            *_render_tool_warnings(output.get("tool_warnings", []), evidence_status=evidence_status),
            "",
            "### Overall Limitations",
            *[f"- {item}" for item in output.get("overall_limitations", [])],
            "",
            "### Suggested Next Steps",
            *[f"- {item}" for item in output.get("suggested_next_steps", [])],
        ]
    )
    return "\n".join(lines)


def _render_sources(sources: Any) -> list[str]:
    if not isinstance(sources, list) or not sources:
        return ["- No external sources were used."]
    lines: list[str] = []
    for index, source in enumerate(sources, start=1):
        if not isinstance(source, dict):
            continue
        title = source.get("title") or "Untitled source"
        source_type = source.get("source_type") or "external"
        external_id = source.get("external_id") or "no external id"
        year_or_date = source.get("year_or_date") or "date unavailable"
        url = source.get("url")
        doi = source.get("doi")
        journal = source.get("journal_or_venue")
        details = [f"{source_type}", f"ID: {external_id}", str(year_or_date)]
        source_id = source.get("source_id")
        if source_id:
            details.insert(0, f"source_id: {source_id}")
        if journal:
            details.append(str(journal))
        if doi:
            details.append(f"DOI: {doi}")
        if url:
            details.append(str(url))
        lines.append(f"- {index}. {title} ({'; '.join(details)})")
    return lines or ["- No external sources were used."]


def _render_tool_warnings(warnings: Any, *, evidence_status: str) -> list[str]:
    if isinstance(warnings, list) and warnings:
        return [f"- {warning}" for warning in warnings]
    if evidence_status == "no_external_evidence_found":
        return ["- No tool errors were reported, but no useful external evidence was found."]
    return ["- None."]

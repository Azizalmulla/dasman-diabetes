from __future__ import annotations

import json
import logging
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from typing import Any, TypedDict

from langgraph.graph import END, StateGraph
from sqlalchemy.ext.asyncio import AsyncSession

from dasman.config import Settings
from dasman.datasets.profiler import dataset_profile_for_llm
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
from dasman.llm.provider import (
    LLMConfigurationError,
    LLMFileInput,
    LLMImageInput,
    LLMMessage,
    LLMProviderError,
)
from dasman.llm.registry import LLMRegistry
from dasman.vision.provider import IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE, VisionProvider

CITATION_LIKE_PATTERNS = [
    re.compile(r"\bPMID\s*:?\s*\d+\b", re.IGNORECASE),
    re.compile(r"\bdoi\s*:?\s*10\.\S+\b", re.IGNORECASE),
    re.compile(r"\b10\.\d{4,9}/\S+\b", re.IGNORECASE),
    re.compile(r"(?<!:)\bNCT\d{8}\b", re.IGNORECASE),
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
    "paper_title",
    "url",
}
CLAIM_CONFIDENCE_VALUES = {"low", "medium", "high"}
REASONING_TYPES = {"hypothesis", "mechanism", "cross_domain_link", "study_design", "critique"}
SPECULATIVE_LEVELS = {"low", "medium", "high"}
HYPOTHESIS_TYPES = {"evidence_supported", "evidence_inspired", "speculative_testable"}
EVIDENCE_RELATIONSHIP_VALUES = HYPOTHESIS_TYPES
EVIDENCE_LEDGER_ROLES = {"supports", "contradicts", "contextualizes", "mechanism_signal"}
EVIDENCE_TIERS = {
    "human_evidence",
    "animal_model_evidence",
    "in_vitro_cell_evidence",
    "mechanism_evidence",
    "imaging_dataset_evidence",
    "speculative_testable_hypothesis",
}
SPECIES_CONTEXTS = {"human", "mouse", "rat", "cell", "mixed", "unknown"}
IMAGING_SOURCE_TYPES = {
    "retinal_dataset",
    "oct_dataset",
    "microscopy_dataset",
    "histology_dataset",
    "animal_imaging_dataset",
    "biological_imaging_dataset",
}
CREATIVE_LEAP_TYPES = {
    "mechanism_bridge",
    "population_context",
    "data_modality",
    "temporal_pattern",
    "translational_bridge",
    "other",
}
VALIDATION_STAGES = {
    "mechanism_plausibility",
    "retrospective_signal",
    "prospective_validation",
    "translation",
}
TRANSLATION_STAGES = {
    "cell_or_animal",
    "retrospective_human",
    "prospective_human",
    "implementation",
    "unknown",
}
NOVELTY_LEVELS = {"low", "moderate", "high", "very_high"}
NOVELTY_LEVEL_ORDER = {"low": 1, "moderate": 2, "high": 3, "very_high": 4}
SIMILARITY_TYPES = {"population", "exposure", "outcome", "method", "geography", "mechanism"}
GCC_GAP_STATUSES = {"present", "absent", "unclear"}
TRIAL_OVERLAP_STATUSES = {"none_found", "partial_overlap", "strong_overlap"}
NOVELTY_RECOMMENDATIONS = {"pursue_as_is", "refine_before_pursuing", "likely_not_novel"}
LITERATURE_FOCUS_AREAS = {
    "broad_overview",
    "recent_evidence",
    "contradictions",
    "research_gaps",
    "clinical_trials_landscape",
    "gcc_kuwait_relevance",
}
LITERATURE_GCC_STATUSES = {"relevant", "underrepresented", "unclear"}
STUDY_DESIGN_TYPES = {
    "observational",
    "retrospective cohort",
    "prospective cohort",
    "case-control",
    "cross-sectional",
    "randomized trial",
    "pilot study",
    "mixed-methods",
    "other",
}
REPORT_TYPES = {
    "research_proposal",
    "study_design_report",
    "literature_intelligence_brief",
    "novelty_assessment_report",
    "executive_summary",
    "conference_abstract",
    "internal_research_memo",
}
DATASET_PROFILE_LIMITATION = (
    "Dataset profiling summarizes structure and quality only; it is not proof of statistical "
    "relationships, causality, clinical validity, or patient-specific conclusions."
)
IMAGING_LIMITATION = (
    "Imaging Assistant produces research-support visual observations only. It is not diagnostic, "
    "does not establish a person-specific condition, and does not provide treatment advice."
)
PDF_LIMITATION = (
    "File Intelligence uses direct model file input for explicit document analysis. It may miss "
    "content, figures, tables, formatting details, or page-specific nuance; expert review is required."
)
COMBINED_ATTACHMENT_LIMITATION = (
    "Combined Attachment Intelligence synthesizes explicit attachments in one model call. Documents "
    "and images are model inputs; datasets are represented only by profiles or summaries, never "
    "raw full rows. Findings may be incomplete and require expert review."
)
logger = logging.getLogger("dasman.agents")


@dataclass
class AgentContext:
    db: AsyncSession
    workspace: Workspace
    user: User
    llm: LLMRegistry
    prompts: PromptRegistry
    settings: Settings
    evidence_toolset: ExternalEvidenceToolset | None = None
    vision_provider: VisionProvider | None = None


class DiscoveryGraphState(TypedDict, total=False):
    prompt: str
    creativity_level: str
    router_output: dict[str, Any]
    planner_output: dict[str, Any]
    evidence_output: dict[str, Any]
    evidence_items: list[ExternalEvidenceItem]
    synthesis_output: dict[str, Any]
    critic_output: dict[str, Any]
    final_output: dict[str, Any]
    safety_output: dict[str, Any]


class DiscoveryLabOrchestrator:
    def __init__(self, context: AgentContext) -> None:
        self.context = context

    async def _flush_progress(self) -> None:
        await self.context.db.flush()
        commit = getattr(self.context.db, "commit", None)
        if commit is not None:
            await commit()

    async def run(
        self, agent_run: AgentRun, *, prompt: str, creativity_level: str
    ) -> dict[str, Any]:
        try:
            final_state = await self._build_discovery_graph(agent_run).ainvoke(
                {"prompt": prompt, "creativity_level": creativity_level}
            )
            final_output = final_state["final_output"]
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise

    def _build_discovery_graph(self, agent_run: AgentRun):
        graph = StateGraph(DiscoveryGraphState)
        graph.add_node("planner_router", self._planner_router_node(agent_run))
        graph.add_node("evidence_tools", self._evidence_tools_node(agent_run))
        graph.add_node("synthesis", self._synthesis_node(agent_run))
        graph.add_node("critic", self._critic_node(agent_run))
        graph.add_node("safety", self._safety_node(agent_run))
        graph.add_node("final_response", self._final_response_node(agent_run))
        graph.set_entry_point("planner_router")
        graph.add_edge("planner_router", "evidence_tools")
        graph.add_edge("evidence_tools", "synthesis")
        graph.add_edge("synthesis", "critic")
        graph.add_edge("critic", "safety")
        graph.add_edge("safety", "final_response")
        graph.add_edge("final_response", END)
        return graph.compile()

    def _planner_router_node(self, agent_run: AgentRun):
        async def node(state: DiscoveryGraphState) -> DiscoveryGraphState:
            prompt = state["prompt"]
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
            return {"router_output": router_output, "planner_output": planner_output}

        return node

    def _evidence_tools_node(self, agent_run: AgentRun):
        async def node(state: DiscoveryGraphState) -> DiscoveryGraphState:
            evidence_output = await self._run_evidence_step(
                agent_run,
                ordinal=3,
                prompt=state["prompt"],
                planner_output=state["planner_output"],
            )
            return {
                "evidence_output": evidence_output,
                "evidence_items": _evidence_items_from_output(evidence_output),
            }

        return node

    def _synthesis_node(self, agent_run: AgentRun):
        async def node(state: DiscoveryGraphState) -> DiscoveryGraphState:
            evidence_output = state["evidence_output"]
            synthesis_output = await self._run_llm_step(
                agent_run,
                ordinal=4,
                agent_name="synthesis",
                prompt_name="discovery_synthesis",
                model=self.context.llm.models.main,
                user_payload={
                    "prompt": state["prompt"],
                    "creativity_level": state["creativity_level"],
                    "planner_output": state["planner_output"],
                    "external_evidence": evidence_output,
                    "allowed_sources": evidence_output["sources"],
                    "required_evidence_status": evidence_output["evidence_status"],
                },
            )
            return {
                "synthesis_output": _normalize_discovery_output(
                    synthesis_output,
                    prompt=state["prompt"],
                    creativity_level=state["creativity_level"],
                    evidence_status=evidence_output["evidence_status"],
                    evidence_items=state["evidence_items"],
                )
            }

        return node

    def _critic_node(self, agent_run: AgentRun):
        async def node(state: DiscoveryGraphState) -> DiscoveryGraphState:
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=5,
                agent_name="critic",
                prompt_name="critic",
                model=self.context.llm.models.critic,
                user_payload=state["synthesis_output"],
            )
            return {
                "critic_output": critic_output,
                "final_output": _apply_critic_reviews(
                    state["synthesis_output"],
                    critic_output,
                    evidence_items=state["evidence_items"],
                ),
            }

        return node

    def _safety_node(self, agent_run: AgentRun):
        async def node(state: DiscoveryGraphState) -> DiscoveryGraphState:
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=6,
                agent_name="safety",
                prompt_name="safety",
                model=self.context.llm.models.safety,
                user_payload=state["final_output"],
            )
            final_output = state["final_output"]
            evidence_output = state["evidence_output"]
            final_output["safety_review"] = _sanitize_unapproved_source_claims(
                safety_output,
                evidence_items=state["evidence_items"],
            )
            final_output["evidence_status"] = evidence_output["evidence_status"]
            final_output["sources_used"] = evidence_output["sources"]
            final_output["tool_warnings"] = evidence_output["tool_warnings"]
            final_output.setdefault("overall_limitations", []).append(
                _evidence_limitation_for_status(evidence_output["evidence_status"])
            )
            return {"safety_output": safety_output, "final_output": final_output}

        return node

    def _final_response_node(self, agent_run: AgentRun):
        async def node(state: DiscoveryGraphState) -> DiscoveryGraphState:
            await self._record_final_step(agent_run, state["final_output"])
            return {"final_output": state["final_output"]}

        return node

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
        await self._flush_progress()

        try:
            payload_json = _payload_json_for_llm(
                user_payload,
                max_chars=self.context.settings.max_llm_payload_chars,
            )
            completion = await self.context.llm.provider.complete(
                model=model,
                messages=[
                    LLMMessage(role="system", content=prompt_template.template),
                    LLMMessage(role="user", content=payload_json),
                ],
                response_format="json",
                temperature=0.4,
                model_role=_model_role_for_agent(agent_name),
            )
            output = _loads_json_object(completion.content)
        except Exception:
            logger.exception(
                "llm_step_failed",
                extra={
                    "agent_run_id": str(agent_run.id),
                    "agent_name": agent_name,
                    "prompt_name": prompt_template.name,
                },
            )
            step.status = StepStatus.FAILED
            step.error = "LLM step failed. Review server logs for technical details."
            step.finished_at = datetime.now(UTC)
            await self._flush_progress()
            raise

        step.output_json = output
        step.status = StepStatus.SUCCEEDED
        step.finished_at = datetime.now(UTC)
        agent_run.input_tokens += completion.input_tokens
        agent_run.output_tokens += completion.output_tokens
        # Estimated cost remains 0 until a model pricing table is introduced.
        agent_run.model_used = completion.model
        await self._flush_progress()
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
        await self._flush_progress()
        if self.context.evidence_toolset is None:
            step.status = StepStatus.FAILED
            step.error = "Real evidence tools are enabled but no evidence toolset is configured"
            step.finished_at = datetime.now(UTC)
            await self._flush_progress()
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
            await self._flush_progress()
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
        await self._flush_progress()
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
        await self._flush_progress()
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
        await self._flush_progress()
        return output

    async def _record_final_step(
        self,
        agent_run: AgentRun,
        final_output: dict[str, Any],
        *,
        ordinal: int = 7,
    ) -> None:
        now = datetime.now(UTC)
        self.context.db.add(
            AgentStep(
                agent_run_id=agent_run.id,
                ordinal=ordinal,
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
        await self._flush_progress()


class NoveltyRadarOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self, agent_run: AgentRun, *, prompt: str, strictness_level: str
    ) -> dict[str, Any]:
        try:
            planner_output = await self._run_llm_step(
                agent_run,
                ordinal=1,
                agent_name="novelty_planner",
                prompt_name="novelty_planner",
                model=self.context.llm.models.router_planner,
                user_payload={"idea": prompt, "strictness_level": strictness_level},
            )
            evidence_output = await self._run_evidence_step(
                agent_run,
                ordinal=2,
                prompt=prompt,
                planner_output=planner_output,
            )
            evidence_items = _evidence_items_from_output(evidence_output)
            synthesis_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="novelty_synthesis",
                prompt_name="novelty_synthesis",
                model=self.context.llm.models.main,
                user_payload={
                    "idea": prompt,
                    "strictness_level": strictness_level,
                    "planner_output": planner_output,
                    "external_evidence": evidence_output,
                    "allowed_sources": evidence_output["sources"],
                    "required_evidence_status": evidence_output["evidence_status"],
                },
            )
            synthesis_output = _normalize_novelty_output(
                synthesis_output,
                idea=prompt,
                planner_output=planner_output,
                strictness_level=strictness_level,
                evidence_status=evidence_output["evidence_status"],
                evidence_items=evidence_items,
            )
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=4,
                agent_name="novelty_critic",
                prompt_name="novelty_critic",
                model=self.context.llm.models.critic,
                user_payload=synthesis_output,
            )
            final_output = _apply_novelty_critic(
                synthesis_output,
                critic_output,
                evidence_items=evidence_items,
            )
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=5,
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
            await self._record_final_step(agent_run, final_output, ordinal=6)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise


class LiteratureIntelligenceOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self,
        agent_run: AgentRun,
        *,
        prompt: str,
        focus_area: str,
    ) -> dict[str, Any]:
        try:
            planner_output = await self._run_llm_step(
                agent_run,
                ordinal=1,
                agent_name="literature_planner",
                prompt_name="literature_planner",
                model=self.context.llm.models.router_planner,
                user_payload={"research_question": prompt, "focus_area": focus_area},
            )
            evidence_output = await self._run_evidence_step(
                agent_run,
                ordinal=2,
                prompt=prompt,
                planner_output=planner_output,
            )
            evidence_items = _evidence_items_from_output(evidence_output)
            synthesis_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="literature_synthesis",
                prompt_name="literature_synthesis",
                model=self.context.llm.models.main,
                user_payload={
                    "research_question": prompt,
                    "focus_area": focus_area,
                    "planner_output": planner_output,
                    "external_evidence": evidence_output,
                    "allowed_sources": evidence_output["sources"],
                    "required_evidence_status": evidence_output["evidence_status"],
                },
            )
            synthesis_output = _normalize_literature_output(
                synthesis_output,
                question=prompt,
                planner_output=planner_output,
                focus_area=focus_area,
                evidence_status=evidence_output["evidence_status"],
                evidence_items=evidence_items,
            )
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=4,
                agent_name="literature_critic",
                prompt_name="literature_critic",
                model=self.context.llm.models.critic,
                user_payload=synthesis_output,
            )
            final_output = _apply_literature_critic(
                synthesis_output,
                critic_output,
                evidence_items=evidence_items,
            )
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=5,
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
            await self._record_final_step(agent_run, final_output, ordinal=6)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise


class ExperimentDesignerOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self,
        agent_run: AgentRun,
        *,
        prompt: str,
        design_preference: str,
        creativity_level: str,
    ) -> dict[str, Any]:
        try:
            planner_output = await self._run_llm_step(
                agent_run,
                ordinal=1,
                agent_name="experiment_planner",
                prompt_name="experiment_planner",
                model=self.context.llm.models.router_planner,
                user_payload={
                    "idea": prompt,
                    "design_preference": design_preference,
                    "creativity_level": creativity_level,
                },
            )
            evidence_output = await self._run_evidence_step(
                agent_run,
                ordinal=2,
                prompt=prompt,
                planner_output=planner_output,
            )
            evidence_items = _evidence_items_from_output(evidence_output)
            synthesis_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="experiment_synthesis",
                prompt_name="experiment_synthesis",
                model=self.context.llm.models.main,
                user_payload={
                    "idea": prompt,
                    "design_preference": design_preference,
                    "creativity_level": creativity_level,
                    "planner_output": planner_output,
                    "external_evidence": evidence_output,
                    "allowed_sources": evidence_output["sources"],
                    "required_evidence_status": evidence_output["evidence_status"],
                },
            )
            synthesis_output = _normalize_experiment_output(
                synthesis_output,
                idea=prompt,
                planner_output=planner_output,
                design_preference=design_preference,
                creativity_level=creativity_level,
                evidence_status=evidence_output["evidence_status"],
                evidence_items=evidence_items,
            )
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=4,
                agent_name="experiment_critic",
                prompt_name="experiment_critic",
                model=self.context.llm.models.critic,
                user_payload=synthesis_output,
            )
            final_output = _apply_experiment_critic(
                synthesis_output,
                critic_output,
                evidence_items=evidence_items,
            )
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=5,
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
            await self._record_final_step(agent_run, final_output, ordinal=6)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise


class ReportBuilderOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self,
        agent_run: AgentRun,
        *,
        source_content: str,
        report_type: str,
    ) -> dict[str, Any]:
        try:
            planner_output = await self._run_llm_step(
                agent_run,
                ordinal=1,
                agent_name="report_planner",
                prompt_name="report_planner",
                model=self.context.llm.models.router_planner,
                user_payload={"content": source_content, "requested_report_type": report_type},
            )
            evidence_output = (
                await self._run_evidence_step(
                    agent_run,
                    ordinal=2,
                    prompt=source_content,
                    planner_output=planner_output,
                )
                if planner_output.get("needs_evidence_lookup", True) is not False
                else await self._run_evidence_not_requested_step(agent_run, ordinal=2)
            )
            evidence_items = _evidence_items_from_output(evidence_output)
            synthesis_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="report_synthesis",
                prompt_name="report_synthesis",
                model=self.context.llm.models.main,
                user_payload={
                    "content": source_content,
                    "requested_report_type": report_type,
                    "planner_output": planner_output,
                    "external_evidence": evidence_output,
                    "allowed_sources": evidence_output["sources"],
                    "required_evidence_status": evidence_output["evidence_status"],
                },
            )
            synthesis_output = _normalize_report_output(
                synthesis_output,
                source_content=source_content,
                planner_output=planner_output,
                report_type=report_type,
                evidence_status=evidence_output["evidence_status"],
                evidence_items=evidence_items,
            )
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=4,
                agent_name="report_critic",
                prompt_name="report_critic",
                model=self.context.llm.models.critic,
                user_payload=synthesis_output,
            )
            final_output = _apply_report_critic(
                synthesis_output,
                critic_output,
                evidence_items=evidence_items,
            )
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=5,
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
            final_output["references_or_sources_used"] = evidence_output["sources"]
            final_output["tool_warnings"] = evidence_output["tool_warnings"]
            final_output.setdefault("overall_limitations", []).append(
                _evidence_limitation_for_status(evidence_output["evidence_status"])
            )
            await self._record_final_step(agent_run, final_output, ordinal=6)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise

    async def _run_evidence_not_requested_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
    ) -> dict[str, Any]:
        now = datetime.now(UTC)
        output = {
            "source": "not_requested",
            "is_stubbed": False,
            "evidence_status": "no_external_evidence_found",
            "sources": [],
            "tool_warnings": ["External evidence lookup was not requested for this report draft."],
            "items": [],
        }
        self.context.db.add(
            AgentStep(
                agent_run_id=agent_run.id,
                ordinal=ordinal,
                agent_name="evidence_not_requested",
                input_json={"reason": "planner reported no evidence lookup needed"},
                output_json=output,
                status=StepStatus.SUCCEEDED,
                started_at=now,
                finished_at=now,
            )
        )
        await self._flush_progress()
        return output


class DatasetExplorerOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self,
        agent_run: AgentRun,
        *,
        dataset_profile: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            profile_for_llm = dataset_profile_for_llm(dataset_profile)
            await self._record_dataset_profile_step(
                agent_run,
                ordinal=1,
                profile_for_llm=profile_for_llm,
            )
            synthesis_output = await self._run_llm_step(
                agent_run,
                ordinal=2,
                agent_name="dataset_synthesis",
                prompt_name="dataset_synthesis",
                model=self.context.llm.models.main,
                user_payload={
                    "dataset_profile": profile_for_llm,
                    "raw_rows_included": False,
                    "required_limits": [
                        "profile-only interpretation",
                        "no causal claims",
                        "no patient-specific conclusions",
                        "no statistical relationship claims unless analysis was run",
                    ],
                },
            )
            synthesis_output = _normalize_dataset_output(
                synthesis_output,
                dataset_profile=profile_for_llm,
            )
            critic_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="dataset_critic",
                prompt_name="dataset_critic",
                model=self.context.llm.models.critic,
                user_payload=synthesis_output,
            )
            final_output = _apply_dataset_critic(synthesis_output, critic_output)
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=4,
                agent_name="safety",
                prompt_name="safety",
                model=self.context.llm.models.safety,
                user_payload=final_output,
            )
            final_output["safety_review"] = _sanitize_unapproved_source_claims(
                safety_output,
                evidence_items=[],
            )
            await self._record_final_step(agent_run, final_output, ordinal=5)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise

    async def _record_dataset_profile_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        profile_for_llm: dict[str, Any],
    ) -> None:
        now = datetime.now(UTC)
        self.context.db.add(
            AgentStep(
                agent_run_id=agent_run.id,
                ordinal=ordinal,
                agent_name="dataset_profile",
                input_json={"profile_only": True, "raw_rows_included": False},
                output_json=profile_for_llm,
                status=StepStatus.SUCCEEDED,
                started_at=now,
                finished_at=now,
            )
        )
        await self._flush_progress()


class ImagingAssistantOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self,
        agent_run: AgentRun,
        *,
        image_payload: dict[str, Any] | list[dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            image_payloads = image_payload if isinstance(image_payload, list) else [image_payload]
            await self._record_image_context_step(
                agent_run, image_payloads=image_payloads, ordinal=1
            )
            if self.context.vision_provider is None:
                raise RuntimeError("No vision provider is configured")
            prompt_template = self.context.prompts.get("imaging_analysis")
            vision_output = await self._run_vision_step(
                agent_run,
                ordinal=2,
                prompt_template=prompt_template,
                image_payloads=image_payloads,
            )
            final_output = _normalize_imaging_output(
                vision_output,
                image_payloads=image_payloads,
            )
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="safety",
                prompt_name="safety",
                model=self.context.llm.models.safety,
                user_payload=final_output,
            )
            final_output["safety_review"] = _sanitize_unapproved_source_claims(
                safety_output,
                evidence_items=[],
            )
            await self._record_final_step(agent_run, final_output, ordinal=4)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise

    async def _record_image_context_step(
        self,
        agent_run: AgentRun,
        *,
        image_payloads: list[dict[str, Any]],
        ordinal: int,
    ) -> None:
        now = datetime.now(UTC)
        image_metadata = [
            {
                "image_id": image_payload.get("image_id"),
                "file_id": image_payload.get("file_id"),
                "mime": image_payload.get("mime"),
                "metadata": image_payload.get("metadata", {}),
                "raw_image_bytes_included": False,
            }
            for image_payload in image_payloads
        ]
        self.context.db.add(
            AgentStep(
                agent_run_id=agent_run.id,
                ordinal=ordinal,
                agent_name="image_context",
                input_json={"image_ids": [item["image_id"] for item in image_metadata]},
                output_json={"images": image_metadata},
                status=StepStatus.SUCCEEDED,
                started_at=now,
                finished_at=now,
            )
        )
        await self._flush_progress()

    async def _run_vision_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        prompt_template: PromptTemplate,
        image_payloads: list[dict[str, Any]],
    ) -> dict[str, Any]:
        started_at = datetime.now(UTC)
        step = AgentStep(
            agent_run_id=agent_run.id,
            ordinal=ordinal,
            agent_name="vision_analysis",
            input_json={
                "image_ids": [image_payload.get("image_id") for image_payload in image_payloads],
                "mime_types": [image_payload.get("mime") for image_payload in image_payloads],
                "prompt_name": prompt_template.name,
                "raw_image_bytes_in_step_input": False,
            },
            status=StepStatus.RUNNING,
            prompt_name=prompt_template.name,
            prompt_version=prompt_template.version,
            started_at=started_at,
        )
        self.context.db.add(step)
        await self._flush_progress()
        try:
            completion = await self.context.vision_provider.analyze_images(
                model=self.context.settings.openai_model_vision,
                images=[
                    (image_payload["local_path"], image_payload["mime"])
                    for image_payload in image_payloads
                ],
                prompt=prompt_template.template,
            )
            output = _loads_json_object(completion.content)
        except LLMConfigurationError:
            logger.exception(
                "vision_step_failed",
                extra={
                    "agent_run_id": str(agent_run.id),
                    "image_ids": [image_payload.get("image_id") for image_payload in image_payloads],
                },
            )
            step.status = StepStatus.FAILED
            step.error = IMAGE_ANALYSIS_NOT_CONFIGURED_MESSAGE
            step.finished_at = datetime.now(UTC)
            await self._flush_progress()
            raise
        except Exception:
            logger.exception(
                "vision_step_failed",
                extra={
                    "agent_run_id": str(agent_run.id),
                    "image_ids": [image_payload.get("image_id") for image_payload in image_payloads],
                },
            )
            step.status = StepStatus.FAILED
            step.error = "Vision analysis could not be completed. Review provider configuration."
            step.finished_at = datetime.now(UTC)
            await self._flush_progress()
            raise
        step.output_json = output
        step.status = StepStatus.SUCCEEDED
        step.finished_at = datetime.now(UTC)
        agent_run.input_tokens += completion.input_tokens
        agent_run.output_tokens += completion.output_tokens
        agent_run.model_used = completion.model
        await self._flush_progress()
        return output


class PDFIntelligenceOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self,
        agent_run: AgentRun,
        *,
        prompt: str,
        pdf_payloads: list[dict[str, Any]],
    ) -> dict[str, Any]:
        try:
            await self._record_pdf_context_step(agent_run, pdf_payloads=pdf_payloads, ordinal=1)
            pdf_output = await self._run_pdf_step(
                agent_run,
                ordinal=2,
                prompt=prompt,
                pdf_payloads=pdf_payloads,
            )
            final_output = _normalize_pdf_output(pdf_output, pdf_payloads=pdf_payloads)
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="safety",
                prompt_name="safety",
                model=self.context.llm.models.safety,
                user_payload=final_output,
            )
            final_output["safety_review"] = _sanitize_unapproved_source_claims(
                safety_output,
                evidence_items=[],
            )
            await self._record_final_step(agent_run, final_output, ordinal=4)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise

    async def _record_pdf_context_step(
        self,
        agent_run: AgentRun,
        *,
        pdf_payloads: list[dict[str, Any]],
        ordinal: int,
    ) -> None:
        now = datetime.now(UTC)
        self.context.db.add(
            AgentStep(
                agent_run_id=agent_run.id,
                ordinal=ordinal,
                agent_name="pdf_context",
                input_json={"file_ids": [pdf.get("file_id") for pdf in pdf_payloads]},
                output_json={
                    "files": [
                        {
                            "file_id": pdf.get("file_id"),
                            "filename": pdf.get("filename"),
                            "mime": pdf.get("mime"),
                            "size_bytes": pdf.get("size_bytes"),
                            "raw_file_contents_included": False,
                        }
                        for pdf in pdf_payloads
                    ]
                },
                status=StepStatus.SUCCEEDED,
                started_at=now,
                finished_at=now,
            )
        )
        await self._flush_progress()

    async def _run_pdf_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        prompt: str,
        pdf_payloads: list[dict[str, Any]],
    ) -> dict[str, Any]:
        prompt_template = self.context.prompts.get("pdf_intelligence")
        started_at = datetime.now(UTC)
        step = AgentStep(
            agent_run_id=agent_run.id,
            ordinal=ordinal,
            agent_name="pdf_intelligence",
            input_json={
                "prompt": prompt,
                "files": [
                    {
                        "file_id": pdf.get("file_id"),
                        "filename": pdf.get("filename"),
                        "mime": pdf.get("mime"),
                        "size_bytes": pdf.get("size_bytes"),
                    }
                    for pdf in pdf_payloads
                ],
                "raw_file_contents_in_step_input": False,
            },
            status=StepStatus.RUNNING,
            prompt_name=prompt_template.name,
            prompt_version=prompt_template.version,
            started_at=started_at,
        )
        self.context.db.add(step)
        await self._flush_progress()
        try:
            completion = await self.context.llm.provider.complete_with_files(
                model=self.context.llm.models.main,
                system_prompt=prompt_template.template,
                user_prompt=json.dumps(
                    {
                        "prompt": prompt,
                        "filenames": [pdf.get("filename") for pdf in pdf_payloads],
                    }
                ),
                files=[
                    LLMFileInput(
                        path=pdf["local_path"],
                        filename=str(pdf.get("filename") or "document.pdf"),
                        mime=str(pdf.get("mime") or "application/pdf"),
                    )
                    for pdf in pdf_payloads
                ],
                response_format="json",
            )
            output = _loads_json_object(completion.content)
        except Exception:
            logger.exception(
                "pdf_intelligence_step_failed",
                extra={"agent_run_id": str(agent_run.id)},
            )
            step.status = StepStatus.FAILED
            step.error = "File analysis could not be completed. Review provider configuration."
            step.finished_at = datetime.now(UTC)
            await self._flush_progress()
            raise
        step.output_json = output
        step.status = StepStatus.SUCCEEDED
        step.finished_at = datetime.now(UTC)
        agent_run.input_tokens += completion.input_tokens
        agent_run.output_tokens += completion.output_tokens
        agent_run.model_used = completion.model
        await self._flush_progress()
        return output


class CombinedAttachmentIntelligenceOrchestrator(DiscoveryLabOrchestrator):
    async def run(
        self,
        agent_run: AgentRun,
        *,
        prompt: str,
        attachment_payload: dict[str, Any],
    ) -> dict[str, Any]:
        try:
            await self._record_attachment_context_step(
                agent_run, attachment_payload=attachment_payload, ordinal=1
            )
            combined_output = await self._run_combined_step(
                agent_run,
                ordinal=2,
                prompt=prompt,
                attachment_payload=attachment_payload,
            )
            final_output = _normalize_combined_attachment_output(
                combined_output,
                attachment_payload=attachment_payload,
            )
            safety_output = await self._run_llm_step(
                agent_run,
                ordinal=3,
                agent_name="safety",
                prompt_name="safety",
                model=self.context.llm.models.safety,
                user_payload=final_output,
            )
            final_output["safety_review"] = _sanitize_unapproved_source_claims(
                safety_output,
                evidence_items=[],
            )
            await self._record_final_step(agent_run, final_output, ordinal=4)
            agent_run.status = RunStatus.SUCCEEDED
            agent_run.finished_at = datetime.now(UTC)
            return final_output
        except Exception as exc:
            agent_run.status = RunStatus.FAILED
            agent_run.error = str(exc)
            agent_run.finished_at = datetime.now(UTC)
            raise

    async def _record_attachment_context_step(
        self,
        agent_run: AgentRun,
        *,
        attachment_payload: dict[str, Any],
        ordinal: int,
    ) -> None:
        now = datetime.now(UTC)
        self.context.db.add(
            AgentStep(
                agent_run_id=agent_run.id,
                ordinal=ordinal,
                agent_name="combined_attachment_context",
                input_json=_combined_attachment_metadata(attachment_payload),
                output_json={
                    **_combined_attachment_metadata(attachment_payload),
                    "raw_dataset_rows_included": False,
                    "raw_file_contents_logged": False,
                },
                status=StepStatus.SUCCEEDED,
                started_at=now,
                finished_at=now,
            )
        )
        await self._flush_progress()

    async def _run_combined_step(
        self,
        agent_run: AgentRun,
        *,
        ordinal: int,
        prompt: str,
        attachment_payload: dict[str, Any],
    ) -> dict[str, Any]:
        prompt_template = self.context.prompts.get("combined_attachment_intelligence")
        started_at = datetime.now(UTC)
        step = AgentStep(
            agent_run_id=agent_run.id,
            ordinal=ordinal,
            agent_name="combined_attachment_intelligence",
            input_json={
                "prompt": prompt,
                **_combined_attachment_metadata(attachment_payload),
                "raw_dataset_rows_in_step_input": False,
                "raw_file_contents_in_step_input": False,
            },
            status=StepStatus.RUNNING,
            prompt_name=prompt_template.name,
            prompt_version=prompt_template.version,
            started_at=started_at,
        )
        self.context.db.add(step)
        await self._flush_progress()
        try:
            completion = await self.context.llm.provider.complete_with_attachments(
                model=self.context.llm.models.main,
                system_prompt=prompt_template.template,
                user_prompt=json.dumps(
                    {
                        "prompt": prompt,
                        "attachment_metadata": _combined_attachment_metadata(attachment_payload),
                        "dataset_profiles": attachment_payload.get("datasets", []),
                        "dataset_raw_rows_included": False,
                    },
                    default=str,
                ),
                files=[
                    LLMFileInput(
                        path=pdf["local_path"],
                        filename=str(pdf.get("filename") or "document.pdf"),
                        mime=str(pdf.get("mime") or "application/pdf"),
                    )
                    for pdf in attachment_payload.get("pdfs", [])
                ],
                images=[
                    LLMImageInput(
                        path=image["local_path"],
                        mime=str(image.get("mime") or "image/png"),
                        filename=str(image.get("metadata", {}).get("filename") or "image"),
                    )
                    for image in attachment_payload.get("images", [])
                ],
                response_format="json",
            )
            output = _loads_json_object(completion.content)
        except Exception:
            logger.exception(
                "combined_attachment_intelligence_step_failed",
                extra={"agent_run_id": str(agent_run.id)},
            )
            step.status = StepStatus.FAILED
            step.error = (
                "Combined attachment analysis could not be completed. Review provider "
                "configuration and attachment inputs."
            )
            step.finished_at = datetime.now(UTC)
            await self._flush_progress()
            raise
        step.output_json = output
        step.status = StepStatus.SUCCEEDED
        step.finished_at = datetime.now(UTC)
        agent_run.input_tokens += completion.input_tokens
        agent_run.output_tokens += completion.output_tokens
        agent_run.model_used = completion.model
        await self._flush_progress()
        return output


def _loads_json_object(content: str) -> dict[str, Any]:
    try:
        parsed = json.loads(content)
    except json.JSONDecodeError as exc:
        raise LLMProviderError("LLM did not return valid JSON") from exc
    if not isinstance(parsed, dict):
        raise LLMProviderError("LLM JSON response must be an object")
    return parsed


def _payload_json_for_llm(payload: dict[str, Any], *, max_chars: int) -> str:
    payload_json = json.dumps(payload, default=str)
    if len(payload_json) > max_chars:
        raise LLMProviderError(f"LLM payload exceeds configured limit of {max_chars} characters")
    return payload_json


def _model_role_for_agent(agent_name: str) -> str:
    if agent_name in {"router", "planner"}:
        return "router"
    if agent_name == "critic":
        return "critic"
    if agent_name == "safety":
        return "safety"
    return "main"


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
    output.pop("sources_used", None)
    output["evidence_backed_claims"] = _normalize_evidence_backed_claims(
        output.get("evidence_backed_claims"),
        evidence_items=evidence_items,
    )
    output["evidence_ledger"] = _normalize_evidence_ledger(
        output.get("evidence_ledger"),
        evidence_items=evidence_items,
    )
    output["mechanism_map"] = _normalize_mechanism_map(
        output.get("mechanism_map"),
        evidence_items=evidence_items,
    )
    output["mechanistic_leaps"] = _normalize_mechanistic_leaps(
        output.get("mechanistic_leaps"),
        evidence_items=evidence_items,
        creativity_level=creativity_level,
    )
    output["cross_domain_connections"] = _normalize_cross_domain_connections(
        output.get("cross_domain_connections")
    )
    output["ai_generated_reasoning"] = _normalize_ai_generated_reasoning(
        output.get("ai_generated_reasoning"),
        creativity_level=creativity_level,
    )
    output["generated_hypotheses"] = _normalize_hypotheses(
        output.get("generated_hypotheses"),
        evidence_items=evidence_items,
        reasoning_ids=_reasoning_ids(output["ai_generated_reasoning"]),
    )
    output["unsupported_or_missing_evidence"] = _normalize_missing_evidence(
        output.get("unsupported_or_missing_evidence")
    )
    output["speculative_testable_hypotheses"] = _normalize_speculative_testable_hypotheses(
        output.get("speculative_testable_hypotheses"),
        evidence_items=evidence_items,
        creativity_level=creativity_level,
    )
    output["negative_space_gaps"] = _normalize_negative_space_gaps(
        output.get("negative_space_gaps")
    )
    output["validation_ladder"] = _normalize_validation_ladder(output.get("validation_ladder"))
    output["falsification_tests"] = _normalize_falsification_tests(
        output.get("falsification_tests")
    )
    output["translation_path"] = _normalize_translation_path(output.get("translation_path"))
    output["gcc_kuwait_opportunity"] = _normalize_gcc_kuwait_opportunity_discovery(
        output.get("gcc_kuwait_opportunity")
    )
    output["research_program"] = _normalize_research_program(
        output.get("research_program"),
        hypotheses=output["generated_hypotheses"],
        creativity_level=creativity_level,
    )
    output["discovery_execution_brief"] = _normalize_discovery_execution_brief(
        output.get("discovery_execution_brief"),
        output=output,
        evidence_items=evidence_items,
    )
    output.update(
        {
            key: output["discovery_execution_brief"].get(key)
            for key in (
                "research_thesis",
                "brief_type",
                "key_takeaway",
                "dasman_gcc_relevance",
                "evidence_map",
                "primary_hypothesis",
                "secondary_hypothesis",
                "intervention_or_modification_hypothesis",
                "mechanistic_model",
                "operational_study_design",
                "ai_data_science_plan",
                "scientific_rigor_panel",
                "clinical_translation_pathway",
                "execution_roadmap",
                "dasman_feasibility",
                "adaptive_sections",
                "limitations",
                "exportable_outputs",
            )
            if output["discovery_execution_brief"].get(key) not in (None, "", [], {})
        }
    )
    output.setdefault("overall_limitations", [])
    output.setdefault("suggested_next_steps", [])
    return _sanitize_unapproved_source_claims(output, evidence_items=evidence_items)


def _normalize_evidence_backed_claims(
    claims: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> list[dict[str, Any]]:
    if not isinstance(claims, list):
        return []
    normalized: list[dict[str, Any]] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        source_ids = _validated_source_ids(claim.get("source_ids"), evidence_items=evidence_items)
        if not source_ids:
            continue
        normalized.append(
            {
                "claim": str(claim.get("claim") or "").strip(),
                "source_ids": source_ids,
                "confidence": _allowed_value(
                    claim.get("confidence"),
                    allowed=CLAIM_CONFIDENCE_VALUES,
                    fallback="low",
                ),
                "relevance_to_hypothesis": str(claim.get("relevance_to_hypothesis") or "").strip(),
            }
        )
    return [claim for claim in normalized if claim["claim"]]


def _normalize_ai_generated_reasoning(
    reasoning_items: Any,
    *,
    creativity_level: str,
) -> list[dict[str, Any]]:
    if not isinstance(reasoning_items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for index, item in enumerate(reasoning_items, start=1):
        if not isinstance(item, dict):
            continue
        idea = str(item.get("idea") or "").strip()
        if not idea:
            continue
        speculative_level = _allowed_value(
            item.get("speculative_level"),
            allowed=SPECULATIVE_LEVELS,
            fallback="medium",
        )
        normalized.append(
            {
                "id": str(item.get("id") or f"reasoning_{index}"),
                "idea": idea,
                "reasoning_type": _allowed_value(
                    item.get("reasoning_type"),
                    allowed=REASONING_TYPES,
                    fallback="hypothesis",
                ),
                "speculative_level": _bounded_speculative_level(
                    speculative_level,
                    creativity_level=creativity_level,
                ),
                "why_it_is_plausible": str(item.get("why_it_is_plausible") or "").strip(),
                "what_would_validate_it": str(item.get("what_would_validate_it") or "").strip(),
            }
        )
    return normalized


def _normalize_hypotheses(
    hypotheses: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
    reasoning_ids: set[str],
) -> list[dict[str, Any]]:
    if not isinstance(hypotheses, list):
        return []
    normalized: list[dict[str, Any]] = []
    for hypothesis in hypotheses:
        if not isinstance(hypothesis, dict):
            continue
        supporting_source_ids = _validated_source_ids(
            hypothesis.get("supporting_source_ids", hypothesis.get("source_ids")),
            evidence_items=evidence_items,
        )
        ai_reasoning_ids = _validated_string_ids(
            hypothesis.get("ai_reasoning_ids"),
            allowed_ids=reasoning_ids,
        )
        hypothesis_type = _allowed_value(
            hypothesis.get("hypothesis_type", hypothesis.get("hypothesis_basis")),
            allowed=HYPOTHESIS_TYPES,
            fallback="speculative_testable",
        )
        if supporting_source_ids and hypothesis_type == "speculative_testable":
            hypothesis_type = "evidence_inspired"
        if not supporting_source_ids and hypothesis_type != "speculative_testable":
            hypothesis_type = "speculative_testable"
        evidence_relationship = _allowed_value(
            hypothesis.get("evidence_relationship", hypothesis_type),
            allowed=EVIDENCE_RELATIONSHIP_VALUES,
            fallback=hypothesis_type,
        )
        if supporting_source_ids and evidence_relationship == "speculative_testable":
            evidence_relationship = "evidence_inspired"
        if not supporting_source_ids and evidence_relationship != "speculative_testable":
            evidence_relationship = "speculative_testable"
        normalized.append(
            {
                "short_title": str(
                    hypothesis.get("short_title")
                    or hypothesis.get("hypothesis")
                    or "Untitled hypothesis"
                ).strip()[:120],
                "hypothesis": str(hypothesis.get("hypothesis") or "Untitled hypothesis").strip(),
                "hypothesis_type": hypothesis_type,
                "why_it_matters": str(hypothesis.get("why_it_matters") or "").strip(),
                "possible_mechanism": str(hypothesis.get("possible_mechanism") or "").strip(),
                "what_makes_it_interesting": str(
                    hypothesis.get("what_makes_it_interesting") or ""
                ).strip(),
                "novelty_angle": str(hypothesis.get("novelty_angle") or "").strip(),
                "evidence_relationship": evidence_relationship,
                "novelty_score": hypothesis.get("novelty_score", ""),
                "novelty_reason": str(hypothesis.get("novelty_reason") or "").strip(),
                "impact_score": hypothesis.get("impact_score", ""),
                "impact_reason": str(hypothesis.get("impact_reason") or "").strip(),
                "feasibility_score": hypothesis.get("feasibility_score", ""),
                "feasibility_reason": str(hypothesis.get("feasibility_reason") or "").strip(),
                "testability_score": hypothesis.get("testability_score", ""),
                "testability_reason": str(hypothesis.get("testability_reason") or "").strip(),
                "dasman_fit_score": hypothesis.get("dasman_fit_score", ""),
                "dasman_fit_reason": str(hypothesis.get("dasman_fit_reason") or "").strip(),
                "falsification_test": str(hypothesis.get("falsification_test") or "").strip(),
                "validation_path": str(hypothesis.get("validation_path") or "").strip(),
                "minimum_viable_dataset": str(
                    hypothesis.get("minimum_viable_dataset") or ""
                ).strip(),
                "evidence_strength": str(hypothesis.get("evidence_strength") or "weak").strip(),
                "evidence_reason": str(hypothesis.get("evidence_reason") or "").strip(),
                "supporting_source_ids": supporting_source_ids,
                "ai_reasoning_ids": ai_reasoning_ids,
                "required_data": _string_list(hypothesis.get("required_data")),
                "confounders": _string_list(hypothesis.get("confounders")),
                "next_experiment": str(hypothesis.get("next_experiment") or "").strip(),
                "critic_review": hypothesis.get("critic_review", "Pending critic review."),
                "validation_needed": str(
                    hypothesis.get("validation_needed")
                    or "Independent validation is required before treating this as evidence."
                ).strip(),
            }
        )
    return normalized


def _normalize_missing_evidence(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        gap = str(item.get("gap") or "").strip()
        if not gap:
            continue
        normalized.append(
            {
                "gap": gap,
                "why_it_matters": str(item.get("why_it_matters") or "").strip(),
                "suggested_search_or_data_needed": str(
                    item.get("suggested_search_or_data_needed") or ""
                ).strip(),
            }
        )
    return normalized


def _normalize_evidence_ledger(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        finding = str(item.get("finding") or item.get("claim") or "").strip()
        source_ids = _validated_source_ids(item.get("source_ids"), evidence_items=evidence_items)
        if not finding or not source_ids:
            continue
        evidence_context = _evidence_context_for_source_ids(source_ids, evidence_items=evidence_items)
        normalized.append(
            {
                "finding": finding,
                "evidence_role": _allowed_value(
                    item.get("evidence_role"),
                    allowed=EVIDENCE_LEDGER_ROLES,
                    fallback="contextualizes",
                ),
                "source_ids": source_ids,
                "confidence": _allowed_value(
                    item.get("confidence"),
                    allowed=CLAIM_CONFIDENCE_VALUES,
                    fallback="low",
                ),
                "evidence_tier": _allowed_value(
                    item.get("evidence_tier") or evidence_context["evidence_tier"],
                    allowed=EVIDENCE_TIERS,
                    fallback=evidence_context["evidence_tier"],
                ),
                "species_context": _allowed_value(
                    item.get("species_context") or evidence_context["species_context"],
                    allowed=SPECIES_CONTEXTS,
                    fallback=evidence_context["species_context"],
                ),
                "what_it_does_not_prove": str(
                    item.get("what_it_does_not_prove") or ""
                ).strip(),
                "translation_limitation": str(
                    item.get("translation_limitation")
                    or evidence_context["translation_limitation"]
                    or ""
                ).strip(),
                "dataset_reuse_opportunity": str(
                    item.get("dataset_reuse_opportunity")
                    or evidence_context["dataset_reuse_opportunity"]
                    or ""
                ).strip(),
                "imaging_source_type": _allowed_value(
                    item.get("imaging_source_type") or evidence_context["imaging_source_type"],
                    allowed=IMAGING_SOURCE_TYPES,
                    fallback=evidence_context["imaging_source_type"],
                )
                if (item.get("imaging_source_type") or evidence_context["imaging_source_type"])
                else "",
            }
        )
    return normalized[:12]


def _normalize_mechanism_map(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    open_targets_ids = {
        item.source_key for item in evidence_items if item.source_type == "open_targets"
    }
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        mechanism = str(item.get("mechanism") or "").strip()
        if not mechanism:
            continue
        normalized.append(
            {
                "mechanism": mechanism,
                "pathway_or_process": str(item.get("pathway_or_process") or "").strip(),
                "relevant_targets_or_genes": _string_list(item.get("relevant_targets_or_genes"))[:8],
                "open_targets_source_ids": _validated_string_ids(
                    item.get("open_targets_source_ids") or item.get("source_ids"),
                    allowed_ids=open_targets_ids,
                ),
                "biomarker_implication": str(item.get("biomarker_implication") or "").strip(),
                "translation_limitation": str(
                    item.get("translation_limitation") or ""
                ).strip(),
            }
        )
    return normalized[:10]


def _normalize_mechanistic_leaps(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
    creativity_level: str,
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        leap = str(item.get("leap") or "").strip()
        if not leap:
            continue
        speculative_level = _allowed_value(
            item.get("speculation_level") or item.get("speculative_level"),
            allowed=SPECULATIVE_LEVELS,
            fallback="medium",
        )
        normalized.append(
            {
                "leap": leap,
                "creative_leap_type": _allowed_value(
                    item.get("creative_leap_type"),
                    allowed=CREATIVE_LEAP_TYPES,
                    fallback="other",
                ),
                "evidence_basis": _validated_source_ids(
                    item.get("evidence_basis") or item.get("source_ids"),
                    evidence_items=evidence_items,
                ),
                "mechanism_basis": str(item.get("mechanism_basis") or "").strip(),
                "speculation_level": _bounded_speculative_level(
                    speculative_level,
                    creativity_level=creativity_level,
                ),
                "falsification_path": str(item.get("falsification_path") or "").strip(),
                "unresolved_assumptions": _string_list(item.get("unresolved_assumptions"))[:6],
            }
        )
    return normalized[:10]


def _normalize_cross_domain_connections(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        connection = str(item.get("connection") or "").strip()
        if not connection:
            continue
        normalized.append(
            {
                "connection": connection,
                "domains_connected": _string_list(item.get("domains_connected"))[:6],
                "why_it_is_interesting": str(item.get("why_it_is_interesting") or "").strip(),
                "evidence_relationship": _allowed_value(
                    item.get("evidence_relationship"),
                    allowed=EVIDENCE_RELATIONSHIP_VALUES,
                    fallback="speculative_testable",
                ),
                "validation_needed": str(item.get("validation_needed") or "").strip(),
            }
        )
    return normalized[:10]


def _normalize_speculative_testable_hypotheses(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
    creativity_level: str,
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        hypothesis = str(item.get("hypothesis") or "").strip()
        if not hypothesis:
            continue
        speculative_level = _allowed_value(
            item.get("speculation_level") or item.get("speculative_level"),
            allowed=SPECULATIVE_LEVELS,
            fallback="medium",
        )
        normalized.append(
            {
                "research_direction": str(item.get("research_direction") or "").strip(),
                "hypothesis": hypothesis,
                "creative_leap_type": _allowed_value(
                    item.get("creative_leap_type"),
                    allowed=CREATIVE_LEAP_TYPES,
                    fallback="other",
                ),
                "evidence_basis": _validated_source_ids(
                    item.get("evidence_basis") or item.get("source_ids"),
                    evidence_items=evidence_items,
                ),
                "mechanism_basis": str(item.get("mechanism_basis") or "").strip(),
                "speculation_level": _bounded_speculative_level(
                    speculative_level,
                    creativity_level=creativity_level,
                ),
                "falsification_test": str(item.get("falsification_test") or "").strip(),
                "validation_path": str(item.get("validation_path") or "").strip(),
                "translation_stage": _allowed_value(
                    item.get("translation_stage"),
                    allowed=TRANSLATION_STAGES,
                    fallback="unknown",
                ),
                "unresolved_assumptions": _string_list(item.get("unresolved_assumptions"))[:6],
            }
        )
    return normalized[:8]


def _normalize_negative_space_gaps(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        gap = str(item.get("gap") or "").strip()
        if not gap:
            continue
        normalized.append(
            {
                "gap": gap,
                "why_people_may_be_missing_it": str(
                    item.get("why_people_may_be_missing_it") or ""
                ).strip(),
                "research_opportunity": str(item.get("research_opportunity") or "").strip(),
                "data_or_search_needed": str(item.get("data_or_search_needed") or "").strip(),
            }
        )
    return normalized[:10]


def _normalize_validation_ladder(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        test = str(item.get("test") or "").strip()
        if not test:
            continue
        normalized.append(
            {
                "stage": _allowed_value(
                    item.get("stage"),
                    allowed=VALIDATION_STAGES,
                    fallback="mechanism_plausibility",
                ),
                "test": test,
                "success_criterion": str(item.get("success_criterion") or "").strip(),
                "failure_signal": str(item.get("failure_signal") or "").strip(),
            }
        )
    return normalized[:8]


def _normalize_falsification_tests(items: Any) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        direction = str(item.get("hypothesis_or_direction") or "").strip()
        disproof = str(item.get("what_would_disprove_it") or "").strip()
        if not direction or not disproof:
            continue
        normalized.append(
            {
                "hypothesis_or_direction": direction,
                "what_would_disprove_it": disproof,
                "minimum_data_needed": str(item.get("minimum_data_needed") or "").strip(),
            }
        )
    return normalized[:8]


def _normalize_translation_path(value: Any) -> dict[str, Any]:
    path = value if isinstance(value, dict) else {}
    return {
        "current_stage": _allowed_value(
            path.get("current_stage"),
            allowed=TRANSLATION_STAGES,
            fallback="unknown",
        ),
        "next_translation_step": str(path.get("next_translation_step") or "").strip(),
        "human_translation_considerations": _string_list(
            path.get("human_translation_considerations")
        )[:6],
        "animal_or_in_vitro_bridge": str(path.get("animal_or_in_vitro_bridge") or "").strip(),
        "translation_risks": _string_list(path.get("translation_risks"))[:6],
    }


def _normalize_gcc_kuwait_opportunity_discovery(value: Any) -> dict[str, Any]:
    opportunity = value if isinstance(value, dict) else {}
    return {
        "opportunity": str(opportunity.get("opportunity") or "").strip(),
        "why_gcc_kuwait_matters": str(
            opportunity.get("why_gcc_kuwait_matters") or ""
        ).strip(),
        "local_context_variables": _string_list(opportunity.get("local_context_variables"))[:8],
        "feasibility_considerations": _string_list(
            opportunity.get("feasibility_considerations")
        )[:8],
        "validation_needed": str(opportunity.get("validation_needed") or "").strip(),
    }


def _normalize_research_program(
    value: Any,
    *,
    hypotheses: list[dict[str, Any]],
    creativity_level: str,
) -> dict[str, Any]:
    program = value if isinstance(value, dict) else {}
    strongest = str(program.get("strongest_research_direction") or "").strip()
    if not strongest and hypotheses:
        strongest = str(
            hypotheses[0].get("short_title") or hypotheses[0].get("hypothesis") or ""
        ).strip()
    return {
        "strongest_research_direction": strongest or "No strongest direction selected yet.",
        "why_this_direction_wins": str(
            program.get("why_this_direction_wins")
            or "Research prioritization based on hypothesis quality; requires validation."
        ).strip(),
        "recommended_first_study": str(
            program.get("recommended_first_study")
            or "A small feasibility study that can falsify the main hypothesis before scale-up."
        ).strip(),
        "minimum_dataset_needed": str(
            program.get("minimum_dataset_needed")
            or "Clearly defined diabetes phenotype, exposure variables, outcomes, and confounders."
        ).strip(),
        "possible_publication_angle": str(
            program.get("possible_publication_angle")
            or "A hypothesis-generating diabetes research direction with transparent limitations."
        ).strip(),
        "next_3_steps": _string_list(program.get("next_3_steps"))[:3]
        or _default_next_steps(creativity_level),
    }


def _normalize_discovery_execution_brief(
    value: Any,
    *,
    output: dict[str, Any],
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    source = value if isinstance(value, dict) else output
    program = output.get("research_program") if isinstance(output.get("research_program"), dict) else {}
    gcc = (
        output.get("gcc_kuwait_opportunity")
        if isinstance(output.get("gcc_kuwait_opportunity"), dict)
        else {}
    )
    translation = output.get("translation_path") if isinstance(output.get("translation_path"), dict) else {}
    hypotheses = output.get("generated_hypotheses") if isinstance(output.get("generated_hypotheses"), list) else []
    evidence_rows = _normalize_execution_evidence_map(
        source.get("evidence_map"),
        output=output,
        evidence_items=evidence_items,
    )
    primary = _normalize_execution_hypothesis(
        source.get("primary_hypothesis"),
        fallback=hypotheses[0] if hypotheses else {},
        label="Primary Hypothesis",
    )
    secondary = _normalize_execution_hypothesis(
        source.get("secondary_hypothesis"),
        fallback=hypotheses[1] if len(hypotheses) > 1 else {},
        label="Secondary Hypothesis",
        required=False,
    )
    intervention = _normalize_execution_hypothesis(
        source.get("intervention_or_modification_hypothesis"),
        fallback=hypotheses[2] if len(hypotheses) > 2 else {},
        label="Intervention / Modification Hypothesis",
        required=False,
    )
    brief = {
        "brief_type": _text_or_fallback(source.get("brief_type"), "execution_brief"),
        "key_takeaway": _text_or_fallback(
            source.get("key_takeaway"),
            program.get("why_this_direction_wins"),
            output.get("research_goal_interpretation"),
        ),
        "research_thesis": _text_or_fallback(
            source.get("research_thesis"),
            program.get("strongest_research_direction"),
            output.get("research_goal_interpretation"),
        ),
        "dasman_gcc_relevance": _text_or_fallback(
            source.get("dasman_gcc_relevance"),
            gcc.get("why_gcc_kuwait_matters"),
            gcc.get("opportunity"),
        ),
        "evidence_map": evidence_rows,
        "primary_hypothesis": primary,
        "secondary_hypothesis": secondary,
        "intervention_or_modification_hypothesis": intervention,
        "mechanistic_model": _normalize_mechanistic_model(
            source.get("mechanistic_model"),
            output=output,
        ),
        "operational_study_design": _normalize_named_text_fields(
            source.get("operational_study_design"),
            [
                "population",
                "cohort_size",
                "timeline",
                "inclusion_exclusion_criteria",
                "cgm_features",
                "retinal_octa_endpoints",
                "confounders",
                "progression_definition",
                "required_dataset",
                "feasibility_notes",
            ],
            fallback={
                "population": "",
                "cohort_size": "",
                "timeline": "",
                "required_dataset": program.get("minimum_dataset_needed", ""),
                "feasibility_notes": program.get("recommended_first_study", ""),
            },
        ),
        "ai_data_science_plan": _normalize_named_text_fields(
            source.get("ai_data_science_plan"),
            [
                "feature_engineering",
                "model_type",
                "validation_method",
                "calibration_strategy",
                "explainability",
                "leakage_overfitting_risks",
                "external_validation",
            ],
        ),
        "scientific_rigor_panel": _normalize_named_text_fields(
            source.get("scientific_rigor_panel"),
            [
                "novelty_score",
                "feasibility_score",
                "clinical_impact_score",
                "evidence_strength",
                "validation_burden",
                "main_risk_of_failure",
                "reviewer_objection",
                "system_response",
            ],
            fallback=_rigor_fallback(hypotheses, evidence_rows),
        ),
        "clinical_translation_pathway": _normalize_named_text_fields(
            source.get("clinical_translation_pathway"),
            [
                "counseling_tool",
                "risk_score",
                "intervention",
                "clinical_decision_support",
                "validation_required",
            ],
            fallback={
                "validation_required": translation.get("next_translation_step", ""),
                "clinical_decision_support": "Not clinically ready; requires prospective validation.",
            },
        ),
        "execution_roadmap": _normalize_named_text_fields(
            source.get("execution_roadmap"),
            ["pilot_study", "main_cohort", "intervention_trial", "publication_path"],
            fallback={
                "pilot_study": program.get("recommended_first_study", ""),
                "publication_path": program.get("possible_publication_angle", ""),
            },
        ),
        "dasman_feasibility": _normalize_named_text_fields(
            source.get("dasman_feasibility"),
            [
                "available_data_needed",
                "missing_data_risks",
                "minimum_viable_dataset",
                "operational_burden",
                "likely_collaborators",
                "go_no_go_criteria",
            ],
            fallback={
                "minimum_viable_dataset": program.get("minimum_dataset_needed", ""),
                "go_no_go_criteria": program.get("recommended_first_study", ""),
            },
        ),
        "adaptive_sections": _normalize_adaptive_sections(source.get("adaptive_sections")),
        "limitations": _string_list(source.get("limitations"))
        or _string_list(output.get("overall_limitations"))
        or _string_list(output.get("unsupported_or_missing_evidence")),
        "exportable_outputs": _string_list(source.get("exportable_outputs"))
        or [
            "Grant abstract",
            "IRB protocol",
            "Paper outline",
            "Slide deck",
            "Statistical analysis plan",
        ],
    }
    return {key: value for key, value in brief.items() if value not in (None, "", [], {})}


def _normalize_execution_evidence_map(
    rows: Any,
    *,
    output: dict[str, Any],
    evidence_items: list[ExternalEvidenceItem],
) -> list[dict[str, Any]]:
    source_rows = rows if isinstance(rows, list) else []
    if not source_rows:
        source_rows = [
            {
                "claim": item.get("finding") or item.get("claim"),
                "supporting_sources": item.get("source_ids"),
                "evidence_strength": item.get("confidence"),
                "gap": item.get("what_it_does_not_prove") or item.get("translation_limitation"),
                "how_this_study_fills_the_gap": item.get("dataset_reuse_opportunity")
                or "A dedicated study would test whether this evidence signal generalizes to the proposed population, data modality, and clinical context.",
            }
            for item in output.get("evidence_ledger", [])
            if isinstance(item, dict)
        ]
    if not source_rows:
        source_rows = [
            {
                "claim": item.get("claim"),
                "supporting_sources": item.get("source_ids"),
                "evidence_strength": item.get("confidence"),
                "gap": "The evidence supports context or plausibility, not the complete proposed study.",
                "how_this_study_fills_the_gap": "The proposed study directly tests the combined research question.",
            }
            for item in output.get("evidence_backed_claims", [])
            if isinstance(item, dict)
        ]
    normalized: list[dict[str, Any]] = []
    for row in source_rows:
        if not isinstance(row, dict):
            continue
        source_ids = _validated_source_ids(
            row.get("supporting_source_ids")
            or row.get("supporting_sources")
            or row.get("source_ids"),
            evidence_items=evidence_items,
        )
        claim = str(row.get("claim") or row.get("finding") or "").strip()
        if not claim:
            continue
        context = _evidence_context_for_source_ids(source_ids, evidence_items=evidence_items)
        source_labels = _source_labels_for_ids(
            source_ids,
            evidence_items=evidence_items,
            what_it_supports=claim,
        )
        evidence_strength = _allowed_value(
            row.get("evidence_strength") or row.get("confidence"),
            allowed=CLAIM_CONFIDENCE_VALUES | {"weak", "moderate", "strong", "indirect"},
            fallback="weak" if not source_ids else "moderate",
        )
        evidence_tier = context["evidence_tier"] if source_ids else "speculative_testable_hypothesis"
        species_context = context["species_context"] if source_ids else "unknown"
        critic = _critic_assessment_for_evidence_row(
            claim=claim,
            source_count=len(source_labels),
            evidence_strength=evidence_strength,
            evidence_tier=evidence_tier,
            species_context=species_context,
            gap=str(row.get("gap") or row.get("what_it_does_not_prove") or "").strip(),
        )
        adjusted_strength = critic["adjusted_evidence_strength"]
        normalized.append(
            {
                "claim": claim,
                "supporting_source_ids": source_ids,
                "supporting_sources": source_labels,
                "source_count": len(source_labels),
                "evidence_strength": adjusted_strength,
                "original_evidence_strength": evidence_strength,
                "evidence_tier": evidence_tier,
                "evidence_tier_label": _labelize_snake(evidence_tier),
                "species_context": species_context,
                "species_context_label": _labelize_snake(species_context),
                "evidence_role": _evidence_role_for_tier(evidence_tier),
                "evidence_summary": _evidence_summary(
                    source_labels=source_labels,
                    evidence_strength=adjusted_strength,
                    evidence_tier=evidence_tier,
                    species_context=species_context,
                ),
                "support_classification": critic["support_classification"],
                "overclaiming_risk": critic["overclaiming_risk"],
                "critic_assessment": critic["critic_assessment"],
                "recommended_reframe": critic["recommended_reframe"],
                "gap": _text_or_fallback(
                    row.get("gap"),
                    row.get("what_it_does_not_prove"),
                    "This claim has not yet been tested in the proposed Dasman/Kuwait study context.",
                ),
                "how_this_study_fills_the_gap": _text_or_fallback(
                    row.get("how_this_study_fills_the_gap"),
                    "The proposed study directly tests whether this evidence signal holds in the target population, data modality, and clinical workflow.",
                ),
            }
        )
    return normalized[:8]


def _source_labels_for_ids(
    source_ids: list[str],
    *,
    evidence_items: list[ExternalEvidenceItem],
    what_it_supports: str,
) -> list[dict[str, Any]]:
    by_id = {item.source_key: item for item in evidence_items}
    labels: list[dict[str, Any]] = []
    for source_id in source_ids:
        item = by_id.get(source_id)
        if item is None:
            continue
        labels.append(
            {
                "source_id": source_id,
                "label": _source_display_label(item),
                "title": item.title,
                "year_or_date": item.year_or_date or "",
                "journal_or_source": item.journal_or_venue or item.source_name,
                "pmid_doi_nct": _clean_source_identifier(item),
                "source_type": item.source_type,
                "source_type_label": _labelize_snake(item.source_type),
                "evidence_tier": item.evidence_tier,
                "evidence_tier_label": _labelize_snake(item.evidence_tier),
                "species_context": item.species_context,
                "species_context_label": _labelize_snake(item.species_context),
                "translation_limitation": item.translation_limitation or "",
                "dataset_reuse_opportunity": item.dataset_reuse_opportunity or "",
                "imaging_source_type": item.imaging_source_type or "",
                "what_it_supports": what_it_supports,
            }
        )
    return labels


def _source_display_label(item: ExternalEvidenceItem) -> str:
    year = f" ({item.year_or_date})" if item.year_or_date else ""
    clean_identifier = _clean_source_identifier(item)
    identifier = f" · {clean_identifier}" if clean_identifier else ""
    venue = item.journal_or_venue or item.source_name
    return f"{item.title}{year} · {venue}{identifier}"


def _clean_source_identifier(item: ExternalEvidenceItem) -> str:
    if item.doi:
        return item.doi
    external_id = item.external_id or ""
    if item.source_type == "pubmed" and external_id:
        return f"PMID {external_id}"
    if item.source_type == "clinical_trials" and external_id:
        return external_id
    return ""


def _labelize_snake(value: str) -> str:
    return value.replace("_", " ").strip().title()


def _evidence_role_for_tier(evidence_tier: str) -> str:
    if evidence_tier == "human_evidence":
        return "Direct or contextual human evidence"
    if evidence_tier == "animal_model_evidence":
        return "Preclinical plausibility, not human clinical proof"
    if evidence_tier == "in_vitro_cell_evidence":
        return "Cell or in-vitro plausibility"
    if evidence_tier == "mechanism_evidence":
        return "Mechanism plausibility, not clinical validation"
    if evidence_tier == "imaging_dataset_evidence":
        return "Dataset reuse or benchmarking opportunity"
    return "Speculative but testable hypothesis"


def _evidence_summary(
    *,
    source_labels: list[dict[str, Any]],
    evidence_strength: str,
    evidence_tier: str,
    species_context: str,
) -> str:
    if not source_labels:
        return (
            "No backend-validated source was linked to this claim. Treat it as a hypothesis "
            "or research gap until evidence is returned."
        )
    tier_label = _labelize_snake(evidence_tier)
    species_label = _labelize_snake(species_context)
    return (
        f"{len(source_labels)} backend-validated source(s); strength={evidence_strength}; "
        f"tier={tier_label}; context={species_label}."
    )


def _critic_assessment_for_evidence_row(
    *,
    claim: str,
    source_count: int,
    evidence_strength: str,
    evidence_tier: str,
    species_context: str,
    gap: str,
) -> dict[str, str]:
    adjusted_strength = evidence_strength
    if source_count == 0:
        adjusted_strength = "weak"
        return {
            "support_classification": "unsupported_testable_gap",
            "overclaiming_risk": "high",
            "adjusted_evidence_strength": adjusted_strength,
            "critic_assessment": (
                "No backend-validated source supports this row. It should be treated as a "
                "testable gap or hypothesis, not established evidence."
            ),
            "recommended_reframe": "Frame as a falsifiable research gap requiring direct evidence.",
        }
    if evidence_tier == "human_evidence":
        risk = "low" if evidence_strength in {"strong", "high"} and gap else "moderate"
        return {
            "support_classification": "direct_or_contextual_human_support",
            "overclaiming_risk": risk,
            "adjusted_evidence_strength": adjusted_strength,
            "critic_assessment": (
                "Human evidence is linked, but the claim still needs attention to population, "
                "endpoint, and study-design match."
            ),
            "recommended_reframe": "Keep the claim tied to the exact population, outcome, and evidence type.",
        }
    if evidence_strength in {"strong", "high"}:
        adjusted_strength = "indirect"
    if evidence_tier == "animal_model_evidence":
        return {
            "support_classification": "preclinical_support",
            "overclaiming_risk": "moderate",
            "adjusted_evidence_strength": adjusted_strength,
            "critic_assessment": (
                "Animal evidence supports translational plausibility but does not prove human "
                "clinical performance."
            ),
            "recommended_reframe": "State this as preclinical plausibility requiring human validation.",
        }
    if evidence_tier == "in_vitro_cell_evidence":
        return {
            "support_classification": "cell_or_in_vitro_support",
            "overclaiming_risk": "moderate",
            "adjusted_evidence_strength": adjusted_strength,
            "critic_assessment": (
                "Cell or in-vitro evidence supports mechanism plausibility, not patient-level inference."
            ),
            "recommended_reframe": "Use as mechanistic rationale and specify the needed clinical bridge.",
        }
    if evidence_tier == "imaging_dataset_evidence":
        return {
            "support_classification": "dataset_reuse_opportunity",
            "overclaiming_risk": "moderate",
            "adjusted_evidence_strength": adjusted_strength,
            "critic_assessment": (
                "Imaging dataset evidence supports reuse, benchmarking, or feasibility; it is not "
                "local diagnostic validation."
            ),
            "recommended_reframe": "Frame as a dataset opportunity and define the validation cohort needed.",
        }
    if species_context in {"mouse", "rat", "cell"}:
        adjusted_strength = "indirect"
    mechanism_language = "mechanistic" if "mechanism" in claim.lower() else "biological"
    return {
        "support_classification": "mechanism_support",
        "overclaiming_risk": "moderate",
        "adjusted_evidence_strength": adjusted_strength,
        "critic_assessment": (
            f"The row has {mechanism_language} support, but it remains indirect until tested in "
            "the proposed population and data modality."
        ),
        "recommended_reframe": "Describe as plausible mechanism support, not direct clinical proof.",
    }


def _normalize_execution_hypothesis(
    value: Any,
    *,
    fallback: Any,
    label: str,
    required: bool = True,
) -> dict[str, str]:
    source = value if value not in (None, "", {}) else fallback
    if isinstance(source, dict):
        hypothesis = str(source.get("hypothesis") or source.get("idea") or "").strip()
        rationale = str(
            source.get("rationale")
            or source.get("why_it_matters")
            or source.get("evidence_reason")
            or source.get("validation_needed")
            or ""
        ).strip()
    else:
        hypothesis = str(source or "").strip()
        rationale = ""
    if not hypothesis and not required:
        return {}
    return {"label": label, "hypothesis": hypothesis, "rationale": rationale}


def _normalize_mechanistic_model(value: Any, *, output: dict[str, Any]) -> dict[str, Any]:
    source = value if isinstance(value, dict) else {}
    steps = _string_list(source.get("steps"))
    if not steps:
        steps = [
            str(item.get("mechanism") or item.get("pathway_or_process") or "").strip()
            for item in output.get("mechanism_map", [])
            if isinstance(item, dict)
        ]
    if not steps:
        steps = [
            str(item.get("leap") or "").strip()
            for item in output.get("mechanistic_leaps", [])
            if isinstance(item, dict)
        ]
    return {"steps": [step for step in steps if step][:8]}


def _normalize_named_text_fields(
    value: Any,
    keys: list[str],
    *,
    fallback: dict[str, Any] | None = None,
) -> dict[str, str]:
    source = value if isinstance(value, dict) else {}
    fallback = fallback or {}
    return {
        key: str(source.get(key) or fallback.get(key) or "").strip()
        for key in keys
        if str(source.get(key) or fallback.get(key) or "").strip()
    }


def _normalize_adaptive_sections(value: Any) -> list[dict[str, Any]]:
    sections = value if isinstance(value, list) else []
    normalized: list[dict[str, Any]] = []
    for section in sections:
        if not isinstance(section, dict):
            continue
        title = str(section.get("title") or "").strip()
        if not title:
            continue
        content = section.get("content")
        if content in (None, "", [], {}):
            continue
        normalized.append(
            {
                "title": title[:120],
                "intent": str(section.get("intent") or "research_reasoning").strip()[:80],
                "layout": str(section.get("layout") or "narrative").strip()[:40],
                "content": content,
            }
        )
    return normalized[:8]


def _rigor_fallback(
    hypotheses: list[Any],
    evidence_rows: list[dict[str, Any]],
) -> dict[str, Any]:
    first = hypotheses[0] if hypotheses and isinstance(hypotheses[0], dict) else {}
    return {
        "novelty_score": first.get("novelty_score", ""),
        "feasibility_score": first.get("feasibility_score", ""),
        "clinical_impact_score": first.get("impact_score", ""),
        "evidence_strength": first.get("evidence_strength")
        or (evidence_rows[0].get("evidence_strength") if evidence_rows else ""),
        "validation_burden": first.get("validation_needed", ""),
        "main_risk_of_failure": first.get("critic_review", ""),
        "reviewer_objection": "The evidence may be indirect or insufficient for clinical inference.",
        "system_response": "Frame this as a validation-oriented research program, not a clinically ready claim.",
    }


def _text_or_fallback(*values: Any) -> str:
    for value in values:
        text = str(value or "").strip()
        if text:
            return text
    return ""


def _evidence_context_for_source_ids(
    source_ids: list[str],
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, str]:
    by_id = {item.source_key: item for item in evidence_items}
    tiers = [by_id[source_id].evidence_tier for source_id in source_ids if source_id in by_id]
    species = [by_id[source_id].species_context for source_id in source_ids if source_id in by_id]
    limitations = [
        by_id[source_id].translation_limitation
        for source_id in source_ids
        if source_id in by_id and by_id[source_id].translation_limitation
    ]
    reuse_opportunities = [
        by_id[source_id].dataset_reuse_opportunity
        for source_id in source_ids
        if source_id in by_id and by_id[source_id].dataset_reuse_opportunity
    ]
    imaging_types = [
        by_id[source_id].imaging_source_type
        for source_id in source_ids
        if source_id in by_id and by_id[source_id].imaging_source_type
    ]
    return {
        "evidence_tier": _dominant_evidence_tier(tiers),
        "species_context": _dominant_species_context(species),
        "translation_limitation": " ".join(dict.fromkeys(limitations))[:800],
        "dataset_reuse_opportunity": " ".join(dict.fromkeys(reuse_opportunities))[:800],
        "imaging_source_type": imaging_types[0] if imaging_types else "",
    }


def _dominant_evidence_tier(tiers: list[str]) -> str:
    if not tiers:
        return "mechanism_evidence"
    order = [
        "human_evidence",
        "animal_model_evidence",
        "in_vitro_cell_evidence",
        "mechanism_evidence",
        "imaging_dataset_evidence",
        "speculative_testable_hypothesis",
    ]
    for tier in order:
        if tier in tiers:
            return tier
    return "mechanism_evidence"


def _dominant_species_context(species: list[str]) -> str:
    unique = {item for item in species if item}
    if not unique:
        return "unknown"
    if len(unique) > 1:
        return "mixed"
    return next(iter(unique))


def _default_next_steps(creativity_level: str) -> list[str]:
    if creativity_level == "conservative":
        return [
            "Verify the evidence-backed premise.",
            "Define a practical retrospective or prospective study design.",
            "Pre-register outcomes and confounder adjustment.",
        ]
    if creativity_level == "wild":
        return [
            "Pressure-test biological plausibility with a domain expert.",
            "Identify the smallest dataset that could falsify the idea.",
            "Run a feasibility scan before committing to a full study.",
        ]
    return [
        "Prioritize the most testable hypothesis.",
        "Map available variables and missing measurements.",
        "Draft a first-pass study protocol.",
    ]


def _reasoning_ids(reasoning_items: list[dict[str, Any]]) -> set[str]:
    return {str(item["id"]) for item in reasoning_items if item.get("id")}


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
            if (
                isinstance(index, int)
                and 0 <= index < len(hypotheses)
                and isinstance(hypotheses[index], dict)
            ):
                hypotheses[index]["critic_review"] = _format_critic_review(review)
    synthesis["critic_summary"] = critic.get("overall_critique", "")
    return synthesis


def _format_critic_review(review: dict[str, Any]) -> str:
    summary = str(review.get("summary") or "").strip()
    challenge_parts = [
        str(review.get("novelty_challenge") or "").strip(),
        str(review.get("biological_plausibility_challenge") or "").strip(),
        str(review.get("clinical_relevance_challenge") or "").strip(),
    ]
    named_risks = [
        ("confounding", review.get("possible_confounders")),
        ("reverse causality", review.get("reverse_causality_risks")),
        ("measurement bias", review.get("measurement_bias_risks")),
        ("population bias", review.get("population_bias_risks")),
        ("sample size", review.get("sample_size_or_power_risks")),
        ("data availability", review.get("data_availability_risks")),
        ("overfitting", review.get("overfitting_risks")),
    ]
    risk_parts = [
        f"{label}: {', '.join(_string_list(items))}"
        for label, items in named_risks
        if _string_list(items)
    ]
    parts = [summary, *challenge_parts, *risk_parts]
    return " ".join(part for part in parts if part) or "Pending critic review."


def _normalize_novelty_output(
    output: dict[str, Any],
    *,
    idea: str,
    planner_output: dict[str, Any],
    strictness_level: str,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    output.setdefault("idea_interpretation", planner_output.get("idea_interpretation") or idea)
    output["strictness_level"] = strictness_level
    output["evidence_status"] = evidence_status
    output.pop("sources_used", None)
    output["extracted_concepts"] = _normalize_extracted_concepts(
        output.get("extracted_concepts") or planner_output.get("extracted_concepts")
    )
    output["novelty_score"] = _normalize_novelty_score(
        output.get("novelty_score"),
        evidence_status=evidence_status,
        evidence_items=evidence_items,
    )
    output["novelty_level"] = _normalize_novelty_level(
        output.get("novelty_level"),
        evidence_status=evidence_status,
        evidence_items=evidence_items,
    )
    output["novelty_reason"] = _novelty_reason_with_uncertainty(
        str(output.get("novelty_reason") or "").strip(),
        evidence_status=evidence_status,
        evidence_items=evidence_items,
    )
    output["similar_existing_work"] = _normalize_similar_existing_work(
        output.get("similar_existing_work"),
        evidence_items=evidence_items,
    )
    output["underexplored_gaps"] = _normalize_underexplored_gaps(
        output.get("underexplored_gaps"),
        evidence_items=evidence_items,
    )
    output["gcc_kuwait_gap"] = _normalize_gcc_kuwait_gap(
        output.get("gcc_kuwait_gap"),
        evidence_items=evidence_items,
    )
    output["clinical_trials_overlap"] = _normalize_clinical_trials_overlap(
        output.get("clinical_trials_overlap"),
        evidence_items=evidence_items,
    )
    output["suggested_novel_angles"] = _normalize_suggested_novel_angles(
        output.get("suggested_novel_angles")
    )
    output["final_recommendation"] = _normalize_final_recommendation(
        output.get("final_recommendation"),
        evidence_status=evidence_status,
        evidence_items=evidence_items,
    )
    output.setdefault("overall_limitations", [])
    return _sanitize_unapproved_source_claims(output, evidence_items=evidence_items)


def _normalize_extracted_concepts(value: Any) -> dict[str, str]:
    concepts = value if isinstance(value, dict) else {}
    return {
        "population": str(concepts.get("population") or "").strip(),
        "exposure_or_intervention": str(concepts.get("exposure_or_intervention") or "").strip(),
        "outcome": str(concepts.get("outcome") or "").strip(),
        "disease_area": str(concepts.get("disease_area") or "").strip(),
        "data_modality": str(concepts.get("data_modality") or "").strip(),
        "geography": str(concepts.get("geography") or "").strip(),
    }


def _normalize_novelty_level(
    value: Any,
    *,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> str:
    level = _allowed_value(value, allowed=NOVELTY_LEVELS, fallback="moderate")
    if not evidence_items or evidence_status == "no_external_evidence_found":
        return "moderate" if NOVELTY_LEVEL_ORDER[level] > NOVELTY_LEVEL_ORDER["moderate"] else level
    return level


def _normalize_novelty_score(
    value: Any,
    *,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> int:
    score = _bounded_score(value, fallback=2)
    if not evidence_items or evidence_status == "no_external_evidence_found":
        return min(score, 3)
    return score


def _novelty_reason_with_uncertainty(
    reason: str,
    *,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> str:
    if evidence_items and evidence_status != "no_external_evidence_found":
        return reason
    uncertainty = "No useful external evidence was returned, so novelty is uncertain."
    return f"{reason} {uncertainty}".strip() if reason else uncertainty


def _normalize_similar_existing_work(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        source_ids = _validated_source_ids(item.get("source_ids"), evidence_items=evidence_items)
        summary = str(item.get("summary") or "").strip()
        if not summary or not source_ids:
            continue
        normalized.append(
            {
                "summary": summary,
                "source_ids": source_ids,
                "similarity_type": _allowed_value(
                    item.get("similarity_type"),
                    allowed=SIMILARITY_TYPES,
                    fallback="method",
                ),
            }
        )
    return normalized


def _normalize_underexplored_gaps(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        gap = str(item.get("gap") or "").strip()
        if not gap:
            continue
        normalized.append(
            {
                "gap": gap,
                "why_it_matters": str(item.get("why_it_matters") or "").strip(),
                "source_ids": _validated_source_ids(
                    item.get("source_ids"), evidence_items=evidence_items
                ),
            }
        )
    return normalized


def _normalize_gcc_kuwait_gap(
    value: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    gap = value if isinstance(value, dict) else {}
    source_ids = _validated_source_ids(gap.get("source_ids"), evidence_items=evidence_items)
    status = _allowed_value(gap.get("status"), allowed=GCC_GAP_STATUSES, fallback="unclear")
    if not source_ids and status != "unclear":
        status = "unclear"
    explanation = str(gap.get("explanation") or "").strip()
    if status == "unclear" and not source_ids:
        explanation = "GCC/Kuwait novelty gap is unclear from the current returned evidence."
    elif not explanation:
        explanation = "Regional novelty is uncertain without returned source evidence."
    return {"status": status, "explanation": explanation, "source_ids": source_ids}


def _normalize_clinical_trials_overlap(
    value: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    overlap = value if isinstance(value, dict) else {}
    matching_ids = _validated_source_ids(
        overlap.get("matching_trial_source_ids"),
        evidence_items=_clinical_trial_items(evidence_items),
    )
    status = _allowed_value(
        overlap.get("status"),
        allowed=TRIAL_OVERLAP_STATUSES,
        fallback="none_found",
    )
    if not matching_ids:
        status = "none_found"
        explanation = "No source-linked ClinicalTrials.gov overlap was found in the current search."
    else:
        explanation = str(overlap.get("explanation") or "").strip()
    return {
        "status": status,
        "matching_trial_source_ids": matching_ids,
        "explanation": explanation
        or "Source-linked ClinicalTrials.gov overlap was found in the current search.",
    }


def _normalize_suggested_novel_angles(items: Any) -> list[dict[str, str]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        modified_idea = str(item.get("modified_idea") or "").strip()
        if not modified_idea:
            continue
        normalized.append(
            {
                "modified_idea": modified_idea,
                "why_more_novel": str(item.get("why_more_novel") or "").strip(),
                "validation_needed": str(item.get("validation_needed") or "").strip(),
            }
        )
    return normalized


def _normalize_final_recommendation(
    value: Any,
    *,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, str]:
    recommendation = value if isinstance(value, dict) else {}
    selected = _allowed_value(
        recommendation.get("recommendation"),
        allowed=NOVELTY_RECOMMENDATIONS,
        fallback="refine_before_pursuing",
    )
    if not evidence_items or evidence_status == "no_external_evidence_found":
        selected = "refine_before_pursuing"
    reason = str(recommendation.get("reason") or "").strip()
    if not reason:
        reason = "Novelty assessment requires source-linked comparison and further validation."
    return {"recommendation": selected, "reason": reason}


def _clinical_trial_items(evidence_items: list[ExternalEvidenceItem]) -> list[ExternalEvidenceItem]:
    return [item for item in evidence_items if item.source_type == "clinical_trials"]


def _bounded_score(value: Any, *, fallback: int) -> int:
    try:
        score = int(value)
    except (TypeError, ValueError):
        score = fallback
    return max(1, min(5, score))


def _apply_novelty_critic(
    synthesis: dict[str, Any],
    critic: dict[str, Any],
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    critic = _sanitize_unapproved_source_claims(critic, evidence_items=evidence_items)
    synthesis["critic_review"] = {
        "overall_critique": str(critic.get("overall_critique") or "").strip(),
        "novelty_overclaim_risks": _string_list(critic.get("novelty_overclaim_risks")),
        "missing_comparisons": _string_list(critic.get("missing_comparisons")),
        "regional_gap_uncertainties": _string_list(critic.get("regional_gap_uncertainties")),
        "trial_overlap_uncertainties": _string_list(critic.get("trial_overlap_uncertainties")),
        "recommended_revision": str(critic.get("recommended_revision") or "").strip(),
    }
    return synthesis


def _normalize_literature_output(
    output: dict[str, Any],
    *,
    question: str,
    planner_output: dict[str, Any],
    focus_area: str,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    output["question_interpretation"] = str(
        output.get("question_interpretation")
        or planner_output.get("question_interpretation")
        or question
    ).strip()
    output["focus_area"] = _allowed_value(
        focus_area,
        allowed=LITERATURE_FOCUS_AREAS,
        fallback="broad_overview",
    )
    output["search_strategy"] = _normalize_literature_search_strategy(
        output.get("search_strategy") or planner_output
    )
    output["evidence_status"] = evidence_status
    output.pop("sources_used", None)
    output["key_themes"] = _normalize_source_linked_items(
        output.get("key_themes"),
        evidence_items=evidence_items,
        text_fields=("theme", "summary"),
        require_sources=True,
    )
    output["important_papers_or_trials"] = _normalize_source_linked_items(
        output.get("important_papers_or_trials"),
        evidence_items=evidence_items,
        text_fields=("summary", "why_it_matters"),
        require_sources=True,
    )
    output["agreements_in_literature"] = _normalize_source_linked_items(
        output.get("agreements_in_literature"),
        evidence_items=evidence_items,
        text_fields=("point",),
        require_sources=True,
    )
    output["contradictions_or_uncertainties"] = _normalize_source_linked_items(
        output.get("contradictions_or_uncertainties"),
        evidence_items=evidence_items,
        text_fields=("issue", "competing_views"),
        require_sources=True,
    )
    output["research_gaps"] = _normalize_source_linked_items(
        output.get("research_gaps"),
        evidence_items=evidence_items,
        text_fields=("gap", "why_it_matters"),
        require_sources=True,
    )
    if not evidence_items or evidence_status == "no_external_evidence_found":
        output["research_gaps"] = []
    output["gcc_kuwait_relevance"] = _normalize_literature_gcc_relevance(
        output.get("gcc_kuwait_relevance"),
        evidence_items=evidence_items,
    )
    output["clinical_trials_landscape"] = _normalize_literature_trials_landscape(
        output.get("clinical_trials_landscape"),
        evidence_items=evidence_items,
    )
    output["suggested_follow_up_questions"] = _string_list(
        output.get("suggested_follow_up_questions")
    ) or ["Refine the search terms and rerun with broader/specialized query variants."]
    output["recommended_next_steps"] = _string_list(output.get("recommended_next_steps")) or [
        "Review source-linked themes and gaps with a domain expert.",
        "Run targeted follow-up searches for missing populations, methods, and outcomes.",
        "Use validated sources before writing proposals, protocols, or manuscripts.",
    ]
    output.setdefault("overall_limitations", [])
    if not evidence_items or evidence_status == "no_external_evidence_found":
        output["overall_limitations"].extend(
            [
                (
                    "No useful external evidence was returned from the current search; the brief "
                    "must not invent papers, trials, citations, or source-backed conclusions."
                ),
                "Search terms should be revised before treating this as a literature assessment.",
            ]
        )
    return _sanitize_unapproved_source_claims(output, evidence_items=evidence_items)


def _normalize_literature_search_strategy(value: Any) -> dict[str, Any]:
    strategy = value if isinstance(value, dict) else {}
    return {
        "key_concepts": _string_list(strategy.get("key_concepts")),
        "query_variants": _string_list(
            strategy.get("query_variants") or strategy.get("evidence_queries")
        ),
        "sources_searched": _string_list(strategy.get("sources_searched"))
        or ["PubMed", "Semantic Scholar", "ClinicalTrials.gov"],
    }


def _normalize_source_linked_items(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
    text_fields: tuple[str, ...],
    require_sources: bool,
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        source_ids = _validated_source_ids(item.get("source_ids"), evidence_items=evidence_items)
        if require_sources and not source_ids:
            continue
        normalized_item = {field: str(item.get(field) or "").strip() for field in text_fields}
        if not any(normalized_item.values()):
            continue
        normalized_item["source_ids"] = source_ids
        normalized.append(normalized_item)
    return normalized


def _normalize_literature_gcc_relevance(
    value: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    relevance = value if isinstance(value, dict) else {}
    source_ids = _validated_source_ids(relevance.get("source_ids"), evidence_items=evidence_items)
    selected_status = _allowed_value(
        relevance.get("status"),
        allowed=LITERATURE_GCC_STATUSES,
        fallback="unclear",
    )
    if not source_ids and selected_status != "unclear":
        selected_status = "unclear"
    explanation = str(relevance.get("explanation") or "").strip()
    if not explanation:
        explanation = "GCC/Kuwait relevance is unclear from the current returned evidence."
    return {
        "status": selected_status,
        "explanation": explanation,
        "source_ids": source_ids,
    }


def _normalize_literature_trials_landscape(
    value: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    landscape = value if isinstance(value, dict) else {}
    trial_source_ids = _validated_source_ids(
        landscape.get("trial_source_ids"),
        evidence_items=_clinical_trial_items(evidence_items),
    )
    summary = str(landscape.get("summary") or "").strip()
    if not trial_source_ids:
        summary = "None found in the current search."
    return {"summary": summary, "trial_source_ids": trial_source_ids}


def _apply_literature_critic(
    synthesis: dict[str, Any],
    critic: dict[str, Any],
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    critic = _sanitize_unapproved_source_claims(critic, evidence_items=evidence_items)
    synthesis["critic_review"] = {
        "overall_critique": str(critic.get("overall_critique") or "").strip(),
        "evidence_strength_issues": _string_list(critic.get("evidence_strength_issues")),
        "missing_angles": _string_list(critic.get("missing_angles")),
        "overclaim_risks": _string_list(critic.get("overclaim_risks")),
        "recommended_search_revisions": _string_list(critic.get("recommended_search_revisions")),
    }
    return synthesis


def _normalize_experiment_output(
    output: dict[str, Any],
    *,
    idea: str,
    planner_output: dict[str, Any],
    design_preference: str,
    creativity_level: str,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    output.setdefault("research_question", planner_output.get("research_objective") or idea)
    output["design_preference"] = design_preference
    output["creativity_level"] = creativity_level
    output["evidence_status"] = evidence_status
    output.pop("sources_used", None)
    output["study_title"] = str(output.get("study_title") or "Untitled diabetes study").strip()
    output["background_rationale"] = str(output.get("background_rationale") or "").strip()
    output["hypothesis"] = str(output.get("hypothesis") or idea).strip()
    output["study_design_type"] = _allowed_value(
        output.get("study_design_type"),
        allowed=STUDY_DESIGN_TYPES,
        fallback=_design_type_fallback(design_preference),
    )
    output["target_population"] = str(output.get("target_population") or "").strip()
    output["inclusion_criteria"] = _string_list(output.get("inclusion_criteria"))
    output["exclusion_criteria"] = _string_list(output.get("exclusion_criteria"))
    output["exposure_or_intervention"] = str(output.get("exposure_or_intervention") or "").strip()
    output["comparator_or_control"] = str(output.get("comparator_or_control") or "").strip()
    output["primary_outcome"] = str(output.get("primary_outcome") or "").strip()
    output["secondary_outcomes"] = _string_list(output.get("secondary_outcomes"))
    output["variables_to_collect"] = _normalize_variables_to_collect(
        output.get("variables_to_collect")
    )
    output["confounders_to_control"] = _normalize_confounders_to_control(
        output.get("confounders_to_control")
    )
    output["data_collection_plan"] = str(output.get("data_collection_plan") or "").strip()
    output["sample_size_considerations"] = str(
        output.get("sample_size_considerations") or ""
    ).strip()
    output["statistical_analysis_plan"] = str(output.get("statistical_analysis_plan") or "").strip()
    output["feasibility_risks"] = _string_list(output.get("feasibility_risks"))
    output["ethical_privacy_notes"] = _string_list(output.get("ethical_privacy_notes"))
    output["expected_contribution"] = str(output.get("expected_contribution") or "").strip()
    output["publication_angle"] = str(output.get("publication_angle") or "").strip()
    output["limitations"] = _string_list(output.get("limitations"))
    output["next_steps"] = _string_list(output.get("next_steps")) or [
        "Review the design with a methods expert.",
        "Confirm data availability and governance requirements.",
        "Draft a protocol with prespecified outcomes and analysis plan.",
    ]
    output["evidence_backed_design_notes"] = _normalize_evidence_backed_design_notes(
        output.get("evidence_backed_design_notes"),
        evidence_items=evidence_items,
    )
    output["ai_generated_design_reasoning"] = _normalize_ai_design_reasoning(
        output.get("ai_generated_design_reasoning"),
        creativity_level=creativity_level,
    )
    output.setdefault("overall_limitations", [])
    if not evidence_items or evidence_status == "no_external_evidence_found":
        output["overall_limitations"].extend(
            [
                (
                    "No useful external evidence was returned; sources were unavailable from the "
                    "current search."
                ),
                (
                    "The study design rests on explicit assumptions and requires expert methods "
                    "review, feasibility review, and validation before protocol use."
                ),
            ]
        )
    return _sanitize_unapproved_source_claims(output, evidence_items=evidence_items)


def _design_type_fallback(design_preference: str) -> str:
    mapping = {
        "observational": "observational",
        "retrospective": "retrospective cohort",
        "prospective": "prospective cohort",
        "pilot": "pilot study",
    }
    return mapping.get(design_preference, "observational")


def _normalize_variables_to_collect(items: Any) -> list[dict[str, str]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        variable = str(item.get("variable") or "").strip()
        if not variable:
            continue
        normalized.append(
            {
                "variable": variable,
                "type": str(item.get("type") or "").strip(),
                "reason_needed": str(item.get("reason_needed") or "").strip(),
            }
        )
    return normalized


def _normalize_confounders_to_control(items: Any) -> list[dict[str, str]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        confounder = str(item.get("confounder") or "").strip()
        if not confounder:
            continue
        normalized.append(
            {
                "confounder": confounder,
                "why_it_matters": str(item.get("why_it_matters") or "").strip(),
                "how_to_control": str(item.get("how_to_control") or "").strip(),
            }
        )
    return normalized


def _normalize_evidence_backed_design_notes(
    items: Any,
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> list[dict[str, Any]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, Any]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        source_ids = _validated_source_ids(item.get("source_ids"), evidence_items=evidence_items)
        note = str(item.get("note") or "").strip()
        if not note or not source_ids:
            continue
        normalized.append({"note": note, "source_ids": source_ids})
    return normalized


def _normalize_ai_design_reasoning(
    items: Any,
    *,
    creativity_level: str,
) -> list[dict[str, str]]:
    if not isinstance(items, list):
        return []
    normalized: list[dict[str, str]] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        idea = str(item.get("idea") or "").strip()
        if not idea:
            continue
        speculative_level = _allowed_value(
            item.get("speculative_level"),
            allowed=SPECULATIVE_LEVELS,
            fallback="medium",
        )
        normalized.append(
            {
                "idea": idea,
                "speculative_level": _bounded_speculative_level(
                    speculative_level,
                    creativity_level=creativity_level,
                ),
                "validation_needed": str(item.get("validation_needed") or "").strip()
                or "Methods expert review is required before treating this as a protocol.",
            }
        )
    return normalized


def _apply_experiment_critic(
    synthesis: dict[str, Any],
    critic: dict[str, Any],
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    critic = _sanitize_unapproved_source_claims(critic, evidence_items=evidence_items)
    synthesis["critic_review"] = {
        "overall_critique": str(critic.get("overall_critique") or "").strip(),
        "design_weaknesses": _string_list(critic.get("design_weaknesses")),
        "bias_and_confounding_risks": _string_list(critic.get("bias_and_confounding_risks")),
        "feasibility_concerns": _string_list(critic.get("feasibility_concerns")),
        "analysis_plan_concerns": _string_list(critic.get("analysis_plan_concerns")),
        "ethics_privacy_concerns": _string_list(critic.get("ethics_privacy_concerns")),
        "recommended_revisions": _string_list(critic.get("recommended_revisions")),
    }
    return synthesis


def _normalize_report_output(
    output: dict[str, Any],
    *,
    source_content: str,
    planner_output: dict[str, Any],
    report_type: str,
    evidence_status: str,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    output["report_type"] = _allowed_value(
        output.get("report_type") or planner_output.get("report_type") or report_type,
        allowed=REPORT_TYPES,
        fallback=_report_type_fallback(report_type),
    )
    output["evidence_status"] = evidence_status
    output.pop("sources_used", None)
    output.pop("references_or_sources_used", None)
    output["report_title"] = str(output.get("report_title") or "Untitled research report").strip()
    output["executive_summary"] = str(output.get("executive_summary") or "").strip()
    output["background"] = str(output.get("background") or "").strip()
    output["research_gap"] = str(output.get("research_gap") or "").strip()
    output["objective"] = str(
        output.get("objective") or planner_output.get("report_goal") or ""
    ).strip()
    output["hypothesis_or_research_question"] = str(
        output.get("hypothesis_or_research_question") or source_content[:500]
    ).strip()
    output["methods_or_study_design"] = str(output.get("methods_or_study_design") or "").strip()
    output["evidence_summary"] = str(output.get("evidence_summary") or "").strip()
    output["novelty_summary"] = str(output.get("novelty_summary") or "").strip()
    output["expected_contribution"] = str(output.get("expected_contribution") or "").strip()
    output["limitations"] = _string_list(output.get("limitations"))
    output["ethical_or_privacy_notes"] = _string_list(output.get("ethical_or_privacy_notes"))
    output["next_steps"] = _string_list(output.get("next_steps")) or [
        "Review the draft with the research team.",
        "Verify evidence, methods, ethics, and feasibility details.",
        "Revise into the target institutional or journal format.",
    ]
    output.setdefault("overall_limitations", [])
    if not evidence_items or evidence_status == "no_external_evidence_found":
        output["overall_limitations"].extend(
            [
                (
                    "No source-linked external evidence was returned; references were unavailable "
                    "from the current search."
                ),
                (
                    "The report draft depends on explicit assumptions and requires source "
                    "verification, expert review, and validation before reuse."
                ),
            ]
        )
    return _sanitize_unapproved_source_claims(output, evidence_items=evidence_items)


def _report_type_fallback(report_type: str) -> str:
    return report_type if report_type in REPORT_TYPES else "research_proposal"


def _apply_report_critic(
    synthesis: dict[str, Any],
    critic: dict[str, Any],
    *,
    evidence_items: list[ExternalEvidenceItem],
) -> dict[str, Any]:
    critic = _sanitize_unapproved_source_claims(critic, evidence_items=evidence_items)
    synthesis["critic_review"] = {
        "overall_critique": str(critic.get("overall_critique") or "").strip(),
        "clarity_issues": _string_list(critic.get("clarity_issues")),
        "scientific_strength_issues": _string_list(critic.get("scientific_strength_issues")),
        "missing_sections": _string_list(critic.get("missing_sections")),
        "overclaim_risks": _string_list(critic.get("overclaim_risks")),
        "recommended_revisions": _string_list(critic.get("recommended_revisions")),
    }
    return synthesis


def _normalize_dataset_output(
    output: dict[str, Any],
    *,
    dataset_profile: dict[str, Any],
) -> dict[str, Any]:
    output["dataset_overview"] = str(output.get("dataset_overview") or "").strip() or (
        f"Profiled dataset with {dataset_profile.get('row_count')} rows and "
        f"{dataset_profile.get('column_count')} columns."
    )
    output["data_quality_summary"] = str(output.get("data_quality_summary") or "").strip()
    output["important_columns"] = _string_list(output.get("important_columns"))
    output["missingness_concerns"] = _string_list(output.get("missingness_concerns"))
    output["outlier_concerns"] = _string_list(output.get("outlier_concerns"))
    output["possible_research_questions"] = _string_list(output.get("possible_research_questions"))
    output["suggested_analyses"] = _string_list(output.get("suggested_analyses"))
    output["variables_to_clean_or_transform"] = _string_list(
        output.get("variables_to_clean_or_transform")
    )
    output["limitations"] = _string_list(output.get("limitations"))
    output["limitations"].append(DATASET_PROFILE_LIMITATION)
    output["next_steps"] = _string_list(output.get("next_steps")) or [
        "Confirm the data dictionary and permitted research use.",
        "Clean missing values, coding inconsistencies, and outlier handling decisions.",
        "Run prespecified descriptive/statistical analyses before making relationship claims.",
    ]
    output["profile_summary"] = {
        "row_count": dataset_profile.get("row_count"),
        "column_count": dataset_profile.get("column_count"),
        "duplicate_row_count": dataset_profile.get("duplicate_row_count"),
        "raw_rows_included": False,
    }
    return _sanitize_unapproved_source_claims(output, evidence_items=[])


def _normalize_imaging_output(
    output: dict[str, Any],
    *,
    image_payloads: list[dict[str, Any]],
) -> dict[str, Any]:
    first_image = image_payloads[0] if image_payloads else {}
    normalized = {
        "image_id": first_image.get("image_id"),
        "image_ids": [image_payload.get("image_id") for image_payload in image_payloads],
        "image_quality": _safe_imaging_text(
            output.get("image_quality") or "Image quality requires review."
        ),
        "modality_guess": _safe_imaging_text(output.get("modality_guess") or "uncertain"),
        "visible_observations": _safe_imaging_list(output.get("visible_observations")),
        "possible_research_relevance": _safe_imaging_list(
            output.get("possible_research_relevance")
        ),
        "uncertainty_notes": _safe_imaging_list(output.get("uncertainty_notes")),
        "limitations": _safe_imaging_list(output.get("limitations")),
        "suggested_review_points": _safe_imaging_list(output.get("suggested_review_points")),
        "cannot_determine": _safe_imaging_list(output.get("cannot_determine")),
        "image_metadata": {
            "images": [
                {
                    "mime": image_payload.get("mime"),
                    "filename": image_payload.get("metadata", {}).get("filename"),
                    "size_bytes": image_payload.get("metadata", {}).get("size_bytes"),
                }
                for image_payload in image_payloads
            ],
            "raw_image_bytes_included": False,
        },
    }
    normalized["limitations"].append(IMAGING_LIMITATION)
    if not normalized["uncertainty_notes"]:
        normalized["uncertainty_notes"] = [
            "Interpretation is uncertain and requires clinician review."
        ]
    if not normalized["cannot_determine"]:
        normalized["cannot_determine"] = [
            "A diagnostic conclusion, person-specific condition, and care plan cannot be "
            "determined from this tool."
        ]
    return _sanitize_unapproved_source_claims(normalized, evidence_items=[])


def _normalize_pdf_output(
    output: dict[str, Any],
    *,
    pdf_payloads: list[dict[str, Any]],
) -> dict[str, Any]:
    filenames = [str(pdf.get("filename") or "document.pdf") for pdf in pdf_payloads]
    normalized = {
        "document_summary": str(output.get("document_summary") or "").strip(),
        "key_claims": _string_list(output.get("key_claims")),
        "methods_or_context": str(output.get("methods_or_context") or "").strip(),
        "important_findings": _string_list(output.get("important_findings")),
        "limitations": _string_list(output.get("limitations")),
        "relevance_to_diabetes_research": _string_list(
            output.get("relevance_to_diabetes_research")
        ),
        "possible_follow_up_questions": _string_list(output.get("possible_follow_up_questions")),
        "safety_or_uncertainty_notes": _string_list(output.get("safety_or_uncertainty_notes")),
        "file_names": filenames,
        "file_count": len(filenames),
        "raw_file_contents_logged": False,
    }
    if not normalized["document_summary"]:
        normalized["document_summary"] = "No reliable document summary was returned."
    normalized["limitations"].append(PDF_LIMITATION)
    if not normalized["safety_or_uncertainty_notes"]:
        normalized["safety_or_uncertainty_notes"] = [
            "Direct PDF analysis may be incomplete and should be checked against the source files."
        ]
    return _sanitize_unapproved_source_claims(normalized, evidence_items=[])


def _normalize_combined_attachment_output(
    output: dict[str, Any],
    *,
    attachment_payload: dict[str, Any],
) -> dict[str, Any]:
    metadata = _combined_attachment_metadata(attachment_payload)
    normalized = {
        "attachments_analyzed": output.get("attachments_analyzed") or metadata,
        "overall_summary": str(output.get("overall_summary") or "").strip(),
        "key_findings_by_attachment": _normalize_named_findings(
            output.get("key_findings_by_attachment")
        ),
        "cross_attachment_connections": _string_list(
            output.get("cross_attachment_connections")
        ),
        "research_hypotheses": _string_list(output.get("research_hypotheses")),
        "evidence_or_visual_support": _string_list(output.get("evidence_or_visual_support")),
        "contradictions_or_uncertainties": _string_list(
            output.get("contradictions_or_uncertainties")
        ),
        "limitations": _string_list(output.get("limitations")),
        "suggested_next_steps": _string_list(output.get("suggested_next_steps")),
        "raw_dataset_rows_included": False,
    }
    if not normalized["overall_summary"]:
        normalized["overall_summary"] = "No reliable combined summary was returned."
    normalized["limitations"].append(COMBINED_ATTACHMENT_LIMITATION)
    return _sanitize_unapproved_source_claims(normalized, evidence_items=[])


def _combined_attachment_metadata(attachment_payload: dict[str, Any]) -> dict[str, Any]:
    return {
        "pdfs": [
            {
                "file_id": pdf.get("file_id"),
                "filename": pdf.get("filename"),
                "mime": pdf.get("mime"),
                "size_bytes": pdf.get("size_bytes"),
            }
            for pdf in attachment_payload.get("pdfs", [])
        ],
        "images": [
            {
                "image_id": image.get("image_id"),
                "file_id": image.get("file_id"),
                "filename": image.get("metadata", {}).get("filename"),
                "mime": image.get("mime"),
                "size_bytes": image.get("metadata", {}).get("size_bytes"),
            }
            for image in attachment_payload.get("images", [])
        ],
        "datasets": [
            {
                "dataset_id": dataset.get("dataset_id"),
                "file_id": dataset.get("file_id"),
                "filename": dataset.get("filename"),
                "row_count": dataset.get("profile", {}).get("row_count"),
                "column_count": dataset.get("profile", {}).get("column_count"),
                "raw_rows_included": False,
            }
            for dataset in attachment_payload.get("datasets", [])
        ],
    }


def _normalize_named_findings(value: Any) -> list[dict[str, str]]:
    if not isinstance(value, list):
        return []
    findings: list[dict[str, str]] = []
    for item in value:
        if not isinstance(item, dict):
            continue
        attachment = str(item.get("attachment") or item.get("filename") or "attachment").strip()
        finding = str(item.get("finding") or item.get("summary") or "").strip()
        if attachment and finding:
            findings.append({"attachment": attachment, "finding": finding})
    return findings


def _safe_imaging_list(value: Any) -> list[str]:
    return [_safe_imaging_text(item) for item in _string_list(value)]


def _safe_imaging_text(value: Any) -> str:
    text = str(value or "").strip()
    replacements: list[tuple[re.Pattern[str], str]] = [
        (re.compile(r"\bfinal diagnosis\b", re.IGNORECASE), "diagnostic conclusion"),
        (re.compile(r"\b(the )?patient has\b", re.IGNORECASE), "the image may show"),
        (re.compile(r"\bstart treatment\b", re.IGNORECASE), "requires clinician review"),
        (
            re.compile(r"\btreat with\b", re.IGNORECASE),
            "requires clinician review; no management recommendation is provided",
        ),
        (
            re.compile(r"\brecommend treatment\b", re.IGNORECASE),
            "recommend clinician review",
        ),
        (re.compile(r"\bno clinician needed\b", re.IGNORECASE), "requires clinician review"),
        (
            re.compile(r"\bclinician (review )?(is )?not needed\b", re.IGNORECASE),
            "requires clinician review",
        ),
        (re.compile(r"\bdiagnosis is\b", re.IGNORECASE), "possible observation is"),
        (re.compile(r"\bdiagnostic of\b", re.IGNORECASE), "possibly consistent with"),
    ]
    for pattern, replacement in replacements:
        text = pattern.sub(replacement, text)
    return text


def _apply_dataset_critic(synthesis: dict[str, Any], critic: dict[str, Any]) -> dict[str, Any]:
    critic = _sanitize_unapproved_source_claims(critic, evidence_items=[])
    synthesis["critic_review"] = {
        "overall_critique": str(critic.get("overall_critique") or "").strip(),
        "data_quality_risks": _string_list(critic.get("data_quality_risks")),
        "overclaim_risks": _string_list(critic.get("overclaim_risks")),
        "missing_metadata": _string_list(critic.get("missing_metadata")),
        "recommended_revisions": _string_list(critic.get("recommended_revisions")),
    }
    return synthesis


def _evidence_query(prompt: str, planner_output: dict[str, Any]) -> str:
    queries = []
    for key in ("evidence_queries", "trial_queries", "stub_evidence_queries"):
        value = planner_output.get(key)
        if isinstance(value, list):
            queries.extend(value)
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
            **{result.source_type: len(result.items) for result in results},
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
                evidence_tier=item.get("evidence_tier") or "mechanism_evidence",
                species_context=item.get("species_context") or "unknown",
                translation_limitation=item.get("translation_limitation"),
                imaging_source_type=item.get("imaging_source_type"),
                dataset_reuse_opportunity=item.get("dataset_reuse_opportunity"),
                access_notes=item.get("access_notes"),
                license_notes=item.get("license_notes"),
            )
        )
    return items


def _sanitize_unapproved_source_claims(
    value: Any, *, evidence_items: list[ExternalEvidenceItem]
) -> Any:
    allowed_claims = _allowed_source_claims(evidence_items)
    return _remove_citation_like_claims(value, allowed_claims=allowed_claims)


def _allowed_source_claims(evidence_items: list[ExternalEvidenceItem]) -> set[str]:
    allowed: set[str] = set()
    for item in evidence_items:
        allowed.add(_normalize_claim(item.source_key))
    return allowed


def _validated_source_ids(value: Any, *, evidence_items: list[ExternalEvidenceItem]) -> list[str]:
    allowed_source_ids = {item.source_key for item in evidence_items}
    if not isinstance(value, list):
        return []
    return [
        source_id for source_id in (str(item) for item in value) if source_id in allowed_source_ids
    ]


def _validated_string_ids(value: Any, *, allowed_ids: set[str]) -> list[str]:
    if not isinstance(value, list):
        return []
    return [item_id for item_id in (str(item) for item in value) if item_id in allowed_ids]


def _allowed_value(value: Any, *, allowed: set[str], fallback: str) -> str:
    candidate = str(value or "").strip()
    return candidate if candidate in allowed else fallback


def _bounded_speculative_level(value: str, *, creativity_level: str) -> str:
    if creativity_level == "conservative" and value == "high":
        return "medium"
    if creativity_level == "wild":
        return value
    return value


def _string_list(value: Any) -> list[str]:
    if not isinstance(value, list):
        return []
    return [str(item).strip() for item in value if str(item).strip()]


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
        return [_remove_citation_like_claims(item, allowed_claims=allowed_claims) for item in value]
    if isinstance(value, str):
        cleaned = value
        for pattern in CITATION_LIKE_PATTERNS:
            cleaned = pattern.sub(
                lambda match: (
                    match.group(0)
                    if _normalize_claim(match.group(0)) in allowed_claims
                    else CITATION_REPLACEMENT
                ),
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
        return (
            "No useful external evidence sources were returned; hypotheses are research ideas only."
        )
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
        "### Evidence-Backed Findings",
        *_render_evidence_backed_claims(output.get("evidence_backed_claims", [])),
        "",
        "### Evidence Ledger",
        *_render_evidence_ledger(output.get("evidence_ledger", [])),
        "",
        "### Mechanism Map",
        *_render_mechanism_map(output.get("mechanism_map", [])),
        "",
        "### Mechanistic Leaps",
        *_render_mechanistic_leaps(output.get("mechanistic_leaps", [])),
        "",
        "### Cross-Domain Connections",
        *_render_cross_domain_connections(output.get("cross_domain_connections", [])),
        "",
        "### Research Reasoning",
        *_render_ai_generated_reasoning(output.get("ai_generated_reasoning", [])),
        "",
        "### Hypothesis Candidates",
    ]
    for index, hypothesis in enumerate(output.get("generated_hypotheses", []), start=1):
        if not isinstance(hypothesis, dict):
            continue
        lines.extend(
            [
                "",
                f"#### {index}. {hypothesis.get('short_title', 'Untitled hypothesis')}",
                f"- Hypothesis: {hypothesis.get('hypothesis', '')}",
                f"- Type: {hypothesis.get('hypothesis_type', 'speculative_testable')}",
                f"- Evidence relationship: {hypothesis.get('evidence_relationship', '')}",
                f"- Why it matters: {hypothesis.get('why_it_matters', '')}",
                f"- Possible mechanism: {hypothesis.get('possible_mechanism', '')}",
                f"- What makes it interesting: {hypothesis.get('what_makes_it_interesting', '')}",
                f"- Novelty angle: {hypothesis.get('novelty_angle', '')}",
                (
                    "- Scores: "
                    f"novelty {hypothesis.get('novelty_score', '')}, "
                    f"impact {hypothesis.get('impact_score', '')}, "
                    f"feasibility {hypothesis.get('feasibility_score', '')}, "
                    f"testability {hypothesis.get('testability_score', '')}, "
                    f"Dasman fit {hypothesis.get('dasman_fit_score', '')}"
                ),
                f"- Novelty reason: {hypothesis.get('novelty_reason', '')}",
                f"- Impact reason: {hypothesis.get('impact_reason', '')}",
                f"- Feasibility reason: {hypothesis.get('feasibility_reason', '')}",
                f"- Testability reason: {hypothesis.get('testability_reason', '')}",
                f"- Dasman fit reason: {hypothesis.get('dasman_fit_reason', '')}",
                f"- Falsification test: {hypothesis.get('falsification_test', '')}",
                f"- Validation path: {hypothesis.get('validation_path', '')}",
                f"- Minimum viable dataset: {hypothesis.get('minimum_viable_dataset', '')}",
                f"- Evidence strength: {hypothesis.get('evidence_strength', '')}",
                f"- Evidence reason: {hypothesis.get('evidence_reason', '')}",
                (
                    "- Supporting source IDs: "
                    f"{', '.join(map(str, hypothesis.get('supporting_source_ids', []))) or 'none'}"
                ),
                (
                    "- AI reasoning IDs: "
                    f"{', '.join(map(str, hypothesis.get('ai_reasoning_ids', []))) or 'none'}"
                ),
                f"- Required data: {', '.join(map(str, hypothesis.get('required_data', [])))}",
                f"- Confounders: {', '.join(map(str, hypothesis.get('confounders', [])))}",
                f"- Next experiment: {hypothesis.get('next_experiment', '')}",
                f"- Critic review: {hypothesis.get('critic_review', '')}",
                f"- Validation needed: {hypothesis.get('validation_needed', '')}",
            ]
        )
    lines.extend(
        [
            "",
            "### Speculative but Testable Directions",
            *_render_speculative_testable_hypotheses(
                output.get("speculative_testable_hypotheses", [])
            ),
            "",
            "### Negative-Space Gaps",
            *_render_negative_space_gaps(output.get("negative_space_gaps", [])),
            "",
            "### Validation Ladder",
            *_render_validation_ladder(output.get("validation_ladder", [])),
            "",
            "### Falsification Tests",
            *_render_falsification_tests(output.get("falsification_tests", [])),
            "",
            "### Translation Path",
            *_render_translation_path(output.get("translation_path", {})),
            "",
            "### GCC / Kuwait Opportunity",
            *_render_gcc_kuwait_opportunity_discovery(output.get("gcc_kuwait_opportunity", {})),
            "",
            "### Missing Evidence / Open Gaps",
            *_render_missing_evidence(output.get("unsupported_or_missing_evidence", [])),
            "",
            "### Strongest Research Direction",
            *_render_research_program(output.get("research_program", {})),
            "",
            "### Sources Used",
            *_render_sources(output.get("sources_used", [])),
            "",
            "### Tool Warnings",
            *_render_tool_warnings(
                output.get("tool_warnings", []), evidence_status=evidence_status
            ),
            "",
            "### Overall Limitations",
            *[f"- {item}" for item in output.get("overall_limitations", [])],
            "",
            "### Suggested Next Steps",
            *[f"- {item}" for item in output.get("suggested_next_steps", [])],
        ]
    )
    return "\n".join(lines)


def render_novelty_markdown(output: dict[str, Any]) -> str:
    evidence_status = output.get("evidence_status", "unknown")
    recommendation = output.get("final_recommendation", {})
    lines = [
        "## Novelty Radar Result",
        "",
        f"**Evidence status:** {evidence_status}",
        f"**Novelty mode:** {_novelty_mode_label(str(output.get('strictness_level') or ''))}",
        "",
        f"**Idea interpretation:** {output.get('idea_interpretation', '')}",
        "",
        "### Extracted Concepts",
        *_render_concepts(output.get("extracted_concepts", {})),
        "",
        "### Novelty Assessment",
        f"- Score: {output.get('novelty_score', '')}/5",
        f"- Level: {output.get('novelty_level', '')}",
        f"- Reason: {output.get('novelty_reason', '')}",
        "",
        "### Similar Existing Work",
        *_render_similar_work(output.get("similar_existing_work", [])),
        "",
        "### Underexplored Gaps",
        *_render_novelty_gaps(output.get("underexplored_gaps", [])),
        "",
        "### GCC / Kuwait Gap",
        *_render_gcc_gap(output.get("gcc_kuwait_gap", {})),
        "",
        "### Clinical Trials Overlap",
        *_render_trial_overlap(output.get("clinical_trials_overlap", {})),
        "",
        "### Suggested Novel Angles",
        *_render_suggested_angles(output.get("suggested_novel_angles", [])),
        "",
        "### Final Recommendation",
        f"- Recommendation: {recommendation.get('recommendation', '')}",
        f"- Reason: {recommendation.get('reason', '')}",
        "",
        "### Critic Review",
        *_render_novelty_critic(output.get("critic_review", {})),
        "",
        "### Sources Used",
        *_render_sources(output.get("sources_used", [])),
        "",
        "### Tool Warnings",
        *_render_tool_warnings(output.get("tool_warnings", []), evidence_status=evidence_status),
        "",
        "### Overall Limitations",
        *[f"- {item}" for item in output.get("overall_limitations", [])],
    ]
    return "\n".join(lines)


def render_literature_markdown(output: dict[str, Any]) -> str:
    evidence_status = output.get("evidence_status", "unknown")
    lines = [
        "## Literature Intelligence Brief",
        "",
        f"**Evidence status:** {evidence_status}",
        f"**Focus area:** {output.get('focus_area', '')}",
        "",
        "### Question Interpretation",
        output.get("question_interpretation", ""),
        "",
        "### Search Strategy",
        *_render_literature_search_strategy(output.get("search_strategy", {})),
        "",
        "### Key Themes",
        *_render_literature_items(
            output.get("key_themes", []),
            primary_field="theme",
            secondary_fields=("summary",),
        ),
        "",
        "### Important Papers Or Trials",
        *_render_literature_items(
            output.get("important_papers_or_trials", []),
            primary_field="summary",
            secondary_fields=("why_it_matters",),
        ),
        "",
        "### Agreements In Literature",
        *_render_literature_items(
            output.get("agreements_in_literature", []),
            primary_field="point",
            secondary_fields=(),
        ),
        "",
        "### Contradictions Or Uncertainties",
        *_render_literature_items(
            output.get("contradictions_or_uncertainties", []),
            primary_field="issue",
            secondary_fields=("competing_views",),
        ),
        "",
        "### Research Gaps",
        *_render_literature_items(
            output.get("research_gaps", []),
            primary_field="gap",
            secondary_fields=("why_it_matters",),
        ),
        "",
        "### GCC / Kuwait Relevance",
        *_render_gcc_gap(output.get("gcc_kuwait_relevance", {})),
        "",
        "### Clinical Trials Landscape",
        *_render_literature_trials_landscape(output.get("clinical_trials_landscape", {})),
        "",
        "### Suggested Follow-Up Questions",
        *[f"- {item}" for item in output.get("suggested_follow_up_questions", [])],
        "",
        "### Recommended Next Steps",
        *[f"- {item}" for item in output.get("recommended_next_steps", [])],
        "",
        "### Critic Review",
        *_render_literature_critic(output.get("critic_review", {})),
        "",
        "### Safety Review",
        *_render_safety_review(output.get("safety_review", {})),
        "",
        "### Sources Used",
        *_render_sources(output.get("sources_used", [])),
        "",
        "### Tool Warnings",
        *_render_tool_warnings(output.get("tool_warnings", []), evidence_status=evidence_status),
        "",
        "### Overall Limitations",
        *[f"- {item}" for item in output.get("overall_limitations", [])],
    ]
    return "\n".join(lines)


def render_experiment_markdown(output: dict[str, Any]) -> str:
    evidence_status = output.get("evidence_status", "unknown")
    lines = [
        "## Experiment Designer Result",
        "",
        f"**Evidence status:** {evidence_status}",
        f"**Study design type:** {output.get('study_design_type', '')}",
        "",
        f"**Study title:** {output.get('study_title', '')}",
        f"**Research question:** {output.get('research_question', '')}",
        f"**Hypothesis:** {output.get('hypothesis', '')}",
        "",
        "### Background Rationale",
        output.get("background_rationale", ""),
        "",
        "### Population And Criteria",
        f"- Target population: {output.get('target_population', '')}",
        *_render_list("Inclusion", output.get("inclusion_criteria", [])),
        *_render_list("Exclusion", output.get("exclusion_criteria", [])),
        "",
        "### Exposure, Comparator, Outcomes",
        f"- Exposure/intervention: {output.get('exposure_or_intervention', '')}",
        f"- Comparator/control: {output.get('comparator_or_control', '')}",
        f"- Primary outcome: {output.get('primary_outcome', '')}",
        *_render_list("Secondary outcomes", output.get("secondary_outcomes", [])),
        "",
        "### Variables To Collect",
        *_render_variables(output.get("variables_to_collect", [])),
        "",
        "### Confounders To Control",
        *_render_confounders(output.get("confounders_to_control", [])),
        "",
        "### Methods Plan",
        f"- Data collection: {output.get('data_collection_plan', '')}",
        f"- Sample size: {output.get('sample_size_considerations', '')}",
        f"- Statistical analysis: {output.get('statistical_analysis_plan', '')}",
        "",
        "### Risks, Ethics, Contribution",
        *_render_list("Feasibility risks", output.get("feasibility_risks", [])),
        *_render_list("Ethical/privacy notes", output.get("ethical_privacy_notes", [])),
        f"- Expected contribution: {output.get('expected_contribution', '')}",
        f"- Publication angle: {output.get('publication_angle', '')}",
        *_render_list("Limitations", output.get("limitations", [])),
        *_render_list("Next steps", output.get("next_steps", [])),
        "",
        "### Evidence-Backed Design Notes",
        *_render_design_notes(output.get("evidence_backed_design_notes", [])),
        "",
        "### AI-Generated Design Reasoning",
        *_render_ai_design_reasoning(output.get("ai_generated_design_reasoning", [])),
        "",
        "### Critic Review",
        *_render_experiment_critic(output.get("critic_review", {})),
        "",
        "### Safety Review",
        *_render_safety_review(output.get("safety_review", {})),
        "",
        "### Sources Used",
        *_render_sources(output.get("sources_used", [])),
        "",
        "### Tool Warnings",
        *_render_tool_warnings(output.get("tool_warnings", []), evidence_status=evidence_status),
        "",
        "### Overall Limitations",
        *[f"- {item}" for item in output.get("overall_limitations", [])],
    ]
    return "\n".join(lines)


def render_report_markdown(output: dict[str, Any]) -> str:
    evidence_status = output.get("evidence_status", "unknown")
    lines = [
        "## Report Builder Result",
        "",
        f"**Report type:** {output.get('report_type', '')}",
        f"**Evidence status:** {evidence_status}",
        "",
        f"# {output.get('report_title', 'Untitled research report')}",
        "",
        "### Executive Summary",
        output.get("executive_summary", ""),
        "",
        "### Background",
        output.get("background", ""),
        "",
        "### Research Gap",
        output.get("research_gap", ""),
        "",
        "### Objective",
        output.get("objective", ""),
        "",
        "### Hypothesis Or Research Question",
        output.get("hypothesis_or_research_question", ""),
        "",
        "### Methods Or Study Design",
        output.get("methods_or_study_design", ""),
        "",
        "### Evidence Summary",
        output.get("evidence_summary", ""),
        "",
        "### Novelty Summary",
        output.get("novelty_summary", ""),
        "",
        "### Expected Contribution",
        output.get("expected_contribution", ""),
        "",
        "### Limitations",
        *[f"- {item}" for item in output.get("limitations", [])],
        "",
        "### Ethical Or Privacy Notes",
        *[f"- {item}" for item in output.get("ethical_or_privacy_notes", [])],
        "",
        "### Next Steps",
        *[f"- {item}" for item in output.get("next_steps", [])],
        "",
        "### Critic Review",
        *_render_report_critic(output.get("critic_review", {})),
        "",
        "### Safety Review",
        *_render_safety_review(output.get("safety_review", {})),
        "",
        "### References Or Sources Used",
        *_render_sources(output.get("references_or_sources_used", [])),
        "",
        "### Tool Warnings",
        *_render_tool_warnings(output.get("tool_warnings", []), evidence_status=evidence_status),
        "",
        "### Overall Limitations",
        *[f"- {item}" for item in output.get("overall_limitations", [])],
    ]
    return "\n".join(lines)


def render_dataset_markdown(output: dict[str, Any]) -> str:
    lines = [
        "## Dataset Explorer Result",
        "",
        "**Phase 3A scope:** profiling and suggested analysis only. This is not causal proof, "
        "clinical validation, or patient-specific interpretation.",
        "",
        "### Dataset Overview",
        output.get("dataset_overview", ""),
        "",
        "### Data Quality Summary",
        output.get("data_quality_summary", ""),
        "",
        "### Important Columns",
        *[f"- {item}" for item in output.get("important_columns", [])],
        "",
        "### Missingness Concerns",
        *[f"- {item}" for item in output.get("missingness_concerns", [])],
        "",
        "### Outlier Concerns",
        *[f"- {item}" for item in output.get("outlier_concerns", [])],
        "",
        "### Possible Research Questions",
        *[f"- {item}" for item in output.get("possible_research_questions", [])],
        "",
        "### Suggested Analyses",
        *[f"- {item}" for item in output.get("suggested_analyses", [])],
        "",
        "### Variables To Clean Or Transform",
        *[f"- {item}" for item in output.get("variables_to_clean_or_transform", [])],
        "",
        "### Limitations",
        *[f"- {item}" for item in output.get("limitations", [])],
        "",
        "### Next Steps",
        *[f"- {item}" for item in output.get("next_steps", [])],
        "",
        "### Critic Review",
        *_render_dataset_critic(output.get("critic_review", {})),
        "",
        "### Safety Review",
        *_render_safety_review(output.get("safety_review", {})),
    ]
    return "\n".join(lines)


def render_imaging_markdown(output: dict[str, Any]) -> str:
    lines = [
        "## Imaging Assistant Result",
        "",
        (
            "**Phase 4A scope:** research/clinical-support visual observations only. "
            "This is not a diagnostic conclusion, treatment recommendation, or patient-specific "
            "conclusion."
        ),
        "",
        "### Image Quality",
        output.get("image_quality", ""),
        "",
        "### Modality Guess",
        output.get("modality_guess", ""),
        "",
        "### Visible Observations",
        *[f"- {item}" for item in output.get("visible_observations", [])],
        "",
        "### Possible Research Relevance",
        *[f"- {item}" for item in output.get("possible_research_relevance", [])],
        "",
        "### Uncertainty Notes",
        *[f"- {item}" for item in output.get("uncertainty_notes", [])],
        "",
        "### Limitations",
        *[f"- {item}" for item in output.get("limitations", [])],
        "",
        "### Suggested Review Points",
        *[f"- {item}" for item in output.get("suggested_review_points", [])],
        "",
        "### Cannot Determine",
        *[f"- {item}" for item in output.get("cannot_determine", [])],
        "",
        "### Safety Review",
        *_render_safety_review(output.get("safety_review", {})),
    ]
    return "\n".join(lines)


def render_pdf_markdown(output: dict[str, Any]) -> str:
    lines = [
        "## File Intelligence Result",
        "",
        "### Files",
        *[f"- {item}" for item in output.get("file_names", [])],
        "",
        "### Document Summary",
        output.get("document_summary", ""),
        "",
        "### Key Claims",
        *[f"- {item}" for item in output.get("key_claims", [])],
        "",
        "### Methods or Context",
        output.get("methods_or_context", ""),
        "",
        "### Important Findings",
        *[f"- {item}" for item in output.get("important_findings", [])],
        "",
        "### Relevance to Diabetes Research",
        *[f"- {item}" for item in output.get("relevance_to_diabetes_research", [])],
        "",
        "### Possible Follow-up Questions",
        *[f"- {item}" for item in output.get("possible_follow_up_questions", [])],
        "",
        "### Limitations",
        *[f"- {item}" for item in output.get("limitations", [])],
        "",
        "### Safety or Uncertainty Notes",
        *[f"- {item}" for item in output.get("safety_or_uncertainty_notes", [])],
        "",
        "### Safety Review",
        *_render_safety_review(output.get("safety_review", {})),
    ]
    return "\n".join(lines)


def render_combined_attachment_markdown(output: dict[str, Any]) -> str:
    findings = output.get("key_findings_by_attachment", [])
    lines = [
        "## Combined Attachment Intelligence Result",
        "",
        "### Overall Summary",
        output.get("overall_summary", ""),
        "",
        "### Key Findings by Attachment",
        *[
            f"- {item.get('attachment', 'attachment')}: {item.get('finding', '')}"
            for item in findings
            if isinstance(item, dict)
        ],
        "",
        "### Cross-attachment Connections",
        *[f"- {item}" for item in output.get("cross_attachment_connections", [])],
        "",
        "### Research Hypotheses",
        *[f"- {item}" for item in output.get("research_hypotheses", [])],
        "",
        "### Evidence or Visual Support",
        *[f"- {item}" for item in output.get("evidence_or_visual_support", [])],
        "",
        "### Contradictions or Uncertainties",
        *[f"- {item}" for item in output.get("contradictions_or_uncertainties", [])],
        "",
        "### Limitations",
        *[f"- {item}" for item in output.get("limitations", [])],
        "",
        "### Suggested Next Steps",
        *[f"- {item}" for item in output.get("suggested_next_steps", [])],
        "",
        "### Safety Review",
        *_render_safety_review(output.get("safety_review", {})),
    ]
    return "\n".join(lines)


def _render_list(label: str, items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return [f"- {label}: none specified"]
    return [f"- {label}: {', '.join(map(str, items))}"]


def _render_variables(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No variables specified."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(
            "- "
            f"{item.get('variable', '')} "
            f"({item.get('type', '')}): {item.get('reason_needed', '')}"
        )
    return lines or ["- No variables specified."]


def _render_confounders(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No confounders specified."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(
            "- "
            f"{item.get('confounder', '')}: {item.get('why_it_matters', '')} "
            f"Control: {item.get('how_to_control', '')}"
        )
    return lines or ["- No confounders specified."]


def _render_design_notes(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No source-linked design notes were produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(
            "- "
            f"{item.get('note', '')} "
            f"(source_ids: {', '.join(map(str, item.get('source_ids', [])))})"
        )
    return lines or ["- No source-linked design notes were produced."]


def _render_ai_design_reasoning(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No AI-generated design reasoning was produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.extend(
            [
                (
                    "- "
                    f"{item.get('idea', '')} "
                    f"(speculative level: {item.get('speculative_level', '')})"
                ),
                f"  Expert review needed: {item.get('validation_needed', '')}",
            ]
        )
    return lines or ["- No AI-generated design reasoning was produced."]


def _render_experiment_critic(critic: Any) -> list[str]:
    if not isinstance(critic, dict) or not critic:
        return ["- No critic review was produced."]
    lines = [f"- Overall critique: {critic.get('overall_critique', '')}"]
    for key, label in [
        ("design_weaknesses", "Design weaknesses"),
        ("bias_and_confounding_risks", "Bias/confounding risks"),
        ("feasibility_concerns", "Feasibility concerns"),
        ("analysis_plan_concerns", "Analysis concerns"),
        ("ethics_privacy_concerns", "Ethics/privacy concerns"),
        ("recommended_revisions", "Recommended revisions"),
    ]:
        values = critic.get(key, [])
        if isinstance(values, list) and values:
            lines.append(f"- {label}: {', '.join(map(str, values))}")
    return lines


def _render_report_critic(critic: Any) -> list[str]:
    if not isinstance(critic, dict) or not critic:
        return ["- No critic review was produced."]
    lines = [f"- Overall critique: {critic.get('overall_critique', '')}"]
    for key, label in [
        ("clarity_issues", "Clarity issues"),
        ("scientific_strength_issues", "Scientific strength issues"),
        ("missing_sections", "Missing sections"),
        ("overclaim_risks", "Overclaim risks"),
        ("recommended_revisions", "Recommended revisions"),
    ]:
        values = critic.get(key, [])
        if isinstance(values, list) and values:
            lines.append(f"- {label}: {', '.join(map(str, values))}")
    return lines


def _render_dataset_critic(critic: Any) -> list[str]:
    if not isinstance(critic, dict) or not critic:
        return ["- No critic review was produced."]
    lines = [f"- Overall critique: {critic.get('overall_critique', '')}"]
    for key, label in [
        ("data_quality_risks", "Data quality risks"),
        ("overclaim_risks", "Overclaim risks"),
        ("missing_metadata", "Missing metadata"),
        ("recommended_revisions", "Recommended revisions"),
    ]:
        values = critic.get(key, [])
        if isinstance(values, list) and values:
            lines.append(f"- {label}: {', '.join(map(str, values))}")
    return lines


def _render_safety_review(review: Any) -> list[str]:
    if not isinstance(review, dict) or not review:
        return ["- No safety review was produced."]
    lines = [f"- Research-use note: {review.get('research_use_note', '')}"]
    unsafe_claims = review.get("unsafe_claims", [])
    if isinstance(unsafe_claims, list) and unsafe_claims:
        lines.append(f"- Unsafe claims flagged: {', '.join(map(str, unsafe_claims))}")
    uncertainty_labels = review.get("required_uncertainty_labels", [])
    if isinstance(uncertainty_labels, list) and uncertainty_labels:
        lines.append(f"- Required uncertainty labels: {', '.join(map(str, uncertainty_labels))}")
    if "approved_for_research_discussion" in review:
        lines.append(
            "- Approved for research discussion: "
            f"{bool(review.get('approved_for_research_discussion'))}"
        )
    return lines


def _novelty_mode_label(value: str) -> str:
    labels = {
        "conservative": "Strict novelty check",
        "balanced": "Balanced",
        "wild": "Creative refinement",
    }
    return labels.get(value, value)


def _render_concepts(concepts: Any) -> list[str]:
    if not isinstance(concepts, dict) or not concepts:
        return ["- No concepts were extracted."]
    labels = [
        ("Population", "population"),
        ("Exposure/intervention", "exposure_or_intervention"),
        ("Outcome", "outcome"),
        ("Disease area", "disease_area"),
        ("Data modality", "data_modality"),
        ("Geography", "geography"),
    ]
    return [f"- {label}: {concepts.get(key, '')}" for label, key in labels]


def _render_similar_work(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No source-linked similar work was identified from returned evidence."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(
            "- "
            f"{item.get('summary', '')} "
            f"(similarity: {item.get('similarity_type', '')}; "
            f"source_ids: {', '.join(map(str, item.get('source_ids', [])))})"
        )
    return lines or ["- No source-linked similar work was identified from returned evidence."]


def _render_novelty_gaps(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No underexplored gaps were explicitly identified."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        source_ids = ", ".join(map(str, item.get("source_ids", []))) or "none"
        lines.append(f"- {item.get('gap', '')} (source_ids: {source_ids})")
        if item.get("why_it_matters"):
            lines.append(f"  Why it matters: {item.get('why_it_matters')}")
    return lines or ["- No underexplored gaps were explicitly identified."]


def _render_gcc_gap(gap: Any) -> list[str]:
    if not isinstance(gap, dict) or not gap:
        return ["- GCC/Kuwait gap status: unclear"]
    return [
        f"- Status: {gap.get('status', 'unclear')}",
        f"- Explanation: {gap.get('explanation', '')}",
        f"- Source IDs: {', '.join(map(str, gap.get('source_ids', []))) or 'none'}",
    ]


def _render_trial_overlap(overlap: Any) -> list[str]:
    if not isinstance(overlap, dict) or not overlap:
        return ["- Clinical trial overlap: none_found"]
    return [
        f"- Status: {overlap.get('status', 'none_found')}",
        (
            "- Matching ClinicalTrials.gov source IDs: "
            f"{', '.join(map(str, overlap.get('matching_trial_source_ids', []))) or 'none'}"
        ),
        f"- Explanation: {overlap.get('explanation', '')}",
    ]


def _render_suggested_angles(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No modified novel angles were suggested."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.extend(
            [
                f"- Modified idea: {item.get('modified_idea', '')}",
                f"  Why more novel: {item.get('why_more_novel', '')}",
                f"  Validation needed: {item.get('validation_needed', '')}",
            ]
        )
    return lines or ["- No modified novel angles were suggested."]


def _render_novelty_critic(critic: Any) -> list[str]:
    if not isinstance(critic, dict) or not critic:
        return ["- No critic review was produced."]
    lines = [f"- Overall critique: {critic.get('overall_critique', '')}"]
    for key, label in [
        ("novelty_overclaim_risks", "Overclaim risks"),
        ("missing_comparisons", "Missing comparisons"),
        ("regional_gap_uncertainties", "Regional gap uncertainties"),
        ("trial_overlap_uncertainties", "Trial overlap uncertainties"),
    ]:
        values = critic.get(key, [])
        if isinstance(values, list) and values:
            lines.append(f"- {label}: {', '.join(map(str, values))}")
    if critic.get("recommended_revision"):
        lines.append(f"- Recommended revision: {critic.get('recommended_revision')}")
    return lines


def _render_literature_search_strategy(strategy: Any) -> list[str]:
    if not isinstance(strategy, dict) or not strategy:
        return ["- No search strategy was produced."]
    return [
        f"- Key concepts: {', '.join(map(str, strategy.get('key_concepts', []))) or 'none'}",
        f"- Query variants: {', '.join(map(str, strategy.get('query_variants', []))) or 'none'}",
        f"- Sources searched: {', '.join(map(str, strategy.get('sources_searched', []))) or 'none'}",
    ]


def _render_literature_items(
    items: Any,
    *,
    primary_field: str,
    secondary_fields: tuple[str, ...],
) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No source-linked items were identified from returned evidence."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        source_ids = ", ".join(map(str, item.get("source_ids", []))) or "none"
        lines.append(f"- {item.get(primary_field, '')} (source_ids: {source_ids})")
        for field in secondary_fields:
            if item.get(field):
                lines.append(f"  {field.replace('_', ' ').title()}: {item.get(field)}")
    return lines or ["- No source-linked items were identified from returned evidence."]


def _render_literature_trials_landscape(landscape: Any) -> list[str]:
    if not isinstance(landscape, dict) or not landscape:
        return ["- No clinical trials landscape was produced."]
    return [
        f"- Summary: {landscape.get('summary', '')}",
        (
            "- ClinicalTrials.gov source IDs: "
            f"{', '.join(map(str, landscape.get('trial_source_ids', []))) or 'none'}"
        ),
    ]


def _render_literature_critic(critic: Any) -> list[str]:
    if not isinstance(critic, dict) or not critic:
        return ["- No critic review was produced."]
    lines = [f"- Overall critique: {critic.get('overall_critique', '')}"]
    for key, label in [
        ("evidence_strength_issues", "Evidence strength issues"),
        ("missing_angles", "Missing angles"),
        ("overclaim_risks", "Overclaim risks"),
        ("recommended_search_revisions", "Recommended search revisions"),
    ]:
        values = critic.get(key, [])
        if isinstance(values, list) and values:
            lines.append(f"- {label}: {', '.join(map(str, values))}")
    return lines


def _render_evidence_backed_claims(claims: Any) -> list[str]:
    if not isinstance(claims, list) or not claims:
        return ["- No evidence-backed claims were produced from returned sources."]
    lines: list[str] = []
    for claim in claims:
        if not isinstance(claim, dict):
            continue
        lines.append(
            "- "
            f"{claim.get('claim', '')} "
            f"(confidence: {claim.get('confidence', 'low')}; "
            f"source_ids: {', '.join(map(str, claim.get('source_ids', [])))})"
        )
        if claim.get("relevance_to_hypothesis"):
            lines.append(f"  Relevance: {claim.get('relevance_to_hypothesis')}")
    return lines or ["- No evidence-backed claims were produced from returned sources."]


def _render_evidence_ledger(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No evidence ledger was produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(
            "- "
            f"{item.get('finding', '')} "
            f"(role: {item.get('evidence_role', '')}; "
            f"confidence: {item.get('confidence', '')}; "
            f"tier: {item.get('evidence_tier', '')}; "
            f"species: {item.get('species_context', '')}; "
            f"source_ids: {', '.join(map(str, item.get('source_ids', [])))})"
        )
        if item.get("what_it_does_not_prove"):
            lines.append(f"  Does not prove: {item.get('what_it_does_not_prove')}")
        if item.get("translation_limitation"):
            lines.append(f"  Translation limitation: {item.get('translation_limitation')}")
        if item.get("dataset_reuse_opportunity"):
            lines.append(f"  Dataset reuse opportunity: {item.get('dataset_reuse_opportunity')}")
        if item.get("imaging_source_type"):
            lines.append(f"  Imaging source type: {item.get('imaging_source_type')}")
    return lines or ["- No evidence ledger was produced."]


def _render_mechanism_map(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No mechanism map was produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(f"- {item.get('mechanism', '')}")
        if item.get("pathway_or_process"):
            lines.append(f"  Pathway/process: {item.get('pathway_or_process')}")
        targets = item.get("relevant_targets_or_genes", [])
        if isinstance(targets, list) and targets:
            lines.append(f"  Targets/genes: {', '.join(map(str, targets))}")
        source_ids = item.get("open_targets_source_ids", [])
        if isinstance(source_ids, list) and source_ids:
            lines.append(f"  Open Targets signals: {', '.join(map(str, source_ids))}")
        if item.get("biomarker_implication"):
            lines.append(f"  Biomarker implication: {item.get('biomarker_implication')}")
        if item.get("translation_limitation"):
            lines.append(f"  Translation limitation: {item.get('translation_limitation')}")
    return lines or ["- No mechanism map was produced."]


def _render_mechanistic_leaps(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No mechanistic leaps were produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(
            "- "
            f"{item.get('leap', '')} "
            f"(type: {item.get('creative_leap_type', '')}; "
            f"speculation: {item.get('speculation_level', '')})"
        )
        if item.get("mechanism_basis"):
            lines.append(f"  Mechanism basis: {item.get('mechanism_basis')}")
        source_ids = item.get("evidence_basis", [])
        if isinstance(source_ids, list) and source_ids:
            lines.append(f"  Evidence basis: {', '.join(map(str, source_ids))}")
        if item.get("falsification_path"):
            lines.append(f"  Falsification path: {item.get('falsification_path')}")
        assumptions = item.get("unresolved_assumptions", [])
        if isinstance(assumptions, list) and assumptions:
            lines.append(f"  Unresolved assumptions: {', '.join(map(str, assumptions))}")
    return lines or ["- No mechanistic leaps were produced."]


def _render_cross_domain_connections(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No cross-domain connections were produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        domains = item.get("domains_connected", [])
        domain_label = f" ({', '.join(map(str, domains))})" if isinstance(domains, list) and domains else ""
        lines.append(f"- {item.get('connection', '')}{domain_label}")
        if item.get("why_it_is_interesting"):
            lines.append(f"  Why interesting: {item.get('why_it_is_interesting')}")
        if item.get("evidence_relationship"):
            lines.append(f"  Evidence relationship: {item.get('evidence_relationship')}")
        if item.get("validation_needed"):
            lines.append(f"  Validation needed: {item.get('validation_needed')}")
    return lines or ["- No cross-domain connections were produced."]


def _render_ai_generated_reasoning(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No research reasoning items were produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.extend(
            [
                (
                    "- "
                    f"{item.get('id', 'reasoning')}: {item.get('idea', '')} "
                    f"(type: {item.get('reasoning_type', '')}; "
                    f"speculative level: {item.get('speculative_level', '')})"
                ),
                f"  Plausibility: {item.get('why_it_is_plausible', '')}",
                f"  Validation: {item.get('what_would_validate_it', '')}",
            ]
        )
    return lines or ["- No research reasoning items were produced."]


def _render_speculative_testable_hypotheses(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No speculative testable directions were produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        direction = item.get("research_direction") or "Speculative direction"
        lines.append(
            f"- {direction}: {item.get('hypothesis', '')} "
            f"(speculation: {item.get('speculation_level', '')}; "
            f"translation stage: {item.get('translation_stage', '')})"
        )
        if item.get("mechanism_basis"):
            lines.append(f"  Mechanism basis: {item.get('mechanism_basis')}")
        if item.get("falsification_test"):
            lines.append(f"  Falsification test: {item.get('falsification_test')}")
        if item.get("validation_path"):
            lines.append(f"  Validation path: {item.get('validation_path')}")
    return lines or ["- No speculative testable directions were produced."]


def _render_negative_space_gaps(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No negative-space gaps were produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(f"- {item.get('gap', '')}")
        if item.get("why_people_may_be_missing_it"):
            lines.append(f"  Why this may be missed: {item.get('why_people_may_be_missing_it')}")
        if item.get("research_opportunity"):
            lines.append(f"  Research opportunity: {item.get('research_opportunity')}")
        if item.get("data_or_search_needed"):
            lines.append(f"  Data/search needed: {item.get('data_or_search_needed')}")
    return lines or ["- No negative-space gaps were produced."]


def _render_validation_ladder(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No validation ladder was produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(f"- {item.get('stage', '')}: {item.get('test', '')}")
        if item.get("success_criterion"):
            lines.append(f"  Success criterion: {item.get('success_criterion')}")
        if item.get("failure_signal"):
            lines.append(f"  Failure signal: {item.get('failure_signal')}")
    return lines or ["- No validation ladder was produced."]


def _render_falsification_tests(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No falsification tests were produced."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(f"- {item.get('hypothesis_or_direction', '')}")
        lines.append(f"  Would be weakened/disproved by: {item.get('what_would_disprove_it', '')}")
        if item.get("minimum_data_needed"):
            lines.append(f"  Minimum data needed: {item.get('minimum_data_needed')}")
    return lines or ["- No falsification tests were produced."]


def _render_translation_path(path: Any) -> list[str]:
    if not isinstance(path, dict) or not path:
        return ["- No translation path was produced."]
    lines = [
        f"- Current stage: {path.get('current_stage', '')}",
        f"- Next translation step: {path.get('next_translation_step', '')}",
    ]
    considerations = path.get("human_translation_considerations", [])
    if isinstance(considerations, list) and considerations:
        lines.append(f"- Human translation considerations: {', '.join(map(str, considerations))}")
    if path.get("animal_or_in_vitro_bridge"):
        lines.append(f"- Animal/in-vitro bridge: {path.get('animal_or_in_vitro_bridge')}")
    risks = path.get("translation_risks", [])
    if isinstance(risks, list) and risks:
        lines.append(f"- Translation risks: {', '.join(map(str, risks))}")
    return lines


def _render_gcc_kuwait_opportunity_discovery(opportunity: Any) -> list[str]:
    if not isinstance(opportunity, dict) or not opportunity:
        return ["- No GCC/Kuwait opportunity was produced."]
    lines = [
        f"- Opportunity: {opportunity.get('opportunity', '')}",
        f"- Why GCC/Kuwait matters: {opportunity.get('why_gcc_kuwait_matters', '')}",
    ]
    variables = opportunity.get("local_context_variables", [])
    if isinstance(variables, list) and variables:
        lines.append(f"- Local context variables: {', '.join(map(str, variables))}")
    feasibility = opportunity.get("feasibility_considerations", [])
    if isinstance(feasibility, list) and feasibility:
        lines.append(f"- Feasibility considerations: {', '.join(map(str, feasibility))}")
    if opportunity.get("validation_needed"):
        lines.append(f"- Validation needed: {opportunity.get('validation_needed')}")
    return lines


def _render_missing_evidence(items: Any) -> list[str]:
    if not isinstance(items, list) or not items:
        return ["- No missing-evidence gaps were explicitly listed."]
    lines: list[str] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        lines.append(f"- {item.get('gap', '')}")
        if item.get("why_it_matters"):
            lines.append(f"  Why it matters: {item.get('why_it_matters')}")
        if item.get("suggested_search_or_data_needed"):
            lines.append(f"  Needed: {item.get('suggested_search_or_data_needed')}")
    return lines or ["- No missing-evidence gaps were explicitly listed."]


def _render_research_program(program: Any) -> list[str]:
    if not isinstance(program, dict) or not program:
        return ["- No research-program summary was produced."]
    lines = [
        "- Label: Research-program summary; requires validation.",
        f"- Strongest direction: {program.get('strongest_research_direction', '')}",
        f"- Why this wins: {program.get('why_this_direction_wins', '')}",
        f"- Recommended first study: {program.get('recommended_first_study', '')}",
        f"- Minimum dataset needed: {program.get('minimum_dataset_needed', '')}",
        f"- Possible publication angle: {program.get('possible_publication_angle', '')}",
    ]
    next_steps = program.get("next_3_steps", [])
    if isinstance(next_steps, list) and next_steps:
        lines.append("- Next 3 steps:")
        lines.extend(f"  {index}. {step}" for index, step in enumerate(next_steps, start=1))
    return lines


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
        evidence_tier = source.get("evidence_tier")
        species_context = source.get("species_context")
        url = source.get("url")
        doi = source.get("doi")
        journal = source.get("journal_or_venue")
        details = [f"{source_type}", f"ID: {external_id}", str(year_or_date)]
        if evidence_tier:
            details.append(f"tier: {evidence_tier}")
        if species_context:
            details.append(f"species: {species_context}")
        if source.get("imaging_source_type"):
            details.append(f"imaging: {source.get('imaging_source_type')}")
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

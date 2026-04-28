from datetime import UTC, datetime
from uuid import uuid4

import pytest

from dasman.agents.orchestrator import (
    AgentContext,
    DiscoveryLabOrchestrator,
    _evidence_output,
    _normalize_discovery_output,
    render_discovery_markdown,
)
from dasman.config import Settings
from dasman.db.models.agent import AgentRun, AgentStep, ToolCall
from dasman.db.models.enums import AgentRunMode, CreativityLevel, RunStatus
from dasman.evidence.schema import EvidenceToolResult, ExternalEvidenceItem
from dasman.llm.registry import LLMRegistry, ModelRegistry


class FakeDB:
    def __init__(self) -> None:
        self.added = []

    def add(self, item) -> None:
        self.added.append(item)

    async def flush(self) -> None:
        return None


class FakeEvidenceToolset:
    def __init__(self, results: list[EvidenceToolResult]) -> None:
        self.results = results

    async def search_all(self, query: str) -> list[EvidenceToolResult]:
        return self.results


def agent_run() -> AgentRun:
    return AgentRun(
        id=uuid4(),
        workspace_id=uuid4(),
        started_by=uuid4(),
        mode=AgentRunMode.DISCOVERY_LAB,
        creativity_level=CreativityLevel.BALANCED,
        input_json={},
        status=RunStatus.RUNNING,
        started_at=datetime.now(UTC),
    )


def orchestrator(db: FakeDB, toolset: FakeEvidenceToolset) -> DiscoveryLabOrchestrator:
    return DiscoveryLabOrchestrator(
        AgentContext(
            db=db,
            workspace=None,
            user=None,
            llm=LLMRegistry(
                provider=None,
                models=ModelRegistry(
                    main="fake-main",
                    router_planner="fake-router",
                    critic="fake-critic",
                    safety="fake-safety",
                ),
            ),
            prompts=None,
            settings=Settings(
                app_env="test",
                jwt_secret_key="test-secret-key-that-is-long-enough",
                enable_real_evidence_tools=True,
            ),
            evidence_toolset=toolset,
        )
    )


def test_discovery_output_removes_unreturned_source_claims() -> None:
    returned_source = ExternalEvidenceItem(
        source_type="pubmed",
        source_name="PubMed",
        title="Returned diabetes paper",
        external_id="12345",
        doi="10.1000/returned",
        url="https://pubmed.ncbi.nlm.nih.gov/12345/",
        retrieved_at=datetime.now(UTC),
    )
    output = {
        "evidence_backed_claims": [
            {
                "claim": "Returned source_id pubmed:12345 supports this factual claim.",
                "source_ids": ["pubmed:12345", "pubmed:999999"],
                "confidence": "medium",
                "relevance_to_hypothesis": "It grounds the source-linked part.",
            },
            {
                "claim": "This fake claim should be dropped.",
                "source_ids": ["pubmed:999999"],
                "confidence": "high",
                "relevance_to_hypothesis": "No valid source.",
            },
        ],
        "ai_generated_reasoning": [
            {
                "idea": "Use source-linked observation as a launch point for a mechanism.",
                "reasoning_type": "mechanism",
                "speculative_level": "medium",
                "why_it_is_plausible": "It connects metabolic variability with tissue stress.",
                "what_would_validate_it": "Prospective biomarker data.",
            }
        ],
        "generated_hypotheses": [
            {
                "hypothesis": "Compare returned mechanisms with PMID: 999999 and 10.9999/fake.",
                "why_it_matters": "Returned source pubmed:12345 remains allowed.",
                "hypothesis_type": "evidence_supported",
                "supporting_source_ids": ["pubmed:12345", "pubmed:999999"],
                "ai_reasoning_ids": ["reasoning_1", "missing_reasoning"],
            }
        ],
        "unsupported_or_missing_evidence": [
            {
                "gap": "No longitudinal validation source was returned.",
                "why_it_matters": "The mechanism remains uncertain.",
                "suggested_search_or_data_needed": "Longitudinal cohort data.",
            }
        ],
        "overall_limitations": [],
        "suggested_next_steps": [],
    }

    normalized = _normalize_discovery_output(
        output,
        prompt="diabetes",
        creativity_level="balanced",
        evidence_status="real_external_evidence",
        evidence_items=[returned_source],
    )

    rendered = render_discovery_markdown(
        {
            **normalized,
            "sources_used": [returned_source.to_dict()],
            "tool_warnings": [],
        }
    )
    assert "PMID: 999999" not in rendered
    assert "10.9999/fake" not in rendered
    assert "pubmed:12345" in rendered
    assert "Supporting source IDs: pubmed:12345" in rendered
    assert "pubmed:999999" not in rendered
    assert "fake claim" not in rendered
    assert "AI reasoning IDs: reasoning_1" in rendered
    assert "Returned diabetes paper" in rendered


def test_no_external_sources_allow_speculative_reasoning_without_fake_citations() -> None:
    normalized = _normalize_discovery_output(
        {
            "evidence_backed_claims": [
                {
                    "claim": "Fake evidence-backed claim should not survive.",
                    "source_ids": ["pubmed:111111"],
                    "confidence": "high",
                    "relevance_to_hypothesis": "Invalid source.",
                }
            ],
            "ai_generated_reasoning": [
                {
                    "idea": "A speculative but testable mechanism can still be proposed.",
                    "reasoning_type": "mechanism",
                    "speculative_level": "high",
                    "why_it_is_plausible": "It is biologically coherent.",
                    "what_would_validate_it": "Independent molecular and clinical data.",
                }
            ],
            "generated_hypotheses": [
                {
                    "hypothesis": "Explore a mechanism without pretending a paper exists.",
                    "why_it_matters": (
                        "No source should be cited as PMID: 111111, NCT12345678, "
                        "or https://example.org/fake."
                    ),
                    "hypothesis_type": "evidence_supported",
                    "supporting_source_ids": ["pubmed:111111"],
                }
            ],
            "overall_limitations": [],
            "suggested_next_steps": [],
        },
        prompt="diabetes",
        creativity_level="wild",
        evidence_status="no_external_evidence_found",
        evidence_items=[],
    )

    rendered = render_discovery_markdown(
        {
            **normalized,
            "sources_used": [],
            "tool_warnings": [],
        }
    )
    assert "PMID: 111111" not in rendered
    assert "NCT12345678" not in rendered
    assert "https://example.org/fake" not in rendered
    assert "no_external_evidence_found" in rendered
    assert "Fake evidence-backed claim" not in rendered
    assert "speculative but testable mechanism" in rendered
    assert "Type: speculative_testable" in rendered
    assert "Supporting source IDs: none" in rendered
    assert "No external sources were used." in rendered


def test_llm_sources_used_are_discarded_before_backend_owned_rendering() -> None:
    returned_source = ExternalEvidenceItem(
        source_type="semantic_scholar",
        source_name="Semantic Scholar",
        title="Backend-owned source",
        external_id="paper-1",
        retrieved_at=datetime.now(UTC),
    )
    normalized = _normalize_discovery_output(
        {
            "sources_used": [
                {
                    "source_id": "semantic_scholar:fake-paper",
                    "title": "Fake LLM source",
                }
            ],
            "generated_hypotheses": [
                {
                    "hypothesis": "A source-free creative hypothesis.",
                    "hypothesis_type": "speculative_testable",
                }
            ],
        },
        prompt="diabetes",
        creativity_level="balanced",
        evidence_status="real_external_evidence",
        evidence_items=[returned_source],
    )

    assert "sources_used" not in normalized
    rendered = render_discovery_markdown(
        {
            **normalized,
            "sources_used": [returned_source.to_dict()],
            "tool_warnings": [],
        }
    )
    assert "Fake LLM source" not in rendered
    assert "Backend-owned source" in rendered


def test_creativity_mode_bounds_speculation_without_blocking_wild_ideas() -> None:
    output = {
        "ai_generated_reasoning": [
            {
                "id": "reasoning_heat_sleep",
                "idea": "Connect heat exposure, poor sleep, and glucose variability.",
                "reasoning_type": "cross_domain_link",
                "speculative_level": "high",
                "why_it_is_plausible": "Heat stress and sleep disruption could affect hormones.",
                "what_would_validate_it": "Wearable temperature, sleep, and CGM time-series data.",
            }
        ],
        "generated_hypotheses": [
            {
                "short_title": "Heat-sleep glucose variability",
                "hypothesis": "Heat exposure may amplify sleep-linked glucose variability.",
                "hypothesis_type": "speculative_testable",
                "evidence_relationship": "speculative_testable",
                "ai_reasoning_ids": ["reasoning_heat_sleep"],
                "validation_needed": "Prospective wearable and CGM validation.",
            }
        ],
    }

    conservative = _normalize_discovery_output(
        output.copy(),
        prompt="diabetes heat sleep",
        creativity_level="conservative",
        evidence_status="no_external_evidence_found",
        evidence_items=[],
    )
    wild = _normalize_discovery_output(
        output.copy(),
        prompt="diabetes heat sleep",
        creativity_level="wild",
        evidence_status="no_external_evidence_found",
        evidence_items=[],
    )

    assert conservative["ai_generated_reasoning"][0]["speculative_level"] == "medium"
    assert wild["ai_generated_reasoning"][0]["speculative_level"] == "high"
    assert wild["generated_hypotheses"][0]["evidence_relationship"] == "speculative_testable"


def test_phase_2c_hypothesis_fields_and_research_program_are_preserved() -> None:
    returned_source = ExternalEvidenceItem(
        source_type="semantic_scholar",
        source_name="Semantic Scholar",
        title="Returned source",
        external_id="paper-2",
        retrieved_at=datetime.now(UTC),
    )
    normalized = _normalize_discovery_output(
        {
            "ai_generated_reasoning": [
                {
                    "id": "reasoning_1",
                    "idea": "Use retina variability as a proxy for vascular stress.",
                    "reasoning_type": "cross_domain_link",
                    "speculative_level": "medium",
                    "why_it_is_plausible": "Microvascular tissues can respond to metabolic stress.",
                    "what_would_validate_it": "Longitudinal retina and CGM measurements.",
                }
            ],
            "generated_hypotheses": [
                {
                    "short_title": "Retina-CGM variability",
                    "hypothesis": "Retina-derived features may predict CGM variability.",
                    "hypothesis_type": "evidence_supported",
                    "why_it_matters": "It could identify risk earlier.",
                    "possible_mechanism": "Microvascular stress response.",
                    "what_makes_it_interesting": "Connects retina-derived signals to glucose dynamics.",
                    "novelty_angle": "Cross-domain retina and CGM signal integration.",
                    "evidence_relationship": "evidence_supported",
                    "supporting_source_ids": ["semantic_scholar:paper-2", "semantic_scholar:fake"],
                    "ai_reasoning_ids": ["reasoning_1"],
                    "novelty_score": 4,
                    "novelty_reason": "Novel without relying on https://fake.example.",
                    "impact_score": 5,
                    "impact_reason": "Could support preventive research workflows.",
                    "feasibility_score": 3,
                    "feasibility_reason": "Requires linked retina and CGM data.",
                    "evidence_strength": "moderate",
                    "evidence_reason": "Grounded only through returned source IDs.",
                    "required_data": ["retina features", "CGM metrics"],
                    "confounders": ["age", "diabetes duration"],
                    "next_experiment": "Retrospective feasibility cohort.",
                    "validation_needed": "External cohort validation.",
                }
            ],
            "research_program": {
                "strongest_research_direction": "Retina-CGM variability",
                "why_this_direction_wins": "High impact with a practical first study.",
                "recommended_first_study": "Retrospective linked-data study.",
                "minimum_dataset_needed": "Retina features, CGM summaries, demographics.",
                "possible_publication_angle": "Cross-domain diabetes risk stratification.",
                "next_3_steps": ["Define features", "Audit data availability", "Run pilot model"],
            },
        },
        prompt="retina cgm diabetes",
        creativity_level="balanced",
        evidence_status="real_external_evidence",
        evidence_items=[returned_source],
    )

    hypothesis = normalized["generated_hypotheses"][0]
    assert hypothesis["short_title"] == "Retina-CGM variability"
    assert hypothesis["what_makes_it_interesting"] == "Connects retina-derived signals to glucose dynamics."
    assert hypothesis["novelty_angle"] == "Cross-domain retina and CGM signal integration."
    assert hypothesis["evidence_relationship"] == "evidence_supported"
    assert hypothesis["supporting_source_ids"] == ["semantic_scholar:paper-2"]
    assert hypothesis["novelty_reason"] == "Novel without relying on [removed unverified source claim]"
    assert normalized["research_program"]["strongest_research_direction"] == "Retina-CGM variability"
    assert normalized["research_program"]["next_3_steps"] == [
        "Define features",
        "Audit data availability",
        "Run pilot model",
    ]


def test_evidence_status_changes_for_real_and_partial_results() -> None:
    source = ExternalEvidenceItem(
        source_type="semantic_scholar",
        source_name="Semantic Scholar",
        title="Returned semantic paper",
        external_id="paper-1",
        retrieved_at=datetime.now(UTC),
    )

    real_output = _evidence_output(
        [
            EvidenceToolResult(
                tool_name="semantic_scholar_search",
                source_type="semantic_scholar",
                query="diabetes",
                max_results=1,
                items=[source],
            )
        ],
        evidence_status="real_external_evidence",
    )
    partial_output = _evidence_output(
        [
            EvidenceToolResult(
                tool_name="semantic_scholar_search",
                source_type="semantic_scholar",
                query="diabetes",
                max_results=1,
                items=[source],
            ),
            EvidenceToolResult(
                tool_name="pubmed_search",
                source_type="pubmed",
                query="diabetes",
                max_results=1,
                error="timeout",
            ),
        ],
        evidence_status="partial_external_evidence",
    )

    assert real_output["evidence_status"] == "real_external_evidence"
    assert partial_output["evidence_status"] == "partial_external_evidence"
    assert partial_output["tool_warnings"] == ["pubmed_search failed: timeout"]


def test_total_sources_passed_to_gpt_are_capped() -> None:
    sources = [
        ExternalEvidenceItem(
            source_type="pubmed",
            source_name="PubMed",
            title=f"Paper {index}",
            external_id=str(index),
            retrieved_at=datetime.now(UTC),
        )
        for index in range(5)
    ]

    output = _evidence_output(
        [
            EvidenceToolResult(
                tool_name="pubmed_search",
                source_type="pubmed",
                query="diabetes",
                max_results=5,
                items=sources,
            )
        ],
        evidence_status="real_external_evidence",
        total_source_cap=2,
    )

    assert output["source_counts"]["total_returned"] == 5
    assert output["source_counts"]["total_passed_to_gpt"] == 2
    assert len(output["sources"]) == 2
    assert "items" not in output["tools"][0]


@pytest.mark.asyncio
async def test_real_tools_enabled_all_failures_do_not_fallback_to_stub() -> None:
    db = FakeDB()
    run = agent_run()
    toolset = FakeEvidenceToolset(
        [
            EvidenceToolResult(
                tool_name="pubmed_search",
                source_type="pubmed",
                query="diabetes",
                max_results=1,
                error="network failed",
            )
        ]
    )

    with pytest.raises(RuntimeError, match="All external evidence tools failed"):
        await orchestrator(db, toolset)._run_evidence_step(
            run,
            ordinal=3,
            prompt="diabetes",
            planner_output={},
        )

    assert any(isinstance(item, AgentStep) and item.agent_name == "external_evidence" for item in db.added)
    assert not any(isinstance(item, ToolCall) and item.tool_name == "stub_research_evidence" for item in db.added)


@pytest.mark.asyncio
async def test_no_external_evidence_found_completes_without_fake_sources() -> None:
    db = FakeDB()
    run = agent_run()
    toolset = FakeEvidenceToolset(
        [
            EvidenceToolResult(
                tool_name="pubmed_search",
                source_type="pubmed",
                query="diabetes",
                max_results=1,
                items=[],
            )
        ]
    )

    output = await orchestrator(db, toolset)._run_evidence_step(
        run,
        ordinal=3,
        prompt="diabetes",
        planner_output={},
    )

    assert output["evidence_status"] == "no_external_evidence_found"
    assert output["sources"] == []
    assert any(isinstance(item, AgentStep) and item.agent_name == "external_evidence" for item in db.added)
    assert not any(isinstance(item, ToolCall) and item.tool_name == "stub_research_evidence" for item in db.added)

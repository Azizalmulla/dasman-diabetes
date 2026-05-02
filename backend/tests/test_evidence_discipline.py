from datetime import UTC, datetime
from uuid import uuid4

import pytest

from dasman.agents.orchestrator import (
    AgentContext,
    DiscoveryLabOrchestrator,
    _evidence_output,
    _normalize_discovery_output,
    _normalize_experiment_output,
    _normalize_novelty_output,
    _normalize_report_output,
    render_discovery_markdown,
    render_experiment_markdown,
    render_novelty_markdown,
    render_report_markdown,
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


def test_discovery_execution_brief_validates_sources_and_preserves_execution_fields() -> None:
    returned_source = ExternalEvidenceItem(
        source_type="open_targets",
        source_name="Open Targets Platform",
        title="VEGFA diabetic retinopathy target association",
        external_id="ENSG00000112715:EFO_0003770",
        year_or_date="2026",
        journal_or_venue="Open Targets Platform",
        evidence_tier="mechanism_evidence",
        species_context="mixed",
        translation_limitation="Mechanism evidence requires human validation.",
        retrieved_at=datetime.now(UTC),
    )

    normalized = _normalize_discovery_output(
        {
            "discovery_execution_brief": {
                "research_thesis": "Ramadan CGM variability may reveal retinal stress.",
                "dasman_gcc_relevance": "Dasman is positioned to study Ramadan-relevant diabetes care.",
                "evidence_map": [
                    {
                        "claim": "Angiogenic retinal pathways make the idea biologically plausible.",
                        "supporting_sources": [
                            "open_targets:ENSG00000112715:EFO_0003770",
                            "pubmed:fake",
                        ],
                        "evidence_strength": "indirect",
                        "gap": "Mechanism evidence is not clinical proof.",
                        "how_this_study_fills_the_gap": "A GCC cohort would test clinical association.",
                    },
                    {
                        "claim": "No direct Kuwait Ramadan OCTA cohort currently validates the full idea.",
                        "supporting_sources": [],
                        "evidence_strength": "weak",
                        "gap": "Direct local cohort evidence is missing.",
                        "how_this_study_fills_the_gap": "The pilot creates the missing local longitudinal dataset.",
                    }
                ],
                "primary_hypothesis": {
                    "hypothesis": "Early-Ramadan CGM volatility predicts OCTA change.",
                    "rationale": "Temporal glucose stress may precede visible progression.",
                },
                "mechanistic_model": {
                    "steps": [
                        "Ramadan meal timing",
                        "glucose oscillation",
                        "retinal capillary instability",
                    ]
                },
                "operational_study_design": {"population": "Adults with type 2 diabetes"},
                "ai_data_science_plan": {"model_type": "regularized predictive model"},
                "scientific_rigor_panel": {"reviewer_objection": "Evidence is indirect."},
                "execution_roadmap": {"pilot_study": "Prospective Ramadan pilot"},
                "exportable_outputs": ["IRB protocol"],
            }
        },
        prompt="ramadan retina",
        creativity_level="balanced",
        evidence_status="real_external_evidence",
        evidence_items=[returned_source],
    )

    brief = normalized["discovery_execution_brief"]

    assert brief["research_thesis"].startswith("Ramadan CGM")
    assert brief["evidence_map"][0]["supporting_source_ids"] == [
        "open_targets:ENSG00000112715:EFO_0003770"
    ]
    evidence_row = brief["evidence_map"][0]
    source_label = evidence_row["supporting_sources"][0]
    assert source_label["title"].startswith("VEGFA")
    assert source_label["source_type_label"] == "Open Targets"
    assert source_label["evidence_tier_label"] == "Mechanism Evidence"
    assert source_label["pmid_doi_nct"] == ""
    assert source_label["translation_limitation"] == "Mechanism evidence requires human validation."
    assert evidence_row["source_count"] == 1
    assert evidence_row["evidence_role"] == "Mechanism plausibility, not clinical validation"
    assert "backend-validated source" in evidence_row["evidence_summary"]
    assert evidence_row["support_classification"] == "mechanism_support"
    assert evidence_row["overclaiming_risk"] == "moderate"
    assert evidence_row["recommended_reframe"] == (
        "Describe as plausible mechanism support, not direct clinical proof."
    )
    assert brief["evidence_map"][0]["evidence_tier"] == "mechanism_evidence"
    speculative_row = brief["evidence_map"][1]
    assert speculative_row["supporting_sources"] == []
    assert speculative_row["source_count"] == 0
    assert speculative_row["evidence_tier"] == "speculative_testable_hypothesis"
    assert speculative_row["support_classification"] == "unsupported_testable_gap"
    assert speculative_row["overclaiming_risk"] == "high"
    assert "No backend-validated source" in speculative_row["evidence_summary"]
    assert brief["mechanistic_model"]["steps"][0] == "Ramadan meal timing"
    assert normalized["research_thesis"] == brief["research_thesis"]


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


def test_evidence_critic_downgrades_strong_preclinical_claims() -> None:
    returned_source = ExternalEvidenceItem(
        source_type="mgi",
        source_name="MGI",
        title="Mouse beta cell stress model",
        external_id="J:12345",
        evidence_tier="animal_model_evidence",
        species_context="mouse",
        translation_limitation="Mouse model findings require human validation.",
        retrieved_at=datetime.now(UTC),
    )

    normalized = _normalize_discovery_output(
        {
            "discovery_execution_brief": {
                "research_thesis": "Mouse stress signals may inspire human beta cell studies.",
                "evidence_map": [
                    {
                        "claim": "Mouse beta cell stress evidence proves the human Ramadan mechanism.",
                        "supporting_sources": ["mgi:J:12345"],
                        "evidence_strength": "strong",
                        "gap": "Human Ramadan validation is missing.",
                        "how_this_study_fills_the_gap": "Run a human cohort study.",
                    }
                ],
                "primary_hypothesis": {"hypothesis": "Human beta cell stress varies during Ramadan."},
            }
        },
        prompt="ramadan beta cell stress",
        creativity_level="balanced",
        evidence_status="real_external_evidence",
        evidence_items=[returned_source],
    )

    row = normalized["discovery_execution_brief"]["evidence_map"][0]

    assert row["original_evidence_strength"] == "strong"
    assert row["evidence_strength"] == "indirect"
    assert row["support_classification"] == "preclinical_support"
    assert row["overclaiming_risk"] == "moderate"
    assert "does not prove human clinical performance" in row["critic_assessment"]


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
    assert (
        hypothesis["what_makes_it_interesting"]
        == "Connects retina-derived signals to glucose dynamics."
    )
    assert hypothesis["novelty_angle"] == "Cross-domain retina and CGM signal integration."
    assert hypothesis["evidence_relationship"] == "evidence_supported"
    assert hypothesis["supporting_source_ids"] == ["semantic_scholar:paper-2"]
    assert (
        hypothesis["novelty_reason"] == "Novel without relying on [removed unverified source claim]"
    )
    assert (
        normalized["research_program"]["strongest_research_direction"] == "Retina-CGM variability"
    )
    assert normalized["research_program"]["next_3_steps"] == [
        "Define features",
        "Audit data availability",
        "Run pilot model",
    ]


def test_discovery_research_intelligence_fields_are_validated_and_rendered() -> None:
    pubmed_source = ExternalEvidenceItem(
        source_type="pubmed",
        source_name="PubMed",
        title="Returned Ramadan source",
        external_id="ramadan-1",
        retrieved_at=datetime.now(UTC),
    )
    open_targets_source = ExternalEvidenceItem(
        source_type="open_targets",
        source_name="Open Targets",
        title="VEGFA retinopathy association",
        external_id="VEGFA",
        retrieved_at=datetime.now(UTC),
    )

    normalized = _normalize_discovery_output(
        {
            "evidence_ledger": [
                {
                    "finding": "Returned evidence supports a mechanism signal.",
                    "evidence_role": "mechanism_signal",
                    "source_ids": ["pubmed:ramadan-1", "pubmed:fake"],
                    "confidence": "medium",
                    "what_it_does_not_prove": "It does not prove causality.",
                }
            ],
            "mechanism_map": [
                {
                    "mechanism": "Retinal vascular stress",
                    "pathway_or_process": "microvascular injury",
                    "relevant_targets_or_genes": ["VEGFA"],
                    "open_targets_source_ids": ["open_targets:VEGFA", "pubmed:ramadan-1"],
                    "biomarker_implication": "Retina-derived features may be a proxy signal.",
                }
            ],
            "mechanistic_leaps": [
                {
                    "leap": "Treat Ramadan fasting as a natural glucose-variability stress test.",
                    "creative_leap_type": "population_context",
                    "evidence_basis": ["pubmed:ramadan-1", "semantic_scholar:fake"],
                    "mechanism_basis": "Glycemic oscillation and vascular stress.",
                    "speculation_level": "high",
                    "falsification_path": "No association in linked CGM-retina data.",
                    "unresolved_assumptions": ["Fasting adherence is measurable."],
                }
            ],
            "cross_domain_connections": [
                {
                    "connection": "Ramadan fasting, CGM variability, and retinal features.",
                    "domains_connected": ["Ramadan", "CGM", "retina"],
                    "why_it_is_interesting": "It creates a time-bounded physiological challenge.",
                    "evidence_relationship": "evidence_inspired",
                    "validation_needed": "Linked longitudinal data.",
                }
            ],
            "speculative_testable_hypotheses": [
                {
                    "research_direction": "Ramadan CGM-retina signal",
                    "hypothesis": "Fasting-period variability identifies retinopathy-risk phenotypes.",
                    "creative_leap_type": "temporal_pattern",
                    "evidence_basis": ["pubmed:ramadan-1"],
                    "mechanism_basis": "Microvascular stress response.",
                    "speculation_level": "high",
                    "falsification_test": "No signal after confounder adjustment.",
                    "validation_path": "Retrospective pilot then prospective protocol.",
                    "translation_stage": "retrospective_human",
                }
            ],
            "negative_space_gaps": [
                {
                    "gap": "GCC Ramadan fasting context is undermeasured.",
                    "why_people_may_be_missing_it": "Most studies ignore temporal fasting context.",
                    "research_opportunity": "Kuwait-linked CGM and retinal imaging cohorts.",
                    "data_or_search_needed": "Local fasting-window and CGM data.",
                }
            ],
            "validation_ladder": [
                {
                    "stage": "retrospective_signal",
                    "test": "Pilot linked CGM-retina analysis.",
                    "success_criterion": "Independent signal beyond HbA1c.",
                    "failure_signal": "No effect modification.",
                }
            ],
            "falsification_tests": [
                {
                    "hypothesis_or_direction": "Ramadan CGM-retina signal",
                    "what_would_disprove_it": "No reproducible association.",
                    "minimum_data_needed": "CGM, fasting windows, retina outcome.",
                }
            ],
            "translation_path": {
                "current_stage": "retrospective_human",
                "next_translation_step": "Prospective Ramadan monitoring protocol.",
            },
            "gcc_kuwait_opportunity": {
                "opportunity": "A Kuwait-focused fasting-CGM-retina cohort.",
                "why_gcc_kuwait_matters": "Ramadan fasting context is common and measurable.",
                "local_context_variables": ["fasting duration", "heat exposure"],
            },
        },
        prompt="Ramadan CGM retina GCC",
        creativity_level="wild",
        evidence_status="real_external_evidence",
        evidence_items=[pubmed_source, open_targets_source],
    )

    assert normalized["evidence_ledger"][0]["source_ids"] == ["pubmed:ramadan-1"]
    assert normalized["mechanism_map"][0]["open_targets_source_ids"] == ["open_targets:VEGFA"]
    assert normalized["mechanistic_leaps"][0]["evidence_basis"] == ["pubmed:ramadan-1"]
    assert normalized["speculative_testable_hypotheses"][0]["translation_stage"] == (
        "retrospective_human"
    )

    rendered = render_discovery_markdown(
        {**normalized, "sources_used": [pubmed_source.to_dict(), open_targets_source.to_dict()]}
    )
    assert "Mechanistic Leaps" in rendered
    assert "Speculative but Testable Directions" in rendered
    assert "AI-Generated Research Ideas" not in rendered
    assert "pubmed:fake" not in rendered


def test_novelty_output_validates_source_ids_and_scrubs_fake_citations() -> None:
    paper_source = ExternalEvidenceItem(
        source_type="semantic_scholar",
        source_name="Semantic Scholar",
        title="Related paper",
        external_id="paper-1",
        retrieved_at=datetime.now(UTC),
    )
    trial_source = ExternalEvidenceItem(
        source_type="clinical_trials",
        source_name="ClinicalTrials.gov",
        title="Related trial",
        external_id="NCT12345678",
        retrieved_at=datetime.now(UTC),
    )
    pubmed_source = ExternalEvidenceItem(
        source_type="pubmed",
        source_name="PubMed",
        title="Regional paper",
        external_id="12345",
        retrieved_at=datetime.now(UTC),
    )

    normalized = _normalize_novelty_output(
        {
            "novelty_score": 4,
            "novelty_level": "high",
            "novelty_reason": "Similar to PMID: 999999 and https://fake.example.",
            "similar_existing_work": [
                {
                    "summary": "A valid similar method exists.",
                    "source_ids": ["semantic_scholar:paper-1", "semantic_scholar:fake"],
                    "similarity_type": "method",
                },
                {
                    "summary": "Invalid similar work should drop.",
                    "source_ids": ["pubmed:999999"],
                    "similarity_type": "population",
                },
            ],
            "underexplored_gaps": [
                {
                    "gap": "GCC-specific validation is thin.",
                    "why_it_matters": "Population context may matter.",
                    "source_ids": ["pubmed:12345", "pubmed:999999"],
                }
            ],
            "gcc_kuwait_gap": {
                "status": "present",
                "explanation": "A regional gap is plausible.",
                "source_ids": ["pubmed:12345"],
            },
            "clinical_trials_overlap": {
                "status": "strong_overlap",
                "matching_trial_source_ids": ["clinical_trials:NCT12345678", "pubmed:12345"],
                "explanation": "Trial overlap found.",
            },
            "final_recommendation": {
                "recommendation": "refine_before_pursuing",
                "reason": "Refine.",
            },
        },
        idea="diabetes novelty idea",
        planner_output={},
        strictness_level="balanced",
        evidence_status="real_external_evidence",
        evidence_items=[paper_source, trial_source, pubmed_source],
    )

    rendered = render_novelty_markdown(
        {**normalized, "sources_used": [paper_source.to_dict(), trial_source.to_dict()]}
    )
    assert normalized["similar_existing_work"][0]["source_ids"] == ["semantic_scholar:paper-1"]
    assert len(normalized["similar_existing_work"]) == 1
    assert normalized["underexplored_gaps"][0]["source_ids"] == ["pubmed:12345"]
    assert normalized["clinical_trials_overlap"]["matching_trial_source_ids"] == [
        "clinical_trials:NCT12345678"
    ]
    assert "pubmed:999999" not in rendered
    assert "PMID: 999999" not in rendered
    assert "https://fake.example" not in rendered
    assert "Invalid similar work should drop" not in rendered


def test_novelty_no_evidence_found_returns_uncertainty_not_fake_novelty() -> None:
    normalized = _normalize_novelty_output(
        {
            "novelty_score": 5,
            "novelty_level": "very_high",
            "novelty_reason": "This appears totally new.",
            "similar_existing_work": [
                {
                    "summary": "Fake related paper.",
                    "source_ids": ["pubmed:111111"],
                    "similarity_type": "method",
                }
            ],
            "gcc_kuwait_gap": {
                "status": "present",
                "explanation": "No GCC work.",
                "source_ids": [],
            },
            "clinical_trials_overlap": {
                "status": "strong_overlap",
                "matching_trial_source_ids": ["clinical_trials:NCT99999999"],
                "explanation": "Fake trial NCT99999999.",
            },
            "final_recommendation": {"recommendation": "pursue_as_is", "reason": "Looks novel."},
        },
        idea="source-free novelty idea",
        planner_output={},
        strictness_level="wild",
        evidence_status="no_external_evidence_found",
        evidence_items=[],
    )
    rendered = render_novelty_markdown({**normalized, "sources_used": []})

    assert normalized["novelty_score"] == 3
    assert normalized["novelty_level"] == "moderate"
    assert "novelty is uncertain" in normalized["novelty_reason"]
    assert normalized["similar_existing_work"] == []
    assert normalized["gcc_kuwait_gap"]["status"] == "unclear"
    assert "unclear" in normalized["gcc_kuwait_gap"]["explanation"]
    assert normalized["clinical_trials_overlap"]["status"] == "none_found"
    assert "current search" in normalized["clinical_trials_overlap"]["explanation"]
    assert normalized["final_recommendation"]["recommendation"] == "refine_before_pursuing"
    assert "NCT99999999" not in rendered
    assert "No external sources were used." in rendered
    assert "Creative refinement" in rendered
    assert "**Novelty mode:** wild" not in rendered


def test_clinical_trial_overlap_uses_clinicaltrials_sources_only() -> None:
    pubmed_source = ExternalEvidenceItem(
        source_type="pubmed",
        source_name="PubMed",
        title="Non-trial source",
        external_id="12345",
        retrieved_at=datetime.now(UTC),
    )
    normalized = _normalize_novelty_output(
        {
            "clinical_trials_overlap": {
                "status": "partial_overlap",
                "matching_trial_source_ids": ["pubmed:12345"],
                "explanation": "A paper is not a trial source.",
            }
        },
        idea="trial overlap idea",
        planner_output={},
        strictness_level="conservative",
        evidence_status="real_external_evidence",
        evidence_items=[pubmed_source],
    )

    assert normalized["clinical_trials_overlap"]["matching_trial_source_ids"] == []
    assert normalized["clinical_trials_overlap"]["status"] == "none_found"


def test_experiment_design_notes_require_valid_source_ids_and_scrub_fake_citations() -> None:
    returned_source = ExternalEvidenceItem(
        source_type="pubmed",
        source_name="PubMed",
        title="Returned design source",
        external_id="12345",
        retrieved_at=datetime.now(UTC),
    )
    normalized = _normalize_experiment_output(
        {
            "study_title": "CGM variability cohort",
            "research_question": "Does CGM variability predict microvascular risk?",
            "background_rationale": "Design note should not cite PMID: 999999.",
            "hypothesis": "Higher variability predicts risk.",
            "study_design_type": "retrospective cohort",
            "target_population": "Adults with type 2 diabetes.",
            "inclusion_criteria": ["type 2 diabetes"],
            "exclusion_criteria": ["missing CGM"],
            "exposure_or_intervention": "CGM variability",
            "comparator_or_control": "Lower variability group",
            "primary_outcome": "microvascular complication",
            "secondary_outcomes": ["HbA1c change"],
            "variables_to_collect": [
                {"variable": "age", "type": "confounder", "reason_needed": "Adjustment"}
            ],
            "confounders_to_control": [
                {
                    "confounder": "diabetes duration",
                    "why_it_matters": "Affects risk",
                    "how_to_control": "Regression adjustment",
                }
            ],
            "data_collection_plan": "Extract structured records.",
            "sample_size_considerations": "Estimate detectable effect.",
            "statistical_analysis_plan": "Multivariable regression.",
            "feasibility_risks": ["missingness"],
            "ethical_privacy_notes": ["de-identification"],
            "expected_contribution": "Methods-ready study.",
            "publication_angle": "Risk stratification.",
            "limitations": ["observational design"],
            "next_steps": ["protocol review"],
            "evidence_backed_design_notes": [
                {
                    "note": "Returned source can inform covariate selection.",
                    "source_ids": ["pubmed:12345", "pubmed:999999"],
                },
                {
                    "note": "Invalid note should drop.",
                    "source_ids": ["pubmed:999999"],
                },
            ],
            "ai_generated_design_reasoning": [
                {
                    "idea": "Use a practical retrospective design.",
                    "speculative_level": "medium",
                    "validation_needed": "Methods review.",
                }
            ],
        },
        idea="CGM variability idea",
        planner_output={},
        design_preference="retrospective",
        creativity_level="balanced",
        evidence_status="real_external_evidence",
        evidence_items=[returned_source],
    )
    rendered = render_experiment_markdown(
        {**normalized, "sources_used": [returned_source.to_dict()], "tool_warnings": []}
    )

    assert normalized["evidence_backed_design_notes"] == [
        {
            "note": "Returned source can inform covariate selection.",
            "source_ids": ["pubmed:12345"],
        }
    ]
    assert "Invalid note should drop" not in rendered
    assert "PMID: 999999" not in rendered
    assert "pubmed:999999" not in rendered
    assert "Returned design source" in rendered
    assert "Use a practical retrospective design." in rendered


def test_experiment_no_evidence_found_still_returns_limited_study_design() -> None:
    normalized = _normalize_experiment_output(
        {
            "study_title": "Source-free pilot",
            "research_question": "Can this idea be studied?",
            "hypothesis": "The association is testable.",
            "study_design_type": "pilot study",
            "target_population": "Adults with diabetes.",
            "primary_outcome": "Feasibility endpoint.",
            "evidence_backed_design_notes": [
                {"note": "Fake design note.", "source_ids": ["pubmed:111111"]}
            ],
            "ai_generated_design_reasoning": [
                {
                    "idea": "Start with a pilot design without pretending evidence exists.",
                    "speculative_level": "high",
                    "validation_needed": "Expert review and protocol development.",
                }
            ],
        },
        idea="pilot study idea",
        planner_output={},
        design_preference="pilot",
        creativity_level="wild",
        evidence_status="no_external_evidence_found",
        evidence_items=[],
    )
    rendered = render_experiment_markdown({**normalized, "sources_used": [], "tool_warnings": []})

    assert normalized["study_design_type"] == "pilot study"
    assert normalized["evidence_backed_design_notes"] == []
    assert "No useful external evidence was returned" in " ".join(normalized["overall_limitations"])
    assert "Fake design note" not in rendered
    assert "No external sources were used." in rendered
    assert "Start with a pilot design" in rendered


def test_report_output_uses_backend_owned_sources_and_scrubs_fake_references() -> None:
    returned_source = ExternalEvidenceItem(
        source_type="semantic_scholar",
        source_name="Semantic Scholar",
        title="Returned report source",
        external_id="paper-1",
        retrieved_at=datetime.now(UTC),
    )
    normalized = _normalize_report_output(
        {
            "report_title": "Proposal using fake DOI 10.9999/fake",
            "report_type": "research_proposal",
            "executive_summary": "Draft summary should not cite PMID: 999999.",
            "background": "Background with source_id semantic_scholar:paper-1.",
            "research_gap": "Gap needs validation.",
            "objective": "Draft a report.",
            "hypothesis_or_research_question": "Can this be studied?",
            "methods_or_study_design": "Use an observational design.",
            "evidence_summary": "Evidence is source-linked only.",
            "novelty_summary": "Novelty requires review.",
            "expected_contribution": "A better draft.",
            "limitations": ["limited evidence"],
            "ethical_or_privacy_notes": ["de-identify data"],
            "next_steps": ["verify sources"],
            "references_or_sources_used": [
                {"source_id": "semantic_scholar:fake", "title": "Fake LLM source"}
            ],
        },
        source_content="report source content",
        planner_output={},
        report_type="research_proposal",
        evidence_status="real_external_evidence",
        evidence_items=[returned_source],
    )
    rendered = render_report_markdown(
        {
            **normalized,
            "references_or_sources_used": [returned_source.to_dict()],
            "tool_warnings": [],
        }
    )

    assert "references_or_sources_used" not in normalized
    assert "Fake LLM source" not in rendered
    assert "PMID: 999999" not in rendered
    assert "10.9999/fake" not in rendered
    assert "Returned report source" in rendered


def test_report_no_evidence_found_still_creates_limited_report() -> None:
    normalized = _normalize_report_output(
        {
            "report_title": "Source-free memo",
            "report_type": "internal_research_memo",
            "executive_summary": "Research draft without external sources.",
            "objective": "Summarize a workspace idea.",
            "hypothesis_or_research_question": "Is this idea worth developing?",
            "methods_or_study_design": "Use expert review first.",
            "references_or_sources_used": [{"source_id": "pubmed:111111", "title": "Fake"}],
        },
        source_content="workspace idea",
        planner_output={},
        report_type="internal_research_memo",
        evidence_status="no_external_evidence_found",
        evidence_items=[],
    )
    rendered = render_report_markdown(
        {**normalized, "references_or_sources_used": [], "tool_warnings": []}
    )

    assert normalized["report_type"] == "internal_research_memo"
    assert "No source-linked external evidence was returned" in " ".join(
        normalized["overall_limitations"]
    )
    assert "explicit assumptions" in " ".join(normalized["overall_limitations"])
    assert "validation" in " ".join(normalized["overall_limitations"])
    assert "Fake" not in rendered
    assert "No external sources were used." in rendered
    assert "Source-free memo" in rendered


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

    assert any(
        isinstance(item, AgentStep) and item.agent_name == "external_evidence" for item in db.added
    )
    assert not any(
        isinstance(item, ToolCall) and item.tool_name == "stub_research_evidence"
        for item in db.added
    )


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
    assert any(
        isinstance(item, AgentStep) and item.agent_name == "external_evidence" for item in db.added
    )
    assert not any(
        isinstance(item, ToolCall) and item.tool_name == "stub_research_evidence"
        for item in db.added
    )

from types import SimpleNamespace

from dasman.memory.extractor import (
    _active_hypotheses,
    _artifacts,
    _evidence_map,
    _mechanisms,
    _next_steps,
    _open_questions,
    _strongest_direction,
)
from dasman.memory.context_budgeter import ContextBudgeter
from dasman.memory.workspace_context import resolve_followup_prompt
from dasman.db.models.enums import AgentRunMode


def test_resolve_followup_prompt_uses_workspace_memory_anchor() -> None:
    context = {
        "research_state": {
            "has_memory": True,
            "current_research_goal": "Find CGM signatures for early kidney risk.",
            "active_hypotheses": [
                {
                    "short_title": "Nocturnal variability",
                    "hypothesis": "Nocturnal CGM variability predicts early albuminuria.",
                }
            ],
            "strongest_direction": {
                "direction": "Nocturnal CGM variability as an early DKD signal",
                "recommended_first_study": "Retrospective CGM-UACR cohort study",
            },
            "open_questions": [{"question": "Is the signal independent of HbA1c?"}],
            "next_steps": ["Assemble CGM and UACR data dictionary"],
        }
    }

    resolved = resolve_followup_prompt("Turn it into a study design", context)

    assert "Original follow-up" not in resolved
    assert "Resolved workspace reference" in resolved
    assert "Nocturnal CGM variability" in resolved
    assert "Turn it into a study design" in resolved


def test_context_budgeter_keeps_followup_context_compact_and_source_linked() -> None:
    context = {
        "research_state": {
            "has_memory": True,
            "current_research_goal": "Find CGM signatures for early kidney risk.",
            "active_hypotheses": [
                {
                    "short_title": "Nocturnal variability",
                    "hypothesis": "Nocturnal CGM variability predicts early albuminuria.",
                    "possible_mechanism": "Oxidative stress.",
                    "supporting_source_ids": ["pubmed:1"],
                }
            ],
            "strongest_direction": {
                "direction": "Nocturnal CGM variability as an early DKD signal",
                "recommended_first_study": "Retrospective CGM-UACR cohort study",
            },
            "evidence_map": {
                "sources": [
                    {
                        "source_id": "pubmed:1",
                        "source_type": "pubmed",
                        "title": "CGM variability paper",
                    }
                ]
            },
            "open_questions": [{"question": "Is it independent of HbA1c?"}],
            "next_steps": ["Assemble CGM and UACR data dictionary"],
        },
        "source_material": {
            "recent_agent_runs": [
                {
                    "id": "run-1",
                    "mode": "discovery_lab",
                    "status": "succeeded",
                    "original_user_prompt": "Generate a hypothesis",
                }
            ]
        },
    }

    budgeted = ContextBudgeter(context).for_agent_prompt(
        mode=AgentRunMode.NOVELTY_RADAR,
        original_user_prompt="Check if this idea is novel.",
        resolved_prompt="Check if this idea is novel.",
    )

    assert len(budgeted.prompt) <= budgeted.budget_chars
    assert "pubmed:1" in budgeted.prompt
    assert "discovery_lab" not in budgeted.prompt
    assert '"mode":"discovery"' in budgeted.prompt


def test_resolve_followup_prompt_leaves_standalone_prompt_unchanged() -> None:
    context = {"research_state": {"has_memory": True, "strongest_direction": {"direction": "x"}}}

    assert resolve_followup_prompt("Generate diabetes hypotheses", context) == (
        "Generate diabetes hypotheses"
    )


def test_discovery_extractor_normalizes_memory_shape_without_raw_inputs() -> None:
    output = {
        "evidence_status": "real_external_evidence",
        "generated_hypotheses": [
            {
                "short_title": "Nocturnal variability",
                "hypothesis": "Nocturnal CGM variability predicts early albuminuria.",
                "possible_mechanism": "Oxidative stress and endothelial dysfunction.",
                "supporting_source_ids": ["pubmed:1"],
                "next_experiment": "Retrospective cohort study.",
            }
        ],
        "evidence_backed_claims": [
            {"claim": "CGM variability is linked to complications.", "source_ids": ["pubmed:1"]}
        ],
        "sources_used": [
            {
                "source_id": "opentargets:ACE",
                "source_type": "open_targets",
                "title": "ACE target evidence",
                "external_id": "ACE",
                "url": "https://example.test/ace",
                "evidence_tier": "mechanism_evidence",
                "species_context": "mixed",
                "translation_limitation": "Mechanism evidence requires human validation.",
            },
            {
                "source_id": "mgi:J:1",
                "source_type": "mgi",
                "title": "Mouse model evidence",
                "external_id": "J:1",
                "evidence_tier": "animal_model_evidence",
                "species_context": "mouse",
                "translation_limitation": "Animal evidence is not direct human proof.",
            },
            {
                "source_id": "imaging_dataset_registry:eyepacs",
                "source_type": "imaging_dataset_registry",
                "title": "EyePACS Diabetic Retinopathy Detection",
                "evidence_tier": "imaging_dataset_evidence",
                "species_context": "human",
                "imaging_source_type": "retinal_dataset",
                "dataset_reuse_opportunity": "Could benchmark a retina-CGM research idea.",
                "access_notes": "Available through Kaggle.",
                "license_notes": "Verify Kaggle terms before reuse.",
                "translation_limitation": "Public dataset relevance may not equal local validity.",
            }
        ],
        "research_program": {
            "strongest_research_direction": "Nocturnal CGM variability",
            "recommended_first_study": "Retrospective CGM-UACR cohort study",
            "next_3_steps": ["Define exposure windows"],
        },
    }

    hypotheses = _active_hypotheses(output)
    evidence = _evidence_map(output)
    strongest = _strongest_direction(output)

    assert hypotheses[0]["hypothesis"] == "Nocturnal CGM variability predicts early albuminuria."
    assert hypotheses[0]["possible_mechanism"] == "Oxidative stress and endothelial dysfunction."
    assert evidence["open_targets"][0]["external_id"] == "ACE"
    assert evidence["animal_model_evidence"][0]["source_id"] == "mgi:J:1"
    assert evidence["mechanism_evidence"][0]["source_id"] == "opentargets:ACE"
    assert evidence["imaging_dataset_evidence"][0]["imaging_source_type"] == "retinal_dataset"
    assert evidence["dataset_reuse_opportunities"][0]["license_notes"] == (
        "Verify Kaggle terms before reuse."
    )
    assert any("not direct human proof" in item for item in evidence["translation_limitations"])
    assert strongest["recommended_first_study"] == "Retrospective CGM-UACR cohort study"


def test_discovery_memory_preserves_creative_provenance_fields() -> None:
    output = {
        "generated_hypotheses": [
            {
                "short_title": "Ramadan CGM-retina stress",
                "hypothesis": "Ramadan fasting variability may identify retinopathy risk phenotypes.",
                "creative_leap_type": "population_context",
                "mechanism_basis": "Intermittent fasting, dehydration, and microvascular stress.",
                "speculation_level": "medium",
                "falsification_path": "No association after adjustment for HbA1c and duration.",
                "translation_stage": "retrospective_human",
                "unresolved_assumptions": ["Fasting windows are captured accurately."],
            }
        ],
        "evidence_ledger": [
            {
                "finding": "Returned evidence contextualizes retinopathy mechanisms.",
                "evidence_role": "contextualizes",
                "source_ids": ["pubmed:1"],
                "confidence": "medium",
            }
        ],
        "mechanism_map": [
            {
                "mechanism": "Microvascular oxidative stress",
                "pathway_or_process": "retinal microvascular injury",
                "relevant_targets_or_genes": ["VEGFA"],
                "open_targets_source_ids": ["open_targets:VEGFA"],
            }
        ],
        "mechanistic_leaps": [
            {
                "leap": "Use Ramadan-specific CGM volatility as a stress-test phenotype.",
                "creative_leap_type": "temporal_pattern",
                "evidence_basis": ["pubmed:1"],
                "mechanism_basis": "Short-term glycemic oscillation may amplify vascular stress.",
                "speculation_level": "medium",
                "falsification_path": "No Ramadan-period effect modification.",
                "unresolved_assumptions": ["Medication timing is measured."],
            }
        ],
        "negative_space_gaps": [
            {
                "gap": "Few GCC-specific fasting-CGM-retina studies are available.",
                "research_opportunity": "A local linked registry study.",
                "data_or_search_needed": "GCC cohort with CGM and retinal imaging.",
            }
        ],
        "validation_ladder": [{"stage": "retrospective_signal", "test": "Linked cohort pilot"}],
        "translation_path": {
            "current_stage": "retrospective_human",
            "next_translation_step": "Prospective Ramadan CGM protocol",
        },
    }

    hypothesis = _active_hypotheses(output)[0]
    evidence = _evidence_map(output)
    mechanism = _mechanisms(output)[0]
    strongest = _strongest_direction(
        {**output, "research_program": {"strongest_research_direction": "Ramadan CGM-retina stress"}}
    )

    assert hypothesis["creative_leap_type"] == "population_context"
    assert hypothesis["falsification_path"] == "No association after adjustment for HbA1c and duration."
    assert evidence["evidence_ledger"][0]["finding"].startswith("Returned evidence")
    assert mechanism["pathway_or_process"] == "retinal microvascular injury"
    assert strongest["translation_path"]["current_stage"] == "retrospective_human"
    assert "Linked cohort pilot" in _next_steps(output)
    assert _open_questions(output)[0]["question"].startswith("Few GCC-specific")


def test_discovery_memory_preserves_execution_brief_fields() -> None:
    output = {
        "discovery_execution_brief": {
            "research_thesis": "Ramadan CGM variability may reveal retinal stress.",
            "evidence_map": [
                {
                    "claim": "Returned mechanism evidence supports plausibility.",
                    "supporting_source_ids": ["open_targets:VEGFA"],
                    "evidence_strength": "indirect",
                    "evidence_tier": "mechanism_evidence",
                    "species_context": "mixed",
                    "gap": "Not clinical proof.",
                    "how_this_study_fills_the_gap": "Prospective GCC validation.",
                }
            ],
            "primary_hypothesis": {
                "label": "Primary Hypothesis",
                "hypothesis": "Early-Ramadan CGM volatility predicts OCTA change.",
            },
            "mechanistic_model": {
                "steps": ["Ramadan meal timing", "glucose oscillation", "OCTA change"]
            },
            "operational_study_design": {"required_dataset": "CGM plus OCTA"},
            "ai_data_science_plan": {"model_type": "regularized model"},
            "scientific_rigor_panel": {"reviewer_objection": "Indirect evidence."},
            "execution_roadmap": {"pilot_study": "Prospective pilot"},
        }
    }

    hypotheses = _active_hypotheses(output)
    evidence = _evidence_map(output)
    mechanism = _mechanisms(output)[0]
    strongest = _strongest_direction(output)

    assert hypotheses[0]["hypothesis"] == "Early-Ramadan CGM volatility predicts OCTA change."
    assert evidence["execution_evidence_map"][0]["claim"].startswith("Returned mechanism")
    assert mechanism["ordered_steps"] == [
        "Ramadan meal timing",
        "glucose oscillation",
        "OCTA change",
    ]
    assert strongest["direction"].startswith("Ramadan CGM variability")
    assert "Prospective pilot" in _next_steps(output)


def test_research_brain_2_extracts_structured_memory_categories() -> None:
    agent_run = SimpleNamespace(id="run-1", mode=AgentRunMode.DISCOVERY_LAB)
    output = {
        "discovery_execution_brief": {
            "research_thesis": "Ramadan CGM variability may reveal retinal stress.",
            "dasman_gcc_relevance": "Dasman can study a Kuwait-relevant Ramadan diabetes question.",
            "evidence_map": [
                {
                    "claim": "Mechanism evidence supports retinal stress plausibility.",
                    "supporting_source_ids": ["open_targets:VEGFA"],
                    "evidence_strength": "indirect",
                    "evidence_tier": "mechanism_evidence",
                    "species_context": "mixed",
                    "support_classification": "mechanism_support",
                    "overclaiming_risk": "moderate",
                    "critic_assessment": "Mechanism support is indirect.",
                    "recommended_reframe": "Frame as plausibility, not clinical proof.",
                    "gap": "Direct GCC clinical validation is missing.",
                    "how_this_study_fills_the_gap": "Prospective GCC validation.",
                }
            ],
            "primary_hypothesis": {
                "label": "Primary Hypothesis",
                "hypothesis": "Early-Ramadan CGM volatility predicts OCTA change.",
            },
            "operational_study_design": {
                "population": "Adults with type 2 diabetes in Kuwait",
                "required_dataset": "CGM plus OCTA",
                "study_design": "Prospective cohort",
            },
            "ai_data_science_plan": {
                "model_type": "regularized predictive model",
                "validation_strategy": "temporal validation",
            },
            "execution_roadmap": {"pilot_study": "Prospective Ramadan pilot"},
        }
    }

    brain = _artifacts(agent_run, output)["research_brain"]

    assert brain["version"] == "2.0"
    assert brain["memory_policy"]["raw_dataset_rows_included"] is False
    assert brain["research_focus"][0]["statement"].startswith("Ramadan CGM variability")
    assert brain["active_hypotheses"][0]["confidence"] == "inferred"
    assert brain["evidence_gaps"][0]["metadata"]["overclaiming_risk"] == "moderate"
    assert brain["datasets_and_modalities"][0]["statement"] == "CGM plus OCTA"
    assert brain["population_context"][0]["statement"] == "Adults with type 2 diabetes in Kuwait"
    assert brain["methods_preferences"][0]["statement"] == "Prospective cohort"
    assert brain["rejected_or_weak_ideas"][0]["statement"] == "Mechanism support is indirect."
    assert brain["promising_next_steps"][0]["statement"] == "Prospective Ramadan pilot"


def test_memory_extracts_experiment_designer_outputs() -> None:
    output = {
        "research_question": "Does nocturnal CGM variability predict UACR progression?",
        "study_title": "Nocturnal CGM Variability and Early Kidney Risk",
        "background_rationale": "This design tests a plausible early-risk signal.",
        "hypothesis": "Higher nocturnal variability predicts rising UACR.",
        "study_design_type": "retrospective cohort",
        "publication_angle": "A low-burden digital biomarker study.",
        "next_steps": ["Confirm CGM window definitions", "Draft analysis plan"],
        "limitations": ["Residual confounding is likely."],
    }

    hypotheses = _active_hypotheses(output)
    strongest = _strongest_direction(output)

    assert hypotheses[0]["hypothesis"] == "Higher nocturnal variability predicts rising UACR."
    assert strongest["direction"] == "Nocturnal CGM Variability and Early Kidney Risk"
    assert strongest["recommended_first_study"] == "retrospective cohort"
    assert "Confirm CGM window definitions" in _next_steps(output)


def test_memory_extracts_literature_and_attachment_outputs() -> None:
    literature_output = {
        "question_interpretation": "CGM patterns and early kidney disease",
        "research_gaps": [
            {
                "gap": "Few studies link nocturnal CGM metrics to early UACR changes.",
                "why_it_matters": "It defines the next evidence gap.",
            }
        ],
        "recommended_next_steps": ["Run a targeted CGM-UACR literature search"],
        "sources_used": [{"source_id": "pubmed:1", "source_type": "pubmed", "title": "CGM study"}],
    }
    combined_output = {
        "overall_summary": "The file and image point toward vascular risk phenotyping.",
        "research_hypotheses": ["Retinal vascular changes and CGM variability cluster together."],
        "cross_attachment_connections": ["Both artifacts suggest microvascular stress."],
        "suggested_next_steps": ["Compare image-derived features with CGM variability."],
    }

    evidence = _evidence_map(literature_output)
    questions = _open_questions(literature_output)
    hypotheses = _active_hypotheses(combined_output)

    assert evidence["sources"][0]["source_id"] == "pubmed:1"
    assert questions[0]["question"].startswith("Few studies")
    assert hypotheses[0]["hypothesis"].startswith("Retinal vascular changes")
    assert "Compare image-derived features" in _next_steps(combined_output)[0]

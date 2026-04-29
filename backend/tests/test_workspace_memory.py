from dasman.memory.extractor import (
    _active_hypotheses,
    _evidence_map,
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
    assert strongest["recommended_first_study"] == "Retrospective CGM-UACR cohort study"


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

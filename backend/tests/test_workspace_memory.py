from dasman.memory.extractor import _active_hypotheses, _evidence_map, _strongest_direction
from dasman.memory.workspace_context import resolve_followup_prompt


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

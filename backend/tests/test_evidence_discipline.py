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
        "generated_hypotheses": [
            {
                "hypothesis": "Compare returned mechanisms with PMID: 999999 and 10.9999/fake.",
                "why_it_matters": "Returned source PMID: 12345 remains allowed.",
                "hypothesis_basis": "evidence_grounded",
                "source_ids": ["pubmed:12345", "pubmed:999999"],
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
    assert "PMID: 12345" in rendered
    assert "Source IDs: pubmed:12345" in rendered
    assert "pubmed:999999" not in rendered
    assert "Returned diabetes paper" in rendered


def test_no_external_sources_render_without_fake_citations() -> None:
    normalized = _normalize_discovery_output(
        {
            "generated_hypotheses": [
                {
                    "hypothesis": "Explore a mechanism without pretending a paper exists.",
                    "why_it_matters": "No source should be cited as PMID: 111111.",
                    "hypothesis_basis": "speculative_but_testable",
                    "source_ids": ["pubmed:111111"],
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
    assert "no_external_evidence_found" in rendered
    assert "Basis: speculative_but_testable" in rendered
    assert "Source IDs: none" in rendered
    assert "No external sources were used." in rendered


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

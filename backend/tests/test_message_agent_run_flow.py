import os
from collections.abc import AsyncIterator
from uuid import UUID

import pytest
from httpx import ASGITransport, AsyncClient
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine

from dasman.api.routers import agent_runs as agent_runs_router
from dasman.api.routers.conversation import get_llm_registry as get_conversation_llm_registry
from dasman.api.routers.agent_runs import get_llm_registry, get_prompt_registry
from dasman.agents.orchestrator import _normalize_literature_output
from dasman.config import Settings
from dasman.db import models  # noqa: F401
from dasman.db.base import Base
from dasman.db.models.audit import AuditLog
from dasman.db.models.agent import AgentStep, ToolCall
from dasman.db.models.content import ChatThread, Dataset, File, Message, Report
from dasman.db.models.enums import DatasetStatus, FileKind, MessageRole, WorkspaceMemberRole
from dasman.db.models.user import Role, User, UserRole
from dasman.db.models.workspace import WorkspaceMember
from dasman.db.session import get_db_session
from dasman.evidence.schema import ExternalEvidenceItem
from dasman.llm.prompts import PromptRegistry
from dasman.llm.provider import LLMCompletion, LLMMessage, LLMProviderError
from dasman.llm.registry import LLMRegistry, ModelRegistry
from dasman.main import create_app

TEST_DATABASE_URL = os.getenv("TEST_DATABASE_URL")

pytestmark = pytest.mark.skipif(
    not TEST_DATABASE_URL,
    reason="Set TEST_DATABASE_URL to run message/agent-run integration tests against Postgres.",
)


class FakeLLMProvider:
    async def complete(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        response_format: str | None = None,
        temperature: float = 0.2,
        model_role: str | None = None,
    ) -> LLMCompletion:
        del model_role
        system_prompt = messages[0].content
        if "conversational AI research partner" in system_prompt:
            content = "CGM variability means how much glucose readings fluctuate over time."
        elif "Router Prompt" in system_prompt:
            content = '{"workflow":"discovery_lab","research_goal":"interpreted","reason":"test"}'
        elif "Literature Planner Prompt" in system_prompt:
            content = """
            {
              "question_interpretation": "interpreted literature question",
              "key_concepts": ["CGM variability", "diabetes complications"],
              "query_variants": ["CGM variability diabetes complications"],
              "evidence_queries": ["CGM variability diabetes complications"],
              "trial_queries": ["CGM variability diabetes trial"],
              "sources_searched": ["PubMed", "Semantic Scholar", "ClinicalTrials.gov"]
            }
            """
        elif "Literature Synthesis Prompt" in system_prompt:
            content = """
            {
              "question_interpretation": "interpreted literature question",
              "search_strategy": {
                "key_concepts": ["CGM variability", "diabetes complications"],
                "query_variants": ["CGM variability diabetes complications"],
                "sources_searched": ["PubMed", "Semantic Scholar", "ClinicalTrials.gov"]
              },
              "key_themes": [
                {
                  "theme": "Returned evidence should drive themes",
                  "summary": "No valid source IDs are available in stubbed evidence.",
                  "source_ids": ["pubmed:fake"]
                }
              ],
              "important_papers_or_trials": [
                {
                  "summary": "Fake paper PMID: 123456",
                  "source_ids": ["pubmed:fake"],
                  "why_it_matters": "Should be dropped without valid source provenance."
                }
              ],
              "agreements_in_literature": [],
              "contradictions_or_uncertainties": [],
              "research_gaps": [
                {
                  "gap": "Need a better source-linked search strategy.",
                  "why_it_matters": "No useful external evidence was returned.",
                  "source_ids": []
                }
              ],
              "gcc_kuwait_relevance": {
                "status": "underrepresented",
                "explanation": "No source-linked GCC/Kuwait evidence was returned.",
                "source_ids": []
              },
              "clinical_trials_landscape": {
                "summary": "No source-linked ClinicalTrials.gov trial landscape was returned.",
                "trial_source_ids": ["clinical_trials:NCT00000000"]
              },
              "suggested_follow_up_questions": ["Which query terms should be broadened?"],
              "recommended_next_steps": ["Rerun with broader source-linked searches."],
              "sources_used": [{"source_id": "pubmed:fake", "title": "Fake bibliography"}],
              "overall_limitations": ["No evidence found from current search."]
            }
            """
        elif "Literature Critic Prompt" in system_prompt:
            content = """
            {
              "overall_critique": "No source-linked evidence means the brief remains uncertain.",
              "evidence_strength_issues": ["stubbed evidence"],
              "missing_angles": ["regional evidence"],
              "overclaim_risks": ["invented citations"],
              "recommended_search_revisions": ["broaden query variants"]
            }
            """
        elif "Novelty Planner Prompt" in system_prompt:
            content = """
            {
              "idea_interpretation": "interpreted novelty idea",
              "extracted_concepts": {
                "population": "adults with diabetes",
                "exposure_or_intervention": "CGM variability",
                "outcome": "microvascular risk",
                "disease_area": "diabetes complications",
                "data_modality": "wearables",
                "geography": "GCC"
              },
              "evidence_queries": ["CGM variability diabetes novelty"],
              "trial_queries": ["CGM variability diabetes trial"]
            }
            """
        elif "Novelty Synthesis Prompt" in system_prompt:
            content = """
            {
              "idea_interpretation": "interpreted novelty idea",
              "novelty_score": 4,
              "novelty_level": "high",
              "novelty_reason": "No source-linked similar work was returned.",
              "similar_existing_work": [],
              "underexplored_gaps": [
                {
                  "gap": "Regional validation remains uncertain.",
                  "why_it_matters": "GCC context may affect generalizability.",
                  "source_ids": []
                }
              ],
              "gcc_kuwait_gap": {
                "status": "unclear",
                "explanation": "No source-linked GCC/Kuwait evidence was returned.",
                "source_ids": []
              },
              "clinical_trials_overlap": {
                "status": "none_found",
                "matching_trial_source_ids": [],
                "explanation": "No source-linked trial overlap was returned."
              },
              "suggested_novel_angles": [
                {
                  "modified_idea": "Focus on GCC-specific CGM variability patterns.",
                  "why_more_novel": "Adds regional context.",
                  "validation_needed": "Prospective validation."
                }
              ],
              "final_recommendation": {
                "recommendation": "refine_before_pursuing",
                "reason": "Refine because evidence is stubbed."
              }
            }
            """
        elif "Experiment Planner Prompt" in system_prompt:
            content = """
            {
              "research_objective": "Design a CGM variability study",
              "extracted_concepts": {
                "population": "adults with diabetes",
                "exposure_or_intervention": "CGM variability",
                "outcome": "microvascular risk",
                "disease_area": "diabetes complications",
                "data_modality": "EHR and CGM",
                "geography": "GCC"
              },
              "preferred_design_type": "retrospective cohort",
              "evidence_queries": ["CGM variability microvascular cohort"]
            }
            """
        elif "Experiment Synthesis Prompt" in system_prompt:
            content = """
            {
              "study_title": "CGM variability and microvascular risk",
              "research_question": "Does CGM variability predict microvascular risk?",
              "background_rationale": "A methods-ready design can test the association.",
              "hypothesis": "Higher CGM variability predicts microvascular risk.",
              "study_design_type": "retrospective cohort",
              "target_population": "Adults with type 2 diabetes.",
              "inclusion_criteria": ["type 2 diabetes", "available CGM summary"],
              "exclusion_criteria": ["missing outcome data"],
              "exposure_or_intervention": "CGM variability",
              "comparator_or_control": "Lower variability group",
              "primary_outcome": "incident microvascular complication",
              "secondary_outcomes": ["HbA1c change"],
              "variables_to_collect": [
                {"variable": "age", "type": "confounder", "reason_needed": "risk adjustment"}
              ],
              "confounders_to_control": [
                {
                  "confounder": "diabetes duration",
                  "why_it_matters": "affects complication risk",
                  "how_to_control": "multivariable adjustment"
                }
              ],
              "data_collection_plan": "Extract structured EHR and CGM summaries.",
              "sample_size_considerations": "Estimate precision before analysis.",
              "statistical_analysis_plan": "Multivariable regression with sensitivity analyses.",
              "feasibility_risks": ["data missingness"],
              "ethical_privacy_notes": ["de-identification"],
              "expected_contribution": "A publishable diabetes methods study.",
              "publication_angle": "CGM-derived risk stratification.",
              "limitations": ["observational design"],
              "next_steps": ["confirm variables", "draft protocol"],
              "evidence_backed_design_notes": [],
              "ai_generated_design_reasoning": [
                {
                  "idea": "Use retrospective cohort design first.",
                  "speculative_level": "medium",
                  "validation_needed": "Methods review."
                }
              ]
            }
            """
        elif "Experiment Critic Prompt" in system_prompt:
            content = """
            {
              "overall_critique": "Design is feasible but needs stronger confounding control.",
              "design_weaknesses": ["observational inference"],
              "bias_and_confounding_risks": ["treatment intensity"],
              "feasibility_concerns": ["CGM availability"],
              "analysis_plan_concerns": ["missing data plan"],
              "ethics_privacy_concerns": ["data governance"],
              "recommended_revisions": ["predefine sensitivity analyses"]
            }
            """
        elif "Report Planner Prompt" in system_prompt:
            content = """
            {
              "report_type": "research_proposal",
              "report_goal": "Draft a diabetes research proposal",
              "required_sections": ["executive summary", "methods", "limitations"],
              "evidence_queries": ["CGM variability diabetes proposal"],
              "needs_evidence_lookup": true
            }
            """
        elif "Report Synthesis Prompt" in system_prompt:
            content = """
            {
              "report_title": "CGM Variability Research Proposal",
              "report_type": "research_proposal",
              "executive_summary": "This is a research-use proposal draft.",
              "background": "CGM variability may be relevant to diabetes research.",
              "research_gap": "The workspace idea needs source-linked validation.",
              "objective": "Draft a study-ready proposal.",
              "hypothesis_or_research_question": "Can CGM variability improve risk stratification?",
              "methods_or_study_design": "Use a retrospective cohort design for initial testing.",
              "evidence_summary": "No source-linked evidence was returned in this stubbed test.",
              "novelty_summary": "Novelty requires external comparison.",
              "expected_contribution": "A clearer proposal for expert review.",
              "limitations": ["stubbed evidence"],
              "ethical_or_privacy_notes": ["de-identify records"],
              "next_steps": ["review evidence", "revise proposal"],
              "overall_limitations": ["requires validation"],
              "references_or_sources_used": [
                {"source_id": "pubmed:fake", "title": "Fake source"}
              ]
            }
            """
        elif "Report Critic Prompt" in system_prompt:
            content = """
            {
              "overall_critique": "Clear draft but needs stronger evidence review.",
              "clarity_issues": ["tighten objective"],
              "scientific_strength_issues": ["stubbed evidence"],
              "missing_sections": [],
              "overclaim_risks": ["novelty may be overstated"],
              "recommended_revisions": ["verify sources"]
            }
            """
        elif "Dataset Explorer Synthesis Prompt" in system_prompt:
            user_payload = messages[1].content
            assert "raw_patient_row" not in user_payload
            assert "top_values" not in user_payload
            assert '"raw_rows_included": false' in user_payload
            assert '"categorical_values_included": false' in user_payload
            content = """
            {
              "dataset_overview": "Profile-only dataset overview.",
              "data_quality_summary": "Missingness and outliers require review.",
              "important_columns": ["age", "hba1c"],
              "missingness_concerns": ["hba1c has missing values"],
              "outlier_concerns": ["age should be checked for outliers"],
              "possible_research_questions": ["Is HbA1c missingness patterned by age?"],
              "suggested_analyses": ["descriptive missingness analysis"],
              "variables_to_clean_or_transform": ["hba1c"],
              "limitations": ["Profiling is not proof of relationships."],
              "next_steps": ["confirm data dictionary"]
            }
            """
        elif "Dataset Explorer Critic Prompt" in system_prompt:
            content = """
            {
              "overall_critique": "Good profile summary but avoid relationship claims.",
              "data_quality_risks": ["missingness"],
              "overclaim_risks": ["profiling cannot prove associations"],
              "missing_metadata": ["data dictionary"],
              "recommended_revisions": ["add no-causal-claims warning"]
            }
            """
        elif "Planner Prompt" in system_prompt:
            content = '{"plan":["route","synthesize"],"key_domains":["HbA1c"],"stub_evidence_queries":["HbA1c"]}'
        elif "Discovery Synthesis Prompt" in system_prompt:
            content = """
            {
              "research_goal_interpretation": "interpreted",
              "creativity_level": "balanced",
              "generated_hypotheses": [
                {
                  "hypothesis": "Test hypothesis",
                  "why_it_matters": "It matters PMID: 123456",
                  "possible_mechanism": "Possible mechanism",
                  "novelty_score": 3,
                  "impact_score": 4,
                  "feasibility_score": 3,
                  "evidence_strength": "weak",
                  "required_data": ["dataset"],
                  "confounders": ["confounder"],
                  "next_experiment": "pilot study",
                  "critic_review": "pending"
                }
              ],
              "overall_limitations": ["stubbed evidence"],
              "suggested_next_steps": ["connect real tools"],
              "evidence_status": "stubbed_example_evidence"
            }
            """
        elif "Critic Prompt" in system_prompt:
            content = """
            {
              "critic_reviews": [
                {
                  "hypothesis_index": 0,
                  "weak_assumptions": ["assumption"],
                  "possible_confounders": ["confounder"],
                  "missing_evidence": ["real literature"],
                  "feasibility_risks": ["data access"],
                  "ethical_or_safety_notes": ["research use only"],
                  "summary": "Needs real evidence"
                }
              ],
              "overall_critique": "Stubbed evidence limits confidence"
            }
            """
        else:
            content = """
            {
              "research_use_note": "Research-use only",
              "unsafe_claims": [],
              "required_uncertainty_labels": ["stubbed evidence"],
              "approved_for_research_discussion": true
            }
            """
        return LLMCompletion(content=content, model=model, input_tokens=10, output_tokens=20)


class FailingLLMProvider:
    async def complete(
        self,
        *,
        model: str,
        messages: list[LLMMessage],
        response_format: str | None = None,
        temperature: float = 0.2,
        model_role: str | None = None,
    ) -> LLMCompletion:
        del model_role
        raise LLMProviderError("provider failed")


def fake_llm_registry(provider=None) -> LLMRegistry:
    return LLMRegistry(
        provider=provider or FakeLLMProvider(),
        models=ModelRegistry(
            main="fake-main",
            router_planner="fake-router",
            critic="fake-critic",
            safety="fake-safety",
        ),
    )


@pytest.fixture
async def sessionmaker_fixture() -> AsyncIterator[async_sessionmaker]:
    engine = create_async_engine(TEST_DATABASE_URL, pool_pre_ping=True)
    sessionmaker = async_sessionmaker(engine, expire_on_commit=False)

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
        await connection.run_sync(Base.metadata.create_all)

    async with sessionmaker() as session:
        session.add_all(
            [
                Role(name="Admin", description="Admin role"),
                Role(name="Researcher", description="Researcher role"),
                Role(name="Clinician", description="Clinician role"),
                Role(name="Viewer", description="Viewer role"),
            ]
        )
        await session.commit()

    yield sessionmaker

    async with engine.begin() as connection:
        await connection.run_sync(Base.metadata.drop_all)
    await engine.dispose()


@pytest.fixture
async def client(sessionmaker_fixture: async_sessionmaker) -> AsyncIterator[AsyncClient]:
    settings = Settings(app_env="test", jwt_secret_key="test-secret-key-that-is-long-enough")
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_llm_registry] = lambda: fake_llm_registry()
    app.dependency_overrides[get_conversation_llm_registry] = lambda: fake_llm_registry()
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as test_client:
        yield test_client


async def register_user(client: AsyncClient, *, email: str) -> dict:
    response = await client.post(
        "/api/auth/register",
        json={
            "email": email,
            "password": "very-strong-password",
            "display_name": email.split("@")[0],
            "organization_name": "Test Institute",
        },
    )
    assert response.status_code == 201, response.text
    return response.json()


def auth_headers(auth_response: dict) -> dict[str, str]:
    return {"authorization": f"Bearer {auth_response['access_token']}"}


async def create_workspace(client: AsyncClient, auth_response: dict, *, name: str) -> dict:
    response = await client.post(
        "/api/workspaces",
        headers=auth_headers(auth_response),
        json={"name": name, "type": "research", "visibility": "private", "settings_json": {}},
    )
    assert response.status_code == 201, response.text
    return response.json()["workspace"]


@pytest.mark.asyncio
async def test_unauthorized_user_cannot_read_or_post_messages(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Messages")

    read_response = await client.get(f"/api/workspaces/{workspace['id']}/messages")
    post_response = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        json={"content_md": "hello"},
    )

    assert read_response.status_code == 401
    assert post_response.status_code == 401


@pytest.mark.asyncio
async def test_viewer_can_read_but_cannot_post_messages(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Viewer Read")

    async with sessionmaker_fixture() as session:
        viewer_user = (
            await session.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        viewer_role = (
            await session.execute(select(Role).where(Role.name == "Viewer"))
        ).scalar_one()
        await session.execute(delete(UserRole).where(UserRole.user_id == viewer_user.id))
        session.add(UserRole(user_id=viewer_user.id, role_id=viewer_role.id))
        session.add(
            WorkspaceMember(
                workspace_id=UUID(workspace["id"]),
                user_id=viewer_user.id,
                role=WorkspaceMemberRole.VIEWER,
            )
        )
        await session.commit()

    read_response = await client.get(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(viewer),
    )
    post_response = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(viewer),
        json={"content_md": "viewer write"},
    )

    assert read_response.status_code == 200
    assert post_response.status_code == 403


@pytest.mark.asyncio
async def test_authorized_user_can_create_and_read_messages(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Messages")

    created = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(admin),
        json={"content_md": "hello workspace"},
    )
    listed = await client.get(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(admin),
    )

    assert created.status_code == 200
    assert listed.status_code == 200
    assert listed.json()["messages"][0]["content_md"] == "hello workspace"


@pytest.mark.asyncio
async def test_workspace_chat_threads_isolate_visible_chat_and_link_runs(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="threads@example.com")
    workspace = await create_workspace(client, admin, name="Threads")

    thread_a_response = await client.post(
        f"/api/workspaces/{workspace['id']}/chat-threads",
        headers=auth_headers(admin),
        json={},
    )
    thread_b_response = await client.post(
        f"/api/workspaces/{workspace['id']}/chat-threads",
        headers=auth_headers(admin),
        json={},
    )
    assert thread_a_response.status_code == 200
    assert thread_b_response.status_code == 200
    thread_a = thread_a_response.json()["thread"]
    thread_b = thread_b_response.json()["thread"]

    message_a = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(admin),
        json={"content_md": "Ramadan CGM retinopathy", "chat_thread_id": thread_a["id"]},
    )
    message_b = await client.post(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(admin),
        json={"content_md": "Kidney biomarkers", "chat_thread_id": thread_b["id"]},
    )
    assert message_a.status_code == 200
    assert message_b.status_code == 200

    listed_a = await client.get(
        f"/api/workspaces/{workspace['id']}/messages?chat_thread_id={thread_a['id']}",
        headers=auth_headers(admin),
    )
    listed_b = await client.get(
        f"/api/workspaces/{workspace['id']}/messages?chat_thread_id={thread_b['id']}",
        headers=auth_headers(admin),
    )
    assert [message["content_md"] for message in listed_a.json()["messages"]] == [
        "Ramadan CGM retinopathy"
    ]
    assert [message["content_md"] for message in listed_b.json()["messages"]] == [
        "Kidney biomarkers"
    ]

    run_response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "literature",
            "prompt": "Review this thread topic",
            "chat_thread_id": thread_b["id"],
            "options": {"focus_area": "broad_overview"},
        },
    )
    assert run_response.status_code == 200, run_response.text
    assert run_response.json()["agent_run"]["chat_thread_id"] == thread_b["id"]

    async with sessionmaker_fixture() as session:
        threads = (
            await session.execute(
                select(ChatThread)
                .where(ChatThread.workspace_id == UUID(workspace["id"]))
                .order_by(ChatThread.updated_at.desc())
            )
        ).scalars()
        titles = [thread.title for thread in threads]
        assert "Ramadan CGM retinopathy" in titles
        assert "Kidney biomarkers" in titles


@pytest.mark.asyncio
async def test_conversational_question_routes_and_answers_without_agent_run(
    client: AsyncClient,
) -> None:
    admin = await register_user(client, email="conversation@example.com")
    workspace = await create_workspace(client, admin, name="Conversation")

    intent_response = await client.post(
        "/api/intent/classify",
        headers=auth_headers(admin),
        json={
            "workspace_id": workspace["id"],
            "prompt": "What does CGM variability mean?",
        },
    )

    assert intent_response.status_code == 200, intent_response.text
    intent = intent_response.json()
    assert intent["intent"] == "conversational_answer"
    assert intent["suggested_run"] is None

    answer_response = await client.post(
        f"/api/workspaces/{workspace['id']}/conversation/answer",
        headers=auth_headers(admin),
        json={"prompt": "What does CGM variability mean?"},
    )

    assert answer_response.status_code == 200, answer_response.text
    assert "CGM variability" in answer_response.json()["message"]["content_md"]

    messages = await client.get(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(admin),
    )
    stored = messages.json()["messages"]
    assert [message["role"] for message in stored] == ["user", "assistant"]
    assert all(message["agent_run_id"] is None for message in stored)


@pytest.mark.asyncio
async def test_private_workspace_messages_are_not_visible_to_other_user(
    client: AsyncClient,
) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="Private Messages")

    response = await client.get(
        f"/api/workspaces/{workspace['id']}/messages",
        headers=auth_headers(other),
    )

    assert response.status_code == 404


@pytest.mark.asyncio
async def test_agent_run_creates_ordered_steps_stub_tool_and_final_message(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Agent Runs")

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "discovery_lab",
            "creativity_level": "balanced",
            "prompt": "stub infrastructure check",
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "router",
        "planner",
        "stub_evidence",
        "synthesis",
        "critic",
        "safety",
        "final_response",
    ]
    assert agent_run["steps"][2]["tool_calls"][0]["is_stubbed"] is True
    assert agent_run["steps"][2]["tool_calls"][0]["output_json"]["source"] == "stub"
    assert (
        agent_run["steps"][2]["tool_calls"][0]["output_json"]["evidence_status"]
        == "stubbed_example_evidence"
    )
    assert "Not real PubMed" in agent_run["steps"][2]["tool_calls"][0]["output_json"]["warning"]
    assert agent_run["steps"][0]["prompt_name"] == "router"
    assert agent_run["steps"][0]["prompt_version"] == "v1"
    assert agent_run["steps"][1]["prompt_name"] == "planner"
    assert agent_run["steps"][3]["prompt_name"] == "discovery_synthesis"
    assert agent_run["steps"][4]["prompt_name"] == "critic"
    assert agent_run["steps"][5]["prompt_name"] == "safety"
    assert agent_run["steps"][3]["output_json"]["evidence_status"] == "stubbed_example_evidence"

    async with sessionmaker_fixture() as session:
        steps = (
            await session.execute(
                select(AgentStep)
                .where(AgentStep.agent_run_id == UUID(agent_run["id"]))
                .order_by(AgentStep.ordinal.asc())
            )
        ).scalars()
        assert [step.ordinal for step in steps] == [1, 2, 3, 4, 5, 6, 7]

        tool_call = (
            await session.execute(
                select(ToolCall)
                .join(AgentStep)
                .where(AgentStep.agent_run_id == UUID(agent_run["id"]))
            )
        ).scalar_one()
        assert tool_call.is_stubbed is True

        final_message = (
            await session.execute(
                select(Message).where(
                    Message.agent_run_id == UUID(agent_run["id"]),
                    Message.role == MessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert "Discovery Lab Result" in final_message.content_md
        assert (
            "Evidence is stubbed/example evidence. No real literature search was performed."
            in final_message.content_md
        )
        assert "PMID: 123456" not in final_message.content_md

        linked_messages = (
            await session.execute(
                select(Message)
                .where(Message.agent_run_id == UUID(agent_run["id"]))
                .order_by(Message.created_at.asc())
            )
        ).scalars()
        assert [message.role for message in linked_messages] == [
            MessageRole.USER,
            MessageRole.ASSISTANT,
        ]


@pytest.mark.asyncio
async def test_workspace_overview_lists_recent_runs_and_saved_outputs(client: AsyncClient) -> None:
    admin = await register_user(client, email="admin@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, admin, name="Overview")
    run_response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "discovery_lab",
            "creativity_level": "balanced",
            "prompt": "overview artifact check",
        },
    )
    assert run_response.status_code == 200, run_response.text

    overview_response = await client.get(
        f"/api/workspaces/{workspace['id']}/overview",
        headers=auth_headers(admin),
    )

    assert overview_response.status_code == 200, overview_response.text
    overview = overview_response.json()
    assert overview["workspace"]["id"] == workspace["id"]
    assert overview["recent_agent_runs"][0]["mode"] == "discovery_lab"
    assert overview["recent_agent_runs"][0]["prompt"] == "overview artifact check"
    assert overview["saved_outputs"]
    assert overview["saved_outputs"][0]["artifact_type"] == "hypothesis"

    no_access_response = await client.get(
        f"/api/workspaces/{workspace['id']}/overview",
        headers=auth_headers(other),
    )
    assert no_access_response.status_code == 404


@pytest.mark.asyncio
async def test_novelty_radar_requires_workspace_access_and_emits_audit_events(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="Novelty Access")

    no_access = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(other),
        json={
            "mode": "novelty_radar",
            "creativity_level": "balanced",
            "prompt": "Is this CGM variability idea novel?",
        },
    )
    assert no_access.status_code == 403

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(owner),
        json={
            "mode": "novelty_radar",
            "creativity_level": "balanced",
            "prompt": "Is this CGM variability idea novel?",
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert agent_run["mode"] == "novelty_radar"
    assert agent_run["model_profile"] == "novelty_radar_phase_2d"
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "novelty_planner",
        "stub_evidence",
        "novelty_synthesis",
        "novelty_critic",
        "safety",
        "final_response",
    ]
    async with sessionmaker_fixture() as session:
        final_message = (
            await session.execute(
                select(Message).where(
                    Message.agent_run_id == UUID(agent_run["id"]),
                    Message.role == MessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert "Novelty Radar Result" in final_message.content_md

        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        action_names = list(audit_result.scalars())
        assert "novelty.run.create" in action_names
        assert "novelty.run.complete" in action_names


@pytest.mark.asyncio
async def test_viewer_cannot_run_novelty_radar(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Novelty Viewer")

    async with sessionmaker_fixture() as session:
        viewer_user = (
            await session.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        viewer_role = (
            await session.execute(select(Role).where(Role.name == "Viewer"))
        ).scalar_one()
        await session.execute(delete(UserRole).where(UserRole.user_id == viewer_user.id))
        session.add(UserRole(user_id=viewer_user.id, role_id=viewer_role.id))
        session.add(
            WorkspaceMember(
                workspace_id=UUID(workspace["id"]),
                user_id=viewer_user.id,
                role=WorkspaceMemberRole.VIEWER,
            )
        )
        await session.commit()

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(viewer),
        json={
            "mode": "novelty_radar",
            "creativity_level": "balanced",
            "prompt": "Viewer should not run novelty checks.",
        },
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_literature_intelligence_requires_access_and_emits_audit_events(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="Literature Access")

    no_access = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(other),
        json={
            "mode": "literature_intelligence",
            "creativity_level": "balanced",
            "prompt": "What does literature say about CGM variability and retinopathy?",
            "options": {"focus_area": "research_gaps"},
        },
    )
    assert no_access.status_code == 403

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(owner),
        json={
            "mode": "literature_intelligence",
            "creativity_level": "balanced",
            "prompt": "What does literature say about CGM variability and retinopathy?",
            "options": {"focus_area": "research_gaps"},
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert agent_run["mode"] == "literature_intelligence"
    assert agent_run["model_profile"] == "literature_intelligence_phase_3c"
    assert agent_run["input_json"]["options"] == {"focus_area": "research_gaps"}
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "literature_planner",
        "stub_evidence",
        "literature_synthesis",
        "literature_critic",
        "safety",
        "final_response",
    ]
    final_output = agent_run["steps"][-1]["output_json"]
    assert final_output["important_papers_or_trials"] == []
    assert final_output["key_themes"] == []
    assert final_output["research_gaps"] == []
    assert final_output["sources_used"] == []
    assert final_output["clinical_trials_landscape"]["trial_source_ids"] == []
    assert (
        final_output["clinical_trials_landscape"]["summary"] == "None found in the current search."
    )
    assert final_output["gcc_kuwait_relevance"]["status"] == "unclear"

    async with sessionmaker_fixture() as session:
        final_message = (
            await session.execute(
                select(Message).where(
                    Message.agent_run_id == UUID(agent_run["id"]),
                    Message.role == MessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert "Literature Intelligence Brief" in final_message.content_md
        assert "Fake bibliography" not in final_message.content_md
        assert "PMID: 123456" not in final_message.content_md
        assert "No trials exist" not in final_message.content_md

        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        action_names = list(audit_result.scalars())
        assert "literature.run.create" in action_names
        assert "literature.run.complete" in action_names


@pytest.mark.asyncio
async def test_viewer_cannot_run_literature_intelligence(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Literature Viewer")

    async with sessionmaker_fixture() as session:
        viewer_user = (
            await session.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        viewer_role = (
            await session.execute(select(Role).where(Role.name == "Viewer"))
        ).scalar_one()
        await session.execute(delete(UserRole).where(UserRole.user_id == viewer_user.id))
        session.add(UserRole(user_id=viewer_user.id, role_id=viewer_role.id))
        session.add(
            WorkspaceMember(
                workspace_id=UUID(workspace["id"]),
                user_id=viewer_user.id,
                role=WorkspaceMemberRole.VIEWER,
            )
        )
        await session.commit()

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(viewer),
        json={
            "mode": "literature_intelligence",
            "creativity_level": "balanced",
            "prompt": "Viewer should not run literature intelligence.",
        },
    )

    assert response.status_code == 403


def test_literature_source_validation_discards_gpt_sources_and_invalid_ids() -> None:
    evidence_items = [
        ExternalEvidenceItem(
            source_type="pubmed",
            source_name="PubMed",
            title="Returned PubMed source",
            external_id="123",
        ),
        ExternalEvidenceItem(
            source_type="clinical_trials",
            source_name="ClinicalTrials.gov",
            title="Returned trial",
            external_id="NCT12345678",
        ),
    ]
    output = _normalize_literature_output(
        {
            "question_interpretation": "question",
            "sources_used": [{"source_id": "pubmed:fake"}],
            "key_themes": [
                {
                    "theme": "valid theme",
                    "summary": "uses returned source",
                    "source_ids": ["pubmed:123", "pubmed:fake"],
                }
            ],
            "important_papers_or_trials": [
                {
                    "summary": "important returned source",
                    "why_it_matters": "valid source-linked item",
                    "source_ids": ["pubmed:123"],
                },
                {
                    "summary": "unsupported fake source",
                    "why_it_matters": "should drop",
                    "source_ids": ["pubmed:fake"],
                },
            ],
            "agreements_in_literature": [{"point": "agreement", "source_ids": ["pubmed:123"]}],
            "contradictions_or_uncertainties": [
                {"issue": "uncertainty", "competing_views": "views", "source_ids": ["pubmed:123"]}
            ],
            "research_gaps": [
                {"gap": "gap", "why_it_matters": "matters", "source_ids": ["bad:id"]}
            ],
            "gcc_kuwait_relevance": {
                "status": "underrepresented",
                "explanation": "needs region-specific evidence",
                "source_ids": ["pubmed:123"],
            },
            "clinical_trials_landscape": {
                "summary": "trial landscape",
                "trial_source_ids": ["clinical_trials:NCT12345678", "pubmed:123"],
            },
            "suggested_follow_up_questions": ["next?"],
            "recommended_next_steps": ["review"],
        },
        question="question",
        planner_output={},
        focus_area="broad_overview",
        evidence_status="real_external_evidence",
        evidence_items=evidence_items,
    )

    assert "sources_used" not in output
    assert output["key_themes"][0]["source_ids"] == ["pubmed:123"]
    assert len(output["important_papers_or_trials"]) == 1
    assert output["research_gaps"] == []
    assert output["clinical_trials_landscape"]["trial_source_ids"] == [
        "clinical_trials:NCT12345678"
    ]


@pytest.mark.asyncio
async def test_literature_intelligence_failure_emits_fail_audit_event(
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    settings = Settings(app_env="test", jwt_secret_key="test-secret-key-that-is-long-enough")
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_llm_registry] = lambda: fake_llm_registry(FailingLLMProvider())
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

    async with AsyncClient(
        transport=ASGITransport(app=app),
        base_url="http://testserver",
    ) as client:
        admin = await register_user(client, email="admin@example.com")
        workspace = await create_workspace(client, admin, name="Failing Literature")
        response = await client.post(
            f"/api/workspaces/{workspace['id']}/agent-runs",
            headers=auth_headers(admin),
            json={
                "mode": "literature_intelligence",
                "creativity_level": "balanced",
                "prompt": "fail literature please",
            },
        )

        assert response.status_code == 200, response.text
        agent_run = response.json()["agent_run"]
        assert agent_run["status"] == "failed"

        async with sessionmaker_fixture() as session:
            audit_result = await session.execute(
                select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
            )
            action_names = list(audit_result.scalars())
            assert "literature.run.create" in action_names
            assert "literature.run.fail" in action_names


@pytest.mark.asyncio
async def test_novelty_radar_failure_emits_fail_audit_event(
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    settings = Settings(app_env="test", jwt_secret_key="test-secret-key-that-is-long-enough")
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_llm_registry] = lambda: fake_llm_registry(FailingLLMProvider())
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        admin = await register_user(client, email="admin@example.com")
        workspace = await create_workspace(client, admin, name="Failing Novelty")
        response = await client.post(
            f"/api/workspaces/{workspace['id']}/agent-runs",
            headers=auth_headers(admin),
            json={
                "mode": "novelty_radar",
                "creativity_level": "balanced",
                "prompt": "fail novelty please",
            },
        )

        assert response.status_code == 200, response.text
        agent_run = response.json()["agent_run"]
        assert agent_run["status"] == "failed"

        async with sessionmaker_fixture() as session:
            audit_result = await session.execute(
                select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
            )
            action_names = list(audit_result.scalars())
            assert "novelty.run.create" in action_names
            assert "novelty.run.fail" in action_names


@pytest.mark.asyncio
async def test_experiment_designer_requires_workspace_access_and_emits_audit_events(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="Experiment Access")

    no_access = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(other),
        json={
            "mode": "experiment_designer",
            "creativity_level": "balanced",
            "prompt": "Design a CGM variability study.",
            "options": {"study_preference": "retrospective"},
        },
    )
    assert no_access.status_code == 403

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(owner),
        json={
            "mode": "experiment_designer",
            "creativity_level": "balanced",
            "prompt": "Design a CGM variability study.",
            "options": {"study_preference": "retrospective"},
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert agent_run["mode"] == "experiment_designer"
    assert agent_run["model_profile"] == "experiment_designer_phase_2e"
    assert agent_run["input_json"]["options"] == {"study_preference": "retrospective"}
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "experiment_planner",
        "stub_evidence",
        "experiment_synthesis",
        "experiment_critic",
        "safety",
        "final_response",
    ]
    assert agent_run["steps"][-1]["output_json"]["study_title"] == (
        "CGM variability and microvascular risk"
    )

    async with sessionmaker_fixture() as session:
        final_message = (
            await session.execute(
                select(Message).where(
                    Message.agent_run_id == UUID(agent_run["id"]),
                    Message.role == MessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert "Experiment Designer Result" in final_message.content_md

        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        action_names = list(audit_result.scalars())
        assert "experiment.run.create" in action_names
        assert "experiment.run.complete" in action_names


@pytest.mark.asyncio
async def test_viewer_cannot_run_experiment_designer(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Experiment Viewer")

    async with sessionmaker_fixture() as session:
        viewer_user = (
            await session.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        viewer_role = (
            await session.execute(select(Role).where(Role.name == "Viewer"))
        ).scalar_one()
        await session.execute(delete(UserRole).where(UserRole.user_id == viewer_user.id))
        session.add(UserRole(user_id=viewer_user.id, role_id=viewer_role.id))
        session.add(
            WorkspaceMember(
                workspace_id=UUID(workspace["id"]),
                user_id=viewer_user.id,
                role=WorkspaceMemberRole.VIEWER,
            )
        )
        await session.commit()

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(viewer),
        json={
            "mode": "experiment_designer",
            "creativity_level": "balanced",
            "prompt": "Viewer should not run experiment design.",
        },
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_experiment_designer_failure_emits_fail_audit_event(
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    settings = Settings(app_env="test", jwt_secret_key="test-secret-key-that-is-long-enough")
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_llm_registry] = lambda: fake_llm_registry(FailingLLMProvider())
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        admin = await register_user(client, email="admin@example.com")
        workspace = await create_workspace(client, admin, name="Failing Experiment")
        response = await client.post(
            f"/api/workspaces/{workspace['id']}/agent-runs",
            headers=auth_headers(admin),
            json={
                "mode": "experiment_designer",
                "creativity_level": "balanced",
                "prompt": "fail experiment please",
            },
        )

        assert response.status_code == 200, response.text
        agent_run = response.json()["agent_run"]
        assert agent_run["status"] == "failed"

        async with sessionmaker_fixture() as session:
            audit_result = await session.execute(
                select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
            )
            action_names = list(audit_result.scalars())
            assert "experiment.run.create" in action_names
            assert "experiment.run.fail" in action_names


@pytest.mark.asyncio
async def test_report_builder_requires_workspace_access_saves_report_and_emits_audit_events(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="Report Access")

    no_access = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(other),
        json={
            "mode": "report_builder",
            "creativity_level": "balanced",
            "prompt": "Draft a proposal from this idea.",
            "options": {"report_type": "research_proposal"},
        },
    )
    assert no_access.status_code == 403

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(owner),
        json={
            "mode": "report_builder",
            "creativity_level": "balanced",
            "prompt": "Draft a proposal from this idea.",
            "options": {"report_type": "research_proposal"},
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert agent_run["mode"] == "report_builder"
    assert agent_run["model_profile"] == "report_builder_phase_2f"
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "report_planner",
        "stub_evidence",
        "report_synthesis",
        "report_critic",
        "safety",
        "final_response",
    ]
    final_output = agent_run["steps"][-1]["output_json"]
    assert final_output["report_title"] == "CGM Variability Research Proposal"
    assert "references_or_sources_used" in final_output
    assert final_output["references_or_sources_used"] == []

    async with sessionmaker_fixture() as session:
        final_message = (
            await session.execute(
                select(Message).where(
                    Message.agent_run_id == UUID(agent_run["id"]),
                    Message.role == MessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert "Report Builder Result" in final_message.content_md
        assert "Fake source" not in final_message.content_md

        reports = list(
            await session.execute(
                select(Report).where(Report.workspace_id == UUID(workspace["id"]))
            )
        ).scalars()
        assert len(reports) == 1
        report = reports[0]
        assert "Report Builder Result" in report.content_md
        assert "CGM Variability Research Proposal" in report.content_md

        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        action_names = list(audit_result.scalars())
        assert "report.run.create" in action_names
        assert "report.run.complete" in action_names

        report_audit = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == report.id)
        )
        assert "report.create" in list(report_audit.scalars())


@pytest.mark.asyncio
async def test_viewer_cannot_run_report_builder(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    viewer = await register_user(client, email="viewer@example.com")
    workspace = await create_workspace(client, admin, name="Report Viewer")

    async with sessionmaker_fixture() as session:
        viewer_user = (
            await session.execute(select(User).where(User.email == "viewer@example.com"))
        ).scalar_one()
        viewer_role = (
            await session.execute(select(Role).where(Role.name == "Viewer"))
        ).scalar_one()
        await session.execute(delete(UserRole).where(UserRole.user_id == viewer_user.id))
        session.add(UserRole(user_id=viewer_user.id, role_id=viewer_role.id))
        session.add(
            WorkspaceMember(
                workspace_id=UUID(workspace["id"]),
                user_id=viewer_user.id,
                role=WorkspaceMemberRole.VIEWER,
            )
        )
        await session.commit()

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(viewer),
        json={
            "mode": "report_builder",
            "creativity_level": "balanced",
            "prompt": "Viewer should not generate reports.",
        },
    )

    assert response.status_code == 403


@pytest.mark.asyncio
async def test_report_builder_failure_emits_fail_audit_event(
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    settings = Settings(app_env="test", jwt_secret_key="test-secret-key-that-is-long-enough")
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_llm_registry] = lambda: fake_llm_registry(FailingLLMProvider())
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        admin = await register_user(client, email="admin@example.com")
        workspace = await create_workspace(client, admin, name="Failing Report")
        response = await client.post(
            f"/api/workspaces/{workspace['id']}/agent-runs",
            headers=auth_headers(admin),
            json={
                "mode": "report_builder",
                "creativity_level": "balanced",
                "prompt": "fail report please",
            },
        )

        assert response.status_code == 200, response.text
        agent_run = response.json()["agent_run"]
        assert agent_run["status"] == "failed"

        async with sessionmaker_fixture() as session:
            audit_result = await session.execute(
                select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
            )
            action_names = list(audit_result.scalars())
            assert "report.run.create" in action_names
            assert "report.run.fail" in action_names
            report_result = await session.execute(select(Report))
            assert list(report_result.scalars()) == []


@pytest.mark.asyncio
async def test_dataset_explorer_uses_profile_only_and_emits_audit_events(
    client: AsyncClient,
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    admin = await register_user(client, email="admin@example.com")
    workspace = await create_workspace(client, admin, name="Dataset Explorer")

    async with sessionmaker_fixture() as session:
        user = (
            await session.execute(select(User).where(User.email == "admin@example.com"))
        ).scalar_one()
        file_record = File(
            workspace_id=UUID(workspace["id"]),
            uploaded_by=user.id,
            kind=FileKind.DATASET,
            storage_uri="local://test.csv",
            mime="text/csv",
            size_bytes=100,
            sha256="0" * 64,
        )
        session.add(file_record)
        await session.flush()
        dataset = Dataset(
            file_id=file_record.id,
            schema_json={"filename": "test.csv"},
            profile_json={
                "status": "profiled",
                "row_count": 2,
                "column_count": 2,
                "column_names": ["age", "hba1c"],
                "duplicate_row_count": 0,
                "warnings": [],
                "columns": [
                    {
                        "name": "age",
                        "inferred_type": "numeric",
                        "missing_count": 0,
                        "missing_percent": 0,
                        "unique_count": 2,
                        "numeric_stats": {"count": 2, "mean": 45},
                        "outlier_flags": {"method": "iqr", "count": 0},
                    },
                    {
                        "name": "hba1c",
                        "inferred_type": "numeric",
                        "missing_count": 1,
                        "missing_percent": 50,
                        "unique_count": 1,
                        "numeric_stats": {"count": 1, "mean": 7.2},
                        "outlier_flags": {"method": "iqr", "count": 0},
                    },
                    {
                        "name": "notes",
                        "inferred_type": "categorical_or_text",
                        "missing_count": 0,
                        "missing_percent": 0,
                        "unique_count": 1,
                        "top_values": [{"value": "raw_patient_row", "count": 1}],
                    },
                ],
                "raw_patient_row": "must not reach LLM",
            },
            status=DatasetStatus.PROFILED,
        )
        session.add(dataset)
        await session.commit()
        dataset_id = dataset.id

    response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(admin),
        json={
            "mode": "dataset_explorer",
            "creativity_level": "balanced",
            "prompt": "Interpret the dataset profile.",
            "options": {"dataset_id": str(dataset_id)},
        },
    )

    assert response.status_code == 200, response.text
    agent_run = response.json()["agent_run"]
    assert agent_run["status"] == "completed"
    assert agent_run["mode"] == "dataset_explorer"
    assert agent_run["model_profile"] == "dataset_explorer_phase_3a"
    assert [step["agent_name"] for step in agent_run["steps"]] == [
        "dataset_profile",
        "dataset_synthesis",
        "dataset_critic",
        "safety",
        "final_response",
    ]
    profile_step = agent_run["steps"][0]["output_json"]
    assert profile_step["raw_rows_included"] is False
    assert "raw_patient_row" not in str(profile_step)
    final_output = agent_run["steps"][-1]["output_json"]
    assert "not proof of statistical" in " ".join(final_output["limitations"])

    async with sessionmaker_fixture() as session:
        final_message = (
            await session.execute(
                select(Message).where(
                    Message.agent_run_id == UUID(agent_run["id"]),
                    Message.role == MessageRole.ASSISTANT,
                )
            )
        ).scalar_one()
        assert "Dataset Explorer Result" in final_message.content_md
        assert "not causal proof" in final_message.content_md
        audit_result = await session.execute(
            select(AuditLog.action).where(AuditLog.entity_id == UUID(agent_run["id"]))
        )
        actions = list(audit_result.scalars())
        assert "dataset_explorer.run.create" in actions
        assert "dataset_explorer.run.complete" in actions


@pytest.mark.asyncio
async def test_failed_provider_call_sets_run_failed(
    sessionmaker_fixture: async_sessionmaker,
) -> None:
    settings = Settings(app_env="test", jwt_secret_key="test-secret-key-that-is-long-enough")
    app = create_app(settings)

    async def override_get_db_session() -> AsyncIterator:
        async with sessionmaker_fixture() as session:
            yield session

    app.dependency_overrides[get_db_session] = override_get_db_session
    app.dependency_overrides[get_llm_registry] = lambda: fake_llm_registry(FailingLLMProvider())
    app.dependency_overrides[get_prompt_registry] = lambda: PromptRegistry("docs/prompts")

    async with AsyncClient(
        transport=ASGITransport(app=app), base_url="http://testserver"
    ) as client:
        admin = await register_user(client, email="admin@example.com")
        workspace = await create_workspace(client, admin, name="Failing Run")
        response = await client.post(
            f"/api/workspaces/{workspace['id']}/agent-runs",
            headers=auth_headers(admin),
            json={
                "mode": "discovery_lab",
                "creativity_level": "balanced",
                "prompt": "fail please",
            },
        )

        assert response.status_code == 200, response.text
        assert response.json()["agent_run"]["status"] == "failed"
        assert response.json()["agent_run"]["finished_at"] is not None
        assert response.json()["agent_run"]["error"] == "provider failed"

        failed_run_id = response.json()["agent_run"]["id"]
        messages_response = await client.get(
            f"/api/workspaces/{workspace['id']}/messages",
            headers=auth_headers(admin),
        )
        assistant_messages = [
            message
            for message in messages_response.json()["messages"]
            if message["agent_run_id"] == failed_run_id and message["role"] == "assistant"
        ]
        assert assistant_messages == []

        stream_response = await client.get(
            f"/api/agent-runs/{failed_run_id}/stream",
            headers=auth_headers(admin),
        )
        assert "run.failed" in stream_response.text


@pytest.mark.asyncio
async def test_sse_endpoint_requires_auth_and_workspace_access(client: AsyncClient) -> None:
    await register_user(client, email="admin@example.com")
    owner = await register_user(client, email="owner@example.com")
    other = await register_user(client, email="other@example.com")
    workspace = await create_workspace(client, owner, name="SSE")
    run_response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(owner),
        json={
            "mode": "discovery_lab",
            "creativity_level": "balanced",
            "prompt": "stream check",
        },
    )
    agent_run_id = run_response.json()["agent_run"]["id"]

    no_auth = await client.get(f"/api/agent-runs/{agent_run_id}/stream")
    no_access = await client.get(
        f"/api/agent-runs/{agent_run_id}/stream",
        headers=auth_headers(other),
    )
    with_access = await client.get(
        f"/api/agent-runs/{agent_run_id}/stream",
        headers=auth_headers(owner),
    )

    assert no_auth.status_code == 401
    assert no_access.status_code == 404
    assert with_access.status_code == 200
    assert "run.queued" in with_access.text
    assert "run.started" in with_access.text
    assert "step.started" in with_access.text
    assert "tool.called" in with_access.text
    assert "tool.completed" in with_access.text
    assert "step.completed" in with_access.text
    assert "duration_ms" in with_access.text
    assert "run.completed" in with_access.text


@pytest.mark.asyncio
async def test_async_agent_run_mode_enqueues_arq_job(
    client: AsyncClient,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    async def fake_enqueue_agent_run(agent_run_id: str, *, settings: Settings) -> str:
        return f"agent-run:{agent_run_id}"

    monkeypatch.setattr(agent_runs_router, "enqueue_agent_run", fake_enqueue_agent_run)
    owner = await register_user(client, email="async-owner@example.com")
    workspace = await create_workspace(client, owner, name="Async SSE")

    run_response = await client.post(
        f"/api/workspaces/{workspace['id']}/agent-runs",
        headers=auth_headers(owner),
        json={
            "mode": "discovery_lab",
            "creativity_level": "balanced",
            "prompt": "async stream check",
            "options": {"async_execution": True},
        },
    )
    assert run_response.status_code == 200, run_response.text
    agent_run = run_response.json()["agent_run"]
    agent_run_id = agent_run["id"]
    assert agent_run["status"] == "queued"
    assert agent_run["input_json"]["arq_job_id"] == f"agent-run:{agent_run_id}"

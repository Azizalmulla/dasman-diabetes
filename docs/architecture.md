# Architecture

## Product Intent

Diabetes AI Scientist Workstation is a research-first AI scientist workstation for diabetes researchers and clinicians. The primary workflows are research discovery, hypothesis generation, novelty checking, dataset analysis, literature intelligence, study design, and report/proposal generation.

Clinical support and imaging are important modules, but they do not define the product identity. The product should feel like an ambitious research partner, not a hospital diagnosis system, basic chatbot, imaging-only app, or internal document RAG tool.

## Phase 1 Foundation

Phase 1 is the minimum production foundation:

- Next.js dashboard.
- FastAPI backend.
- Postgres database.
- ARQ worker backed by Redis.
- Local object storage in development, S3-compatible storage later.
- Organization/workspace data model.
- Agent-run, agent-step, and tool-call trace model.
- Prompt versioning.
- Audit logs.
- RBAC-ready identity model.
- OpenAI provider abstraction.

The first implementation pass contains only the repo skeleton and Phase 1 schema migration. Feature implementation begins after review.

## Research Workflow Shape

```mermaid
flowchart TD
  User[Researcher] --> UI[Next.js dashboard]
  UI --> API[FastAPI API]
  API --> Router[Router Agent]
  Router --> Planner[Planner Agent]
  Planner --> Research[Research and Hypothesis Agents]
  Research --> Tools[External Tool Adapters]
  Tools --> Synth[GPT-5.5 Synthesis]
  Synth --> Critic[Critic Agent]
  Critic --> Safety[Research-Use Safety Agent]
  Safety --> Result[Structured Output]
  Result --> DB[(Postgres Trace)]
```

## Discovery Lab Phase 1 Flow

Discovery Lab is the flagship workflow.

1. User enters a diabetes research goal.
2. Router classifies the workflow.
3. Planner creates an investigation plan.
4. Research/Hypothesis agents generate candidate research directions.
5. Stubbed tools return deterministic structured example evidence.
6. GPT-5.5 synthesizes ideas and scores novelty, impact, feasibility, and evidence strength.
7. Critic Agent identifies weak assumptions, confounders, missing evidence, feasibility gaps, ethics, and failure modes.
8. Safety Agent applies research-use / clinician-review framing without flattening creative research output.
9. The final structured output and full trace are persisted.

All Phase 1 external evidence from PubMed, Semantic Scholar, ClinicalTrials.gov, Open Targets, Monarch, or guidelines adapters must be labeled `stubbed/example evidence` until real adapters are connected.

## OpenClaw Positioning

OpenClaw is not part of the backend engine. No backend agent, service, or tool should import OpenClaw.

Later, OpenClaw can become an external client/channel that calls stable API endpoints for:

- Discovery Lab runs.
- Novelty checks.
- Proposal generation.
- Notifications when long research jobs finish.
- WhatsApp, Telegram, Slack, or other chat access.

## RAG Positioning

RAG is not the product center. Retrieval is only an evidence layer for:

- External papers.
- External guidelines.
- Uploaded research files.
- Study documents.
- Source grounding.

Internal Dasman document ingestion and internal protocol RAG are out of scope for Phase 1.

## Schema Principles

- Organizations are present from day one for future institution/lab/team support.
- Workspaces are first-class and include status and visibility.
- Agent runs track input/output tokens, estimated cost, model profile, and model used.
- Tool calls record whether a tool output is stubbed.
- Literature source provenance is stored in structured JSON in Phase 1 and can be normalized later.
- Audit logs are append-only and tied to actors/entities.

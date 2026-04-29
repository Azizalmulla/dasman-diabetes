# Architecture

## Product Intent

Diabetes AI Scientist Workstation is a research-first AI scientist workstation for diabetes researchers and clinicians. The primary workflows are research discovery, hypothesis generation, novelty checking, dataset analysis, literature intelligence, study design, and report/proposal generation.

Clinical support and imaging are important modules, but they do not define the product identity. The product should feel like an ambitious research partner, not a hospital diagnosis system, basic chatbot, imaging-only app, or internal document RAG tool.

## Current Foundation

The current foundation includes:

- Next.js dashboard.
- FastAPI backend.
- Postgres database.
- ARQ worker backed by Redis.
- Local file storage for local workstation and private server deployment.
- Organization/workspace data model.
- Agent-run, agent-step, and tool-call trace model.
- Prompt versioning.
- Audit logs.
- Auth, refresh-token rotation, RBAC, and workspace access controls.
- OpenAI provider abstraction.
- OpenAI vision provider abstraction.
- Dataset and image upload foundations.
- Request ID logging and safe public error handling.

New modules should only be added through explicit approved phases.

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

## Implemented Workflows

Discovery Lab is the flagship workflow. Additional current modules are Literature Intelligence,
Novelty Radar, Experiment Designer, Report Builder, Dataset Explorer, Dataset Analysis Jobs, and
Imaging Assistant.

Common workflow shape:

1. User starts a workflow inside a workspace.
2. Backend validates auth, workspace permissions, input length, and required options.
3. Planner/router steps prepare the workflow-specific task.
4. Evidence adapters or dataset/image tools run when that workflow requires them.
5. GPT-5.5 performs synthesis, design, critique, or explanation.
6. Backend normalizes structured output, validates source IDs, and scrubs unsupported citations.
7. Critic and safety steps apply research-use guardrails.
8. Final output is saved as an agent run and assistant message.

Evidence tools currently include PubMed, Semantic Scholar, and ClinicalTrials.gov when real evidence
tools are enabled. Source-linked claims must use backend-owned source IDs. GPT-generated citations,
PMIDs, DOIs, NCT IDs, URLs, and paper metadata are not trusted as sources.

Dataset workflows follow the rule: Python computes, GPT explains. Raw dataset rows are not sent to
GPT. Imaging workflows are research/clinical-support only and are not diagnostic.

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

Internal Dasman document ingestion and internal protocol RAG remain out of scope.

## Schema Principles

- Organizations are present from day one for future institution/lab/team support.
- Workspaces are first-class and include status and visibility.
- Agent runs track input/output tokens, estimated cost, model profile, and model used.
- Tool calls record whether a tool output is stubbed.
- Literature/source provenance is attached through backend-normalized source records.
- Audit logs are append-only and tied to actors/entities.

## Runtime And Deployment Principles

- App startup validates required database, Redis, storage, CORS, upload, JWT, and payload-limit
  settings.
- OpenAI credentials are required only when AI or imaging workflows are used.
- Public API and SSE errors must be safe and generic; server logs carry technical details.
- Request logs include a request ID, method, path, status, and duration.
- Deployment is local-first with cloud AI models. Docker Compose/local storage are first-class for
  workstation and private LAN use.
- Cloud deployment, including Google Cloud, is an optional later profile rather than a required
  production target.
- The local Dockerfiles are development-oriented. Production images/targets are pending and should
  run without hot reload or dev servers.

# Diabetes AI Scientist Workstation

Production-grade, cloud-powered, multi-agent AI research workstation for diabetes discovery, hypothesis generation, novelty checking, dataset analysis, literature intelligence, study design, imaging support, and report generation.

This project is intentionally **not** a generic chatbot, internal document RAG app, imaging-only tool, or throwaway prototype. Phase 1 establishes the production foundation first.

## Product Positioning

- Research-first diabetes AI scientist workstation.
- Discovery Lab is the flagship workflow.
- Clinical support and imaging are modules, not the core product identity.
- Retrieval and RAG are evidence layers when needed, not the main intelligence.
- OpenClaw is an optional future client/channel, not a backend dependency.

## Current Implementation Scope

This repository currently contains the production foundation and first research workflows:

- Docker Compose for local infrastructure.
- FastAPI backend package structure.
- SQLAlchemy models and Alembic migrations.
- Auth, RBAC, audit logs, workspaces, messages, agent runs, reports, datasets, and images.
- Discovery Lab, Novelty Radar, Experiment Designer, Report Builder, Dataset Explorer,
  Dataset Analysis, Literature Intelligence, and Imaging Assistant foundations.
- Architecture docs, deployment docs, prompt registry folder, and ADR folder.

New AI modules should only be added in explicit future phases.

## Local Services

```bash
make up
```

Services provisioned for local development:

- Postgres
- Redis
- MinIO
- FastAPI backend
- ARQ worker
- Next.js frontend

## Development Commands

```bash
make backend-dev-install
make test
make lint
make format-check
make check
make backend-lint
make backend-test
make backend-test-integration
make backend-format
make worker-test
make worker-lint
make worker-format
make frontend-lint
make frontend-build
make db-upgrade
make docker-config
```

`make backend-dev-install` creates a repo-local `.venv` and installs `backend[dev]`, including
`pytest`, `pytest-asyncio`, and `ruff`. `make test` runs backend tests from the root after installing
the backend dev extra. Integration tests that need Postgres run when `TEST_DATABASE_URL` is set. For
Docker-based backend tests, use `make backend-test-docker`.

Run Postgres-backed integration tests explicitly:

```bash
export TEST_DATABASE_URL=postgresql+asyncpg://dasman:dasman@localhost:5432/dasman_diabetes
make backend-test-integration
```

`make check` runs Docker Compose config validation, lint, tests, frontend build, and backend format
checking.

## Deployment

The deployment strategy is local-first with cloud AI models:

- Local workstation mode: Docker Compose runs the full app stack on one machine.
- Private server / LAN mode: Docker Compose runs on an internal institute server for local-network
  users.
- Cloud mode: Google Cloud remains an optional later target if centralized cloud hosting is desired.

The current Dockerfiles are development-oriented: the backend runs Uvicorn with `--reload`, and the
frontend runs `npm run dev`. Production images/targets are still pending. See
`docs/deployment.md` for deployment modes and release notes.

## Architecture Notes

See:

- `docs/architecture.md`
- `docs/deployment.md`
- `docs/adr/0001-own-agent-orchestrator.md`
- `docs/adr/0002-openclaw-as-optional-client.md`
- `docs/adr/0003-research-first-product-positioning.md`

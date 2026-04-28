# Diabetes AI Scientist Workstation

Production-grade, cloud-powered, multi-agent AI research workstation for diabetes discovery, hypothesis generation, novelty checking, dataset analysis, literature intelligence, study design, imaging support, and report generation.

This project is intentionally **not** a generic chatbot, internal document RAG app, imaging-only tool, or throwaway prototype. Phase 1 establishes the production foundation first.

## Product Positioning

- Research-first diabetes AI scientist workstation.
- Discovery Lab is the flagship workflow.
- Clinical support and imaging are modules, not the core product identity.
- Retrieval and RAG are evidence layers when needed, not the main intelligence.
- OpenClaw is an optional future client/channel, not a backend dependency.

## First Implementation Scope

This repository currently contains the Phase 0 bootstrap and Phase 1 schema foundation only:

- Monorepo skeleton.
- Docker Compose for local infrastructure.
- FastAPI backend package structure.
- SQLAlchemy model definitions.
- Alembic initial migration.
- Worker and frontend skeleton folders.
- Architecture docs, prompt registry folder, and ADR folder.

Feature implementation starts after review of this foundation.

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
make backend-lint
make backend-format
make worker-lint
make worker-format
make frontend-lint
make db-upgrade
```

## Architecture Notes

See:

- `docs/architecture.md`
- `docs/adr/0001-own-agent-orchestrator.md`
- `docs/adr/0002-openclaw-as-optional-client.md`
- `docs/adr/0003-research-first-product-positioning.md`

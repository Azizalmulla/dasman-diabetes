# Deployment And Operations

This document covers the Phase 4B deployment baseline for the Diabetes AI Scientist Workstation.
The deployment strategy is local-first with cloud AI models. Google Cloud is an optional later target,
not the required production baseline.

## Deployment Modes

### 1. Local Workstation Mode

Use Docker Compose on a researcher workstation, lab workstation, or small local server. The Compose
stack runs:

- Next.js frontend
- FastAPI backend
- Postgres
- Redis
- ARQ worker
- local file storage

The app can call cloud AI APIs such as OpenAI for GPT-5.5 reasoning and vision. Uploaded files,
datasets, charts, and images stay on the local machine unless a workflow explicitly sends derived
content or image bytes to a configured model API for analysis.

This is the preferred first deployment profile for one-machine, pilot, or internal lab use.

### 2. Private Server / LAN Mode

Run the same Docker Compose stack on one internal institute server. Users access the frontend through
the local network. Postgres, Redis, worker jobs, uploaded files, datasets, and images remain inside
the institute network. Cloud AI APIs can still be used for intelligence.

This is the preferred profile when multiple institute users need shared access without central cloud
hosting.

### 3. Cloud Mode

Cloud deployment remains optional. A future Google Cloud profile can use Cloud Run, Cloud SQL, Cloud
Storage, Secret Manager, and Artifact Registry if the institute wants centralized cloud hosting.

Do not assume Cloud SQL, Cloud Storage, or Google Cloud are required for production. Keep Docker
Compose/local deployment first-class.

## Local Development

Install backend development dependencies:

```bash
make backend-dev-install
```

This creates a repo-local `.venv` and installs `backend[dev]`.

Run the full backend test command from the repository root:

```bash
make test
```

Integration tests that require Postgres run when `TEST_DATABASE_URL` is set. Without it, those tests
skip cleanly while unit tests still run.

Run integration tests explicitly:

```bash
export TEST_DATABASE_URL=postgresql+asyncpg://dasman:dasman@localhost:5432/dasman_diabetes
make backend-test-integration
```

Useful checks:

```bash
make lint
make format-check
make frontend-build
make check
make frontend-lint
make docker-config
```

The backend dev extra in `backend/pyproject.toml` includes `pytest`, `pytest-asyncio`, and
`ruff`. The worker dev extra in `worker/pyproject.toml` includes `pytest` and `ruff`.

## Docker Compose

Start local services:

```bash
cp .env.example .env
make up
```

This starts:

- Postgres
- Redis
- MinIO
- FastAPI backend
- ARQ worker
- Next.js frontend

Run migrations:

```bash
make db-upgrade
```

Run backend tests inside Docker against the Compose Postgres service:

```bash
make backend-test-docker
```

Validate Compose configuration:

```bash
make docker-config
```

## Backend Startup

Local Docker uses:

```bash
uvicorn dasman.main:create_app --factory --host 0.0.0.0 --port 8000 --reload
```

Production should run the same ASGI app behind a process manager or platform runtime, without
`--reload`, behind TLS-terminating infrastructure.

The current `backend/Dockerfile` is a development image because it runs Uvicorn with `--reload`.
Production Docker targets/images are pending.

## Frontend Startup

Development:

```bash
cd frontend
npm install
npm run dev
```

Production build:

```bash
cd frontend
npm run build
npm run start
```

Set `NEXT_PUBLIC_API_BASE_URL` to the public backend URL.

The current `frontend/Dockerfile` is a development image because it runs `npm run dev`. For
production, use a build/start image or platform runtime that runs `npm run build` before
`npm run start`.

## Worker Startup

The worker image runs:

```bash
arq dasman_worker.main.WorkerSettings
```

Redis must be reachable through `REDIS_URL`. Keep backend and worker on the same private network in
production.

## Storage

Phase 4B supports `STORAGE_BACKEND=local` for uploaded datasets, charts, and images. The storage root
is configured with `LOCAL_STORAGE_ROOT`. In production, mount this path to durable private storage or
replace the storage abstraction with S3-compatible storage in a future phase.

MinIO is included for local infrastructure readiness, but uploaded files currently use the local
storage abstraction.

## Required Environment

Use `.env.example` as a template only. Copy it to local `.env` and put real API keys/secrets there.
The local `.env` file is gitignored and must not be committed. Provider errors and request logs must
not include API keys, raw provider responses, or stack traces.

Core:

- `APP_ENV`
- `DATABASE_URL`
- `SYNC_DATABASE_URL`
- `REDIS_URL`
- `JWT_SECRET_KEY`
- `CORS_ORIGINS`
- `LOCAL_STORAGE_ROOT`

AI provider:

- `LLM_PROVIDER`
- `OPENAI_API_KEY`
- `OPENAI_MODEL_MAIN`
- `OPENAI_MODEL_ROUTER`
- `OPENAI_MODEL_CRITIC`
- `OPENAI_MODEL_SAFETY`
- `OPENAI_MODEL_VISION`
- `OPENAI_BASE_URL`
- `PROMPT_REGISTRY_PATH`

Safety limits:

- `MAX_AGENT_PROMPT_CHARS`
- `MAX_LLM_PAYLOAD_CHARS`
- `EXTERNAL_EVIDENCE_TOTAL_SOURCE_CAP`
- `DATASET_MAX_UPLOAD_BYTES`
- `IMAGE_MAX_UPLOAD_BYTES`

Agent runs record `input_tokens`, `output_tokens`, `estimated_cost`, and `model_used`. Estimated cost
remains `0` until a pricing table is introduced, but the fields are present for future cost reporting.

External evidence:

- `ENABLE_REAL_EVIDENCE_TOOLS`
- `PUBMED_MAX_RESULTS`
- `SEMANTIC_SCHOLAR_MAX_RESULTS`
- `CLINICAL_TRIALS_MAX_RESULTS`
- `EXTERNAL_TOOL_TIMEOUT_SECONDS`
- `NCBI_EMAIL`
- `NCBI_TOOL`
- `NCBI_API_KEY`
- `SEMANTIC_SCHOLAR_API_KEY`

Production startup rejects weak `JWT_SECRET_KEY`, wildcard `CORS_ORIGINS`, missing database/storage
configuration, invalid upload limits, and invalid LLM payload limits.

`OPENAI_API_KEY` is required only when AI or imaging workflows are used. Missing provider config fails
the run cleanly rather than crashing the whole app.

## OpenAI And Azure OpenAI

The backend uses provider abstractions for text and vision models. Direct OpenAI is configured with
`OPENAI_API_KEY`, model names, and `OPENAI_BASE_URL`.

If an Azure OpenAI endpoint is compatible with the current chat-completions request shape, set
`OPENAI_BASE_URL` accordingly. If Azure-specific deployment names, API versions, or headers are
required, add a dedicated provider implementation behind the existing provider interfaces rather than
changing route or orchestration code.

## Observability

The backend emits request logs with:

- request ID
- HTTP method
- path
- status code
- duration

Responses include the `x-request-id` header. Agent-run failures log `agent_run_id`, `workspace_id`,
and mode while API responses keep provider errors and internal details hidden.

Audit logs remain the source of record for user and workflow actions. Do not put raw datasets, raw
image bytes, API keys, prompts with secrets, or stack traces into audit metadata.

## Recommended Topologies

Local workstation:

- Docker Compose on one workstation or local server.
- Local Postgres volume with regular backups.
- Local Redis container.
- Local durable storage mounted at `LOCAL_STORAGE_ROOT`.
- OpenAI or compatible cloud model API configured by environment variables.

Private server / LAN:

- Docker Compose on one institute server.
- Frontend exposed on the institute LAN, ideally behind internal TLS or reverse proxy.
- Backend, Postgres, Redis, worker, and storage kept on the private server/network.
- Regular database and file-storage backups managed by the institute IT team.
- Centralized logs with request ID search.
- Secrets managed by the deployment platform, not committed `.env` files.

Optional Google Cloud:

- Frontend hosted behind CDN/TLS or Cloud Run.
- Backend API on Cloud Run.
- Worker on Cloud Run jobs/services or another worker runtime.
- Cloud SQL for Postgres if centralized managed DB is desired.
- Cloud Storage for uploaded artifacts if local/private storage is not preferred.
- Secret Manager for API keys and JWT secrets.
- Artifact Registry for images.

Run database migrations as a controlled release step before starting new backend/worker revisions.

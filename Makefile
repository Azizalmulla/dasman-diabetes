SHELL := /bin/sh
PYTHON ?= python3
VENV ?= .venv
VENV_PYTHON := $(VENV)/bin/python
VENV_PYTHON_ABS := $(CURDIR)/$(VENV_PYTHON)
BACKEND_DEV_STAMP := $(VENV)/.backend-dev-installed
WORKER_DEV_STAMP := $(VENV)/.worker-dev-installed

.PHONY: \
	up down logs db-upgrade db-downgrade \
	dev-venv backend-dev-install backend-test backend-test-integration backend-test-docker \
	backend-lint backend-format backend-format-check \
	worker-dev-install worker-test worker-lint worker-format \
	frontend-lint frontend-build frontend-format \
	desktop-install desktop-dev desktop-pack-win \
	test lint format-check docker-config check

up:
	docker compose up --build

down:
	docker compose down

logs:
	docker compose logs -f

db-upgrade:
	docker compose run --rm backend alembic upgrade head

db-downgrade:
	docker compose run --rm backend alembic downgrade -1

$(VENV_PYTHON):
	$(PYTHON) -m venv "$(VENV)"
	"$(VENV_PYTHON_ABS)" -m pip install --upgrade pip

dev-venv: $(VENV_PYTHON)

$(BACKEND_DEV_STAMP): backend/pyproject.toml | $(VENV_PYTHON)
	"$(VENV_PYTHON_ABS)" -m pip install -e "./backend[dev]"
	touch "$(BACKEND_DEV_STAMP)"

backend-dev-install: $(BACKEND_DEV_STAMP)

backend-test: backend-dev-install
	cd backend && "$(VENV_PYTHON_ABS)" -m pytest

backend-test-integration: backend-dev-install
	@if [ -z "$$TEST_DATABASE_URL" ]; then \
		echo "TEST_DATABASE_URL is required for backend integration tests"; \
		exit 2; \
	fi
	cd backend && "$(VENV_PYTHON_ABS)" -m pytest tests/test_auth_flow.py tests/test_workspace_flow.py tests/test_dataset_flow.py tests/test_message_agent_run_flow.py tests/test_imaging_flow.py

backend-test-docker:
	docker compose run --rm -e TEST_DATABASE_URL=postgresql+asyncpg://dasman:dasman@postgres:5432/dasman_diabetes backend pytest

backend-lint: backend-dev-install
	cd backend && "$(VENV_PYTHON_ABS)" -m ruff check src tests

backend-format: backend-dev-install
	cd backend && "$(VENV_PYTHON_ABS)" -m ruff format src tests

backend-format-check: backend-dev-install
	cd backend && "$(VENV_PYTHON_ABS)" -m ruff format --check src tests

$(WORKER_DEV_STAMP): worker/pyproject.toml | $(VENV_PYTHON)
	"$(VENV_PYTHON_ABS)" -m pip install -e "./worker[dev]"
	touch "$(WORKER_DEV_STAMP)"

worker-dev-install: $(WORKER_DEV_STAMP)

worker-test: worker-dev-install
	"$(VENV_PYTHON_ABS)" -m compileall worker/src
	@if ls worker/tests/*.py >/dev/null 2>&1; then \
		cd worker && "$(VENV_PYTHON_ABS)" -m pytest; \
	else \
		echo "No worker tests found; worker source compile check completed."; \
	fi

worker-lint: worker-dev-install
	cd worker && "$(VENV_PYTHON_ABS)" -m ruff check src tests

worker-format: worker-dev-install
	cd worker && "$(VENV_PYTHON_ABS)" -m ruff format src tests

frontend-lint:
	cd frontend && npm run lint

frontend-build:
	cd frontend && npm run build

frontend-format:
	cd frontend && npm run format

desktop-install:
	cd desktop && npm install

desktop-dev:
	cd desktop && npm run dev

desktop-pack-win:
	cd desktop && npm run pack:win

test: backend-test worker-test

lint: backend-lint worker-lint frontend-lint

format-check: backend-format-check

docker-config:
	docker compose config

check: docker-config lint test frontend-build format-check

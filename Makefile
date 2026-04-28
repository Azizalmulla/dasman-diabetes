SHELL := /bin/sh

.PHONY: up down logs db-upgrade db-downgrade backend-lint backend-format worker-lint worker-format frontend-lint frontend-format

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

backend-lint:
	cd backend && ruff check src tests

backend-format:
	cd backend && ruff format src tests

worker-lint:
	cd worker && ruff check src tests

worker-format:
	cd worker && ruff format src tests

frontend-lint:
	cd frontend && npm run lint

frontend-format:
	cd frontend && npm run format

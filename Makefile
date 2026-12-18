run:
	docker compose up --build

run-dev:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build


lint-backend:
	cd backend && VIRTUAL_ENV= uv run ruff check app tests

lint-backend-fix:
	cd backend && VIRTUAL_ENV= uv run ruff check --fix app tests

typecheck-backend:
	cd backend && VIRTUAL_ENV= uv run mypy app


lint-frontend:
	cd frontend && pnpm lint

lint-frontend-fix:
	cd frontend && pnpm lint:fix

typecheck-frontend:
	cd frontend && pnpm typecheck


lint: lint-backend lint-frontend

lint-fix: lint-backend-fix lint-frontend-fix

typecheck: typecheck-backend typecheck-frontend

check:
	cd backend && VIRTUAL_ENV= uv run ruff check app tests
	cd backend && VIRTUAL_ENV= uv run python scripts/check_layers.py
	cd backend && VIRTUAL_ENV= uv run python -m pytest -q
	cd frontend && pnpm typecheck
	docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm migrate sh -c "alembic upgrade head && alembic check"

.PHONY: run run-dev check lint lint-fix typecheck lint-backend lint-backend-fix typecheck-backend lint-frontend lint-frontend-fix typecheck-frontend

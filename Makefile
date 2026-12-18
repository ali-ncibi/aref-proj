# Launch the full stack in production mode: images are built and served as-is.
run:
	docker compose up --build

# Launch in dev mode with live reload: backend and frontend sources are
# bind-mounted into the containers and watched. UI: http://localhost.
run-dev:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

# Run the usual checks: backend lint and tests, schema drift, frontend types.
# The migration container starts PostgreSQL when it is not running.
check:
	cd backend && uv run ruff check app tests
	cd backend && uv run python -m pytest -q
	cd frontend && pnpm typecheck
	docker compose -f docker-compose.yml -f docker-compose.dev.yml run --rm migrate sh -c "alembic upgrade head && alembic check"

.PHONY: run run-dev check

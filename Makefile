# Launch the full stack in production mode: images are built and served as-is.
run:
	docker compose up --build

# Launch in dev mode with live reload: backend and frontend sources are
# bind-mounted into the containers and watched. UI: http://localhost.
run-dev:
	docker compose -f docker-compose.yml -f docker-compose.dev.yml up --build

.PHONY: run run-dev

# Aref — on-prem agent platform

One install serves one company. Admins build knowledge bases and agents; users chat with the
agents they are granted. The stack is Nuxt (Nuxt UI) + FastAPI + LangGraph + Postgres with
pgvector and `pg_textsearch` (BM25, PostgreSQL License) + Redis + an S3-compatible store, shipped
as one Docker Compose file.

## Layout

```
backend/            FastAPI API and ARQ worker (one image, two commands)
  app/api/          routers: auth, chat, documents, admin/*
  app/core/         settings, security, RBAC dependencies
  app/db/           SQLAlchemy models and session
  app/services/     grants, quotas, chat, ingestion, usage, storage
  app/llm/          LLMGateway: model factory from provider settings
  app/agents/       graph factory, tool registry, tools (rag, web_search, mcp), runner
  app/ingestion/    parsers, chunkers, connectors
  app/workers/      ARQ tasks and queue helpers
  migrations/       Alembic (0001 enables pgvector, then the schema)
frontend/           Nuxt 4 + Nuxt UI 4, static SPA (`ssr: false`), pnpm
  app/pages/        login, auth/callback, chat/*, admin/*
  app/layouts/      chat.vue, admin.vue
  app/composables/  useApi, useSession, useChatStream, useIngestionStatus
  app/types/api.ts  generated from the FastAPI OpenAPI schema
deploy/             Caddyfile (no buffering on /api) and nginx SPA config
docker-compose.yml  proxy, ui, api, worker, migrate, postgres, redis, s3, searxng
```

## Run with Docker Compose

```bash
cp .env.example .env        # set SECRET_KEY, ENCRYPTION_KEY, POSTGRES_PASSWORD, bootstrap admin
docker compose up -d --build
```

Order: Postgres and Redis become healthy → `migrate` runs `alembic upgrade head` and exits →
`api` and `worker` start. A failed migration stops the rollout.

Open `http://localhost` and sign in with `BOOTSTRAP_ADMIN_EMAIL` / `BOOTSTRAP_ADMIN_PASSWORD`.
Then fill the four fixed provider rows in **Admin → Providers**: **LLM**, **Embedding**,
**Web search** and **Reranker**. They start empty and belong to the company. Provider settings
come only from this page, never from `.env`. A company admin picks a vendor for each row and
fills every required field. The Providers page shows what is missing; an agent fails when it
calls a provider that is not configured.

LLM and embedding vendors use OpenAI-compatible endpoints (`base_url`, `model`, `api_key`).
Web search supports Tavily, Brave, SearXNG and Serper. Reranker supports Cohere and Jev
(TypeSafe System One). Provider keys are encrypted with `ENCRYPTION_KEY`. For the bundled
SearXNG service, use `http://searxng:8080/search` as its endpoint and enter any API key value
when the service has no auth. For Jev, choose one of two routes: TypeSafe
(`https://api.typesafe.ai/v1/systemone` with a key from `console.typesafe.ai`) or the
hosted service at `jevtypesafeai.com` (`https://jevtypesafeai.com/api/v1/decide` with a
`jv_live_` key). The keys are not interchangeable. Use model `jev-latest` on both.

The bundled SearXNG service needs two values in `.env`:

- `SEARXNG_SECRET`: its session signing key (generate with `openssl rand -hex 32`).
- `SEARXNG_CONTACT_URL`: your help desk or contact page. Some engines require it.

Compose refuses to start the service when either value is missing.

Only the proxy publishes ports. Postgres, Redis, S3 and the API are internal to the Compose
network.

## Local development

Backend (uv, Python 3.12+, dependencies in `pyproject.toml`):

```bash
cd backend
uv sync
export DATABASE_URL=postgresql+asyncpg://aref:aref@localhost:5432/aref
export DATABASE_URL_SYNC=postgresql+psycopg://aref:aref@localhost:5432/aref
uv run alembic upgrade head
uv run uvicorn app.main:app --reload --port 8000
```

Worker: `uv run arq app.workers.main.WorkerSettings`

Frontend (pnpm):

```bash
cd frontend
pnpm install
pnpm dev          # http://localhost:3000, /api is proxied to 127.0.0.1:8000
pnpm generate     # static output in .output/public
```

Regenerate API types after a schema change:

```bash
cd backend && uv run python -c "import json; from app.main import app; open('openapi.json','w').write(json.dumps(app.openapi(), indent=2))"
cd ../frontend && pnpm gen:api
```

## How the main rules are enforced

- **Grants and quotas** are checked in `POST /api/conversations/{id}/messages` before the stream
  starts, so a blocked user gets an HTTP error, not a broken stream. Redis counters are the fast
  path; `usage_event` in Postgres is the source of truth.
- **Tool scope** is built per run and closes over the caller's user id and knowledge base ids. The
  model supplies only the query. `search_knowledge_base` filters by those ids inside the SQL.
- **Retrieval** is direct SQL: pgvector cosine distance and pg_textsearch BM25, fused with
  reciprocal rank fusion over two scoped queries. Keyword terms come from the question, filler
  words removed; `text <@> bm25query` matches any term, ranks with BM25, and `< 0` drops rows with
  no match.
- **The message table is the source of truth.** The LangGraph Postgres checkpointer only helps
  resumability; the chat page reloads the conversation from the API after each run and on mount.
- **Answer language follows the question.** The runner detects the question language and puts an
explicit rule before the model (`app/agents/language.py`). "Answer in the language of the question"
alone was not enough: a model drifted to French on an English question that named France.
- **Published versions are immutable.** Publishing marks the draft and creates a new draft copy.
- **Files** are streamed through `GET /api/documents/{id}/file` after a grant check; no public
  links.

## Scope notes

- Connectors: the hash-based sync engine, document lifecycle and queue wiring are in place. The
  SharePoint/Drive clients (`fetch_remote_files`) are the seam for tenant credentials and raise a
  clear error until one is configured.
- Chat UI: Nuxt UI 4 ships chat components. `UChatPrompt` and `UChatPromptSubmit` are used for the
  composer; the message list is custom so markdown rendering, tool activity and citation chips can
  be controlled (markdown-it with HTML disabled, links limited to http/https).
- Reranking in RAG runs through the reranker provider row after RRF and the company boost.
- Migrations are idempotent and can jump versions; `alembic check` stays clean after schema edits.

## Checks

```bash
cd backend && uv run ruff check app migrations && uv run alembic check
cd frontend && pnpm generate
```

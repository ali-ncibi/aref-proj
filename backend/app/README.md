# Backend layout and conventions

`app/` is a layered monolith. The rules below are enforced by
`scripts/check_layers.py` (run it in CI) and by review.

## Layers

| Path | Role | May import |
|---|---|---|
| `app/core/` | Config, domain error type, security primitives | core only; no FastAPI, no database |
| `app/data/` | ORM models (`models/` package), session + tenant scoping, grant resolution | core, data |
| `app/adapters/` | External systems: LLM vendors, storage, queue, Drive, OIDC, MCP client | core, data |
| `app/agents/` | The langgraph agent runtime (graph, runner, retrieval, tools); its `__init__.py` is the public facade | core, data, adapters, agents |
| `app/services/` | Use cases. One module (or package) per domain | core, data, adapters, services, `app.agents` (package root only) |
| `app/api/` | HTTP layer: routers, dependencies, error handler, middlewares | core, services, api; data/adapters only in `deps.py` |
| `app/main.py` | Assembly root: app object, lifespan, middleware, router | everything (exempt) |

Services reach the agent runtime **only** through the `app.agents` package
root (`from app.agents import AgentRunner`); importing `app.agents.*`
submodules from a service is a layer violation.

## Naming

One concept, one name, repeated consistently across layers:

- `api/<domain>.py` — member-facing routes (`agents.py`, `conversations.py`, `usage.py`)
- `api/admin/<domain>.py` — tenant-admin routes; `api/platform/` — platform-admin
  routes; `api/public/` — API-key routes for published agents
- `services/<domain>.py` — shared use cases; `services/<domain>_admin.py` —
  admin-only use cases (`grants_admin.py`, `conversation_admin.py`)
- `services/<domain>/` — a domain too big for one module, split by concern with
  a facade `__init__.py` (`services/agents/`: common, queries, lifecycle)
- `schemas/<domain>.py` — request/response DTOs for that domain
- `data/models/<domain>.py` — ORM tables for that domain
- `auth.py` is sign-in/session/OIDC flows; `identity.py` is user and group
  administration. They are different concepts; do not merge them.

Same-named modules in different layers (`api/agents.py` vs `services/agents/`)
are intentional: the layer directory disambiguates. Import from the owning
module directly (`from app.schemas.agents import AgentOut`,
`from app.data.models.identity import User`) — there is no re-export hub.

## Routers

- Every route module owns `router = APIRouter(prefix="/<resource>")` and never
  repeats that prefix in its route paths.
- Each audience package `__init__.py` (`api/`, `api/admin/`, `api/platform/`,
  `api/public/`) owns the audience prefix (`/api`, `/admin`, `/platform`,
  `/public`) and includes its module routers. `api/__init__.py` only assembles;
  it defines no routes of its own (ops routes live in `api/ops.py`).

## Errors

- `app/core/errors.py` defines `DomainError` with `code`, `message`, `headers`.
- Each subclass declares its own HTTP mapping next to the class:
  `statuses = {"not_found": 404}` and/or `default_status = 403`, or overrides
  `http_status()` for computed statuses. `detail_extra()` adds detail keys.
- `app/api/error_handlers.py` is a generic handler; new error types need no
  registration anywhere.

## Facades

A package split by concern keeps one import path via its `__init__.py`
(`services/agents/`, `data/models/`, `agents/`). `data/models/__init__.py`
additionally imports every model module so all mappers are registered before
first use; `migrations/env.py` relies on that side effect. `agents/__init__.py`
is the runtime's public boundary: services import the package root, never its
submodules.

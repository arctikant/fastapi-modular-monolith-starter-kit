# FastAPI Modular Monolith Starter Kit

[![CI](https://github.com/arctikant/fastapi-modular-monolith-starter-kit/actions/workflows/ci.yml/badge.svg)](https://github.com/arctikant/fastapi-modular-monolith-starter-kit/actions/workflows/ci.yml)
[![Release](https://img.shields.io/github/v/release/arctikant/fastapi-modular-monolith-starter-kit)](https://github.com/arctikant/fastapi-modular-monolith-starter-kit/releases)
[![Python 3.12+](https://img.shields.io/badge/python-3.12%2B-3776AB?logo=python&logoColor=white)](https://www.python.org)
[![FastAPI](https://img.shields.io/badge/FastAPI-async-009688?logo=fastapi&logoColor=white)](https://fastapi.tiangolo.com)
[![Ruff](https://img.shields.io/badge/linter-Ruff-D7FF64?logo=ruff&logoColor=black)](https://docs.astral.sh/ruff)
[![ty](https://img.shields.io/badge/type%20checker-ty-blueviolet)](https://docs.astral.sh/ty)
[![import-linter](https://img.shields.io/badge/boundaries-import--linter-blue)](https://import-linter.readthedocs.io)
[![License: MIT](https://img.shields.io/badge/license-MIT-green)](LICENSE)

This project is designed to speed up building REST API applications with [FastAPI](https://fastapi.tiangolo.com) following **Layered Architecture** and **Modular Monolith** principles. Rather than a rigid ready-made product, it provides a clean set of core building blocks and conventions that are easy to understand, customize, and scale as a foundation for your backend.

Inspired by the official [full-stack-fastapi-template](https://github.com/fastapi/full-stack-fastapi-template), [fastapi-best-practices](https://github.com/zhanymkanov/fastapi-best-practices), and community patterns around modular monoliths in Python.

The codebase emphasizes modern Python (`3.12+`) and fully asynchronous I/O—every library interacting with databases, caches, queues, email, or object storage is async.

**Project Goals:**

- Provide a clear structure and architecture for FastAPI applications based on layering and modularity, supporting comfortable long-term development, scaling, and maintenance by both humans and coding agents.
- Provide practical, ready-to-use implementations for common backend needs: database layer, authorization/authentication, events, caching, rate limiting, background queues & job tracking, presigned file uploads, email, structured logging, and async testing.

> [!NOTE]
> **Pragmatic by design:** This starter kit intentionally favors simplicity and maintainability over strict theoretical purity. Where extra abstraction doesn't pay off, it makes deliberate compromises across layers (documented in the sections below). Suggestions and improvements are always welcome.

## Highlights

- **Modular Monolith Boundaries** — Self-contained modules communicate synchronously via typed `Gateways` (exposing DTOs, not ORM models) and asynchronously via domain events, verified automatically with `import-linter` contracts.
- **AI-Agent Ready** — Ships with progressive-disclosure instructions ([`AGENTS.md`](AGENTS.md) + on-demand [`docs/agents/`](docs/agents/) guides) and mechanical guardrails (`Ruff`, `ty`, `import-linter`, `pytest`) so coding agents can add modules and features safely without architectural drift ([details](#ai-assisted-development)).
- **Async Data Layer** — `SQLAlchemy 2.0+` (async), `psycopg3`, and `Alembic`, with `BaseModel`, `SoftDeleteMixin`, and a generic `BaseRepository` supporting pagination, sorting, filtering, and search.
- **Auth & Account Module** — Complete OAuth2-compatible JWT authentication (working out of the box with Swagger UI's Authorize flow), DB-backed refresh/verification/reset tokens, registration, email verification, password reset, and profile management.
- **Background Jobs & Scheduling** — Distributed task queues and cron scheduling with `Taskiq` + `Redis`, paired with persistent DB job tracking (`jobs_tasks` in `app/modules/jobs/`) and a status polling API.
- **Direct-to-Storage Uploads** — `aioboto3` + local `RustFS` (S3-compatible) with presigned PUT/GET URLs, `UploadPolicy` validation, DB metadata (`files_storage_files` in `app/modules/files/`), and scheduled cleanup.
- **Built-in Backend Essentials** — Redis rate limiting (`ConfigurableRateLimiter`) and caching (`RedisCacheService` via `redis.asyncio`), async email (`aiosmtplib` + `Jinja2` + `Mailpit`), `structlog` logging, and RFC 9457 (`application/problem+json`) error handling.
- **Modern Tooling & Testing** — Managed with `uv`, linted/checked with `Ruff`, `ty`, and `import-linter`, and backed by async `pytest` + `Factory Boy` + `HTTPX` + `Coverage.py`.

## Table of Contents

- [Quick Start](#quick-start)
- [After Using This Template](#after-using-this-template)
- [Project Structure and Architecture](#project-structure-and-architecture)
- [General](#general)
  - [Database Layer](#database-layer)
  - [API Layer](#api-layer)
  - [Config](#config)
  - [Dependency Injection](#dependency-injection)
  - [Policies: Action access logic](#policies-action-access-logic)
  - [Gateways: Sync cross-module communication](#gateways-sync-cross-module-communication)
- [Services](#services)
  - [Events service: Async cross-module communication](#events-service-async-cross-module-communication)
  - [Cache service](#cache-service)
  - [Queue service](#queue-service)
  - [Mail service](#mail-service)
  - [Logging service](#logging-service)
  - [Storage service](#storage-service)
- [Modules](#modules)
  - [Account (Authorization and Authentication) module](#account-authorization-and-authentication-module)
  - [Files (File uploads) module](#files-file-uploads-module)
  - [Jobs (Background jobs) module](#jobs-background-jobs-module)
- [Development Environment and Tooling](#development-environment-and-tooling)
  - [Package manager and deployment](#package-manager-and-deployment)
  - [Static code analyzers, linters and boundary checks](#static-code-analyzers-linters-and-boundary-checks)
  - [Testing](#testing)
  - [AI-Assisted Development](#ai-assisted-development)
- [Contributing](#contributing)
- [License](#license)

## Quick Start

> [!WARNING]
> `docker-compose.yaml` targets the `dev` stage of `Dockerfile` for convenient local development (hot reload, dev tools, and bundled Mailpit/RustFS) and is not intended for production. For production deployments, build the default non-root `prod` target of `Dockerfile` (see [Package manager and deployment](#package-manager-and-deployment)).

1. Install [Docker](https://www.docker.com) and [Docker Compose](https://docs.docker.com/compose).
2. Copy `.sample.env` to `.env`:
   ```bash
   cp .sample.env .env
   ```
   Then replace **all** `changethis` placeholders in `.env` (`JWT_SECRET_KEY`, `SMTP_USER`, `SMTP_PASSWORD`, `EMAIL_SENDER_ADDRESS`, `EMAIL_SENDER_NAME`) before starting the stack—`BaseConfig` rejects `'changethis'` on startup even in `ENVIRONMENT=local`.
3. Build and start the stack (`web`, `db`, `redis`, `queue_worker`, `queue_scheduler`, `mailpit`, `rustfs`):
   ```bash
   docker compose build
   docker compose up -d
   ```

Once running, the local services are available at:

- **API & Swagger UI:** `http://localhost:8000/docs` (ReDoc: `http://localhost:8000/redoc`)
- **Health & Readiness Probes:** `http://localhost:8000/health` (liveness) and `http://localhost:8000/ready` (DB + Redis readiness)
- **Mailpit Web UI:** `http://localhost:8025`
- **RustFS Console:** `http://localhost:9001`

For local `uv` dependency installation, Alembic migrations, linters, and tests, see [Development Environment and Tooling](#development-environment-and-tooling).

## After Using This Template

Once you create a repository from this template (or fork it), work through this checklist to tailor it to your application:

1. **Rename project metadata & ownership:**
   - Update `name`, `version`, `description`, and `license` in `pyproject.toml`, then run `uv lock` (or `docker compose exec web uv lock`) to refresh `uv.lock`.
   - Update `PROJECT_NAME`, `DOMAIN`, `FRONTEND_URL`, and `BACKEND_CORS_ORIGINS` in `.sample.env` and `app/core/configs/app.py`.
   - Update `LICENSE`, `README.md`, `CHANGELOG.md`, `SECURITY.md`, and repository links in `.github/ISSUE_TEMPLATE/`.
2. **Customize coding-agent instructions:** fill in the **Project Context (Customize After Forking)** section at the top of [`AGENTS.md`](AGENTS.md) with your domain, custom modules, and project-specific invariants.
3. **Remove optional built-in modules (`files` and/or `jobs`) if unneeded:**
   - Delete `app/modules/<mod>/`, `tests/modules/<mod>/`, and `tests/factories/file.py` or `tests/factories/job.py`.
   - Remove the module's imports from `app/bootstrap/models.py`, `app/bootstrap/routers.py`, and (for `files`) `app/bootstrap/tasks.py`, then update `tests/bootstrap/unit/test_wiring.py`.
   - Remove the module's `[[tool.importlinter.contracts]]` protected facade entry from `pyproject.toml`.
   - Before your first deployment, remove its Alembic migration (`migrations/versions/0b3d1af9a4ed_create_files_storage_files_table.py` and/or `migrations/versions/886a209d3ce2_create_jobs_tasks_table.py`). The current revision chain is `f13f11d01b9e` (`account`) -> `886a209d3ce2` (`jobs`) -> `0b3d1af9a4ed` (`files`), so repoint `0b3d1af9a4ed`'s `down_revision` to `'f13f11d01b9e'` if you remove `jobs` while keeping `files`. If already deployed, generate a drop-table migration instead.
   - If removing `files` and S3 storage altogether, optionally remove `rustfs` / `rustfs_init` from `docker-compose.yaml` and `S3_*` settings from `.sample.env`.
4. **Configure production secrets & settings:** set strong `JWT_SECRET_KEY`, `POSTGRES_PASSWORD`, SMTP/S3 credentials, `ENVIRONMENT=production`, `USER_REGISTRATION_ALLOWED`, `BACKEND_CORS_ORIGINS`, and `FORWARDED_ALLOW_IPS` (see [`SECURITY.md`](SECURITY.md)).
5. **Configure GitHub repository settings & CI:** enable branch rulesets/protection on `main` requiring CI checks (`Quality (ruff, ty, import-linter)`, `Tests (pytest)`, and `Docker (prod image)`), enable Dependabot alerts and secret scanning / push protection, and update the CI and Release badges at the top of `README.md`.

## Project Structure and Architecture

```text
app/
├── main.py                      # FastAPI app, lifespan, middlewares, exception handlers, /api/v1 router
├── backend_pre_start.py         # DB readiness check before app startup
├── bootstrap/                   # Composition root wiring modules into the application
│   ├── listeners.py             # Central import point for module event listeners
│   ├── models.py                # Central import point for SQLAlchemy models (used by Alembic)
│   ├── routers.py               # Top-level v1 router composition
│   └── tasks.py                 # Central import point for Taskiq tasks & schedules
├── core/                        # Pure shared infrastructure & cross-cutting capabilities
│   ├── api/                     # Problem Details (RFC 9457), pagination/message schemas, OpenAPI helper, ListQuery, rate limiter, API exceptions
│   ├── configs/                 # BaseConfig & AppConfig (app_config)
│   ├── db/                      # BaseModel, SoftDeleteMixin, BaseRepository, async session
│   ├── queue/                   # Taskiq broker, scheduler, lifecycle & worker shutdown setup
│   ├── services/                # Interfaces & provider implementations (cache, events, log, mail, storage)
│   ├── deps.py                  # Core DI aliases & logger singleton (DBSessionDep, CacheServiceDep, EventsServiceDep, etc.)
│   ├── exception_handlers.py    # Uniform exception-to-HTTP response mapping
│   ├── health.py                # Health (/health) and readiness (/ready) probe router
│   └── middlewares.py           # Request logging middleware
├── modules/                     # Domain & capability modules (guarded by import-linter contracts)
│   ├── account/                 # Built-in module (Auth, Users, Profile)
│   │   ├── __init__.py          # Public module interface (Gateway, DTOs, Events, Dependencies, Router)
│   │   ├── dependencies/        # Internal & external FastAPI DI definitions
│   │   ├── emails/              # Email template classes (templates.py) & HTML views
│   │   ├── models/              # SQLAlchemy models
│   │   ├── repositories/        # Data access layer
│   │   ├── routes/v1/           # Versioned endpoint definitions
│   │   ├── schemas/             # Pydantic request/response schemas & DTOs
│   │   ├── services/            # Business logic layer
│   │   ├── config.py            # Module-specific settings
│   │   ├── enums.py             # Module enums
│   │   ├── events.py            # Public domain events
│   │   ├── gateway.py           # Public sync entry point for other modules
│   │   ├── routers.py           # Module router aggregation
│   │   └── security.py          # Password hashing, HMAC token helpers & JWT helpers
│   ├── files/                   # Built-in module: Presigned S3 upload flow, UploadPolicy, StorageFile & cleanup task
│   └── jobs/                    # Built-in module: Persistent background job tracking (Job, JobService, /jobs API)
```

- **Inside each module:** code follows a strict unidirectional layered flow (`routes | listeners -> tasks -> services -> repositories -> models`), using Pydantic `schemas` at API and module boundaries (enforced by `import-linter` in `pyproject.toml`).
- **Across modules:** modules never import another module's repositories or ORM models directly. They communicate synchronously via exported `Gateway` interfaces (`DTO`s) and asynchronously via `Events`, keeping modules decoupled.
- **Across packages:** dependencies flow strictly downward (`main.py` / `bootstrap/` -> `modules/` -> `core/`), keeping `core/` independent of modules and preventing modules from importing the composition root.

```text
Entrypoints (Delivery):    routes  |  listeners
                                       │
                                       ▼
Background Tasks:                    tasks
                                       │
                                       ▼
Business Logic:                     services
                                       │
                                       ▼
Data Access:                      repositories
                                       │
                                       ▼
Persistence:                         models
```

## General

### Database Layer

**Used:**

- Database: [PostgreSQL](https://www.postgresql.org)
- PostgreSQL adapter: [psycopg3](https://www.psycopg.org)
- ORM: [SQLAlchemy](https://www.sqlalchemy.org) 2.0+ (async)
- Migration tool: [Alembic](https://github.com/sqlalchemy/alembic)

**Key Notes:**

- `app.core.db.BaseModel` — implements general model logic and binds `NAMING_CONVENTION` to `MetaData` for deterministic Alembic constraint names (`ix`, `uq`, `ck`, `fk`, `pk`). All custom models should inherit from it (`BaseModel` itself inherits from `sqlalchemy.orm.DeclarativeBase`).
- `app.core.db.SoftDeleteMixin` — implements soft delete functionality. Inherit `SoftDeleteMixin` to add soft delete support to a model.
- `app.core.db.BaseRepository` & `app.core.db.paginate` — `BaseRepository` implements general CRUD operations (`get`, `first`, `exists`, `count`, `get_list`, `create`, `update`, `save`, `delete`) accepting typed SQLAlchemy `options`, and delegates paginated list retrieval (`get_paginated_list`) to the standalone `app.core.db.paginate` helper (which custom queries can also call directly with `ListParams`, returning `app.core.db.PaginatedResult[Model]`; call `.to_schema(Schema)` at route/gateway boundaries). Note that `create()`, `update()`, and `save()` are synchronous staging operations, while `commit()` (raising `DatabaseIntegrityException` on `IntegrityError` and `DatabaseException` on other errors), `flush()`, and `delete()` are async.
- `DBSessionDep` from `app.core.deps` should be used to retrieve `sqlalchemy.ext.asyncio.AsyncSession` from the FastAPI DI system.
- All models must be imported in `app/bootstrap/models.py` so Alembic can discover and work with them.

There is a deliberate compromise in abstraction boundaries here, as `sqlalchemy.ext.asyncio.AsyncSession` is shared across services rather than hidden behind repositories. This is done consciously for several reasons:

1. I'm confident I won't swap SQLAlchemy for another ORM, so wrapping it in another abstraction layer would only overcomplicate the architecture.
2. My primary database will remain SQL-based. Other stores (such as Elasticsearch) may complement it, but won't replace the main database.
3. It enables service-level transaction management, making it easy to combine calls to multiple repositories within a single transaction. For example:

    ```python
    async def delete(self, user_id: int | None = None, user: User | None = None) -> None:
        ...
        await self._token_repository.delete_by_user_id(user_id)
        await self._user_repository.delete(model_id=user_id, model=user)
        await self._user_repository.commit()
        ...
    ```

### API Layer

**Used:**

- Rate limiting tool: [fastapi-limiter](https://github.com/long2ice/fastapi-limiter)
- Storage provider: [Redis](https://redis.io)

**Key Notes:**

- `APIRouter` from `fastapi` should be used to group related routes together. Place route files in `routes/v<api-version>/` inside each module (for example, `app/modules/account/routes/v1/users.py`).
- Each module has a top-level router combining its route groups in `routers.py` (for example, `app/modules/account/routers.py`).
- Each module's top-level router should be registered in `app/bootstrap/routers.py` with its prefix (for example, `router_v1.include_router(account_router_v1, prefix='/account')`).
- `app.core.api.ListQuery` — Pydantic base model for FastAPI `Annotated[..., Query()]` list endpoints. Subclasses declare allowed `_sortable_fields` and typed filter fields, while `to_list_params()` converts validated query parameters (sorting, filtering, pagination, and trimmed `search`) into `app.core.db.ListParams`. For example, in `app/modules/account/schemas/user.py`:

    ```python
    from pydantic import Field

    from app.modules.account.enums import UserStatus
    from app.core.api import ListQuery


    class UserListQuery(ListQuery):
        _sortable_fields = frozenset({'id', 'username', 'status_id', 'created_at'})

        id: list[int] | None = Field(default=None, description='Filter by user IDs')
        username: str | None = Field(default=None, description='Filter by username')
        status_id: list[UserStatus] | None = Field(default=None, description='Filter by status IDs')
    ```

    Then inject it into a path operation function with `Annotated[UserListQuery, Query()]`:

    ```python
    from typing import Annotated

    from fastapi import Query

    from app.modules.account.schemas.user import PublicUserResponse, UserListQuery
    from app.core.api import PaginatedResponse


    @router.get('')
    async def get_list(
        user_service: UserServiceDep,
        query: Annotated[UserListQuery, Query()],
    ) -> PaginatedResponse[PublicUserResponse]:
        users = await user_service.get_list(query.to_list_params())

        return PaginatedResponse[PublicUserResponse](
            items=[PublicUserResponse.model_validate(user) for user in users.items],
            pagination=users.pagination,
        )
    ```

- **Health & Readiness Probes (`app/core/health.py`):** Root-mounted `health_router` exposes `GET /health` (process-only liveness returning `200 OK` without touching external dependencies) and `GET /ready` (concurrent PostgreSQL + Redis checks bounded by a 2s timeout, returning `200 OK` or `503 Service Unavailable` with `Cache-Control: no-store` and no raw error leakage). `LoggingMiddleware` suppresses healthy (`< 400`) access logs on `/health` and `/ready` by default while still propagating `X-Request-ID` and logging `503`/failed probes. Because `/ready` is unauthenticated/unthrottled and queries PostgreSQL and Redis directly, production reverse proxies or ingress should restrict `/ready` (and optionally `/health`) to internal/cluster networks.

- `app.core.api.ConfigurableRateLimiter` — a wrapper around `RateLimiter` from `fastapi-limiter` that allows enabling/disabling rate limiting via config (`RATE_LIMITER_ENABLED`) and ships standard `RateLimitPreset` tiers (`STRICT`: 5/60s, `AUTH`: 10/60s, `WRITE`: 30/60s, `READ`: 60/60s).

    On an `APIRouter` using a preset:

    ```python
    from app.core.api import ConfigurableRateLimiter, RateLimitPreset

    router = APIRouter(dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.READ))])
    ```

    Or on a specific route with a custom window:

    ```python
    from app.core.api import ConfigurableRateLimiter


    @router.get('/', dependencies=[Depends(ConfigurableRateLimiter(times=15, seconds=60))])
    async def index(): ...
    ```

    With this configuration hook, you can set `RATE_LIMITER_ENABLED=False` in `.test.env` to disable rate limiting in tests.

- **Direct HTTP responses & RFC 9457 Problem Details:** Endpoints return resource schemas directly (`UserResponse`, `PresignedUploadResponse`, `PaginatedResponse[T]`, `MessageResponse` on `202 Accepted`, and `204 No Content` with an empty body on delete/action endpoints). `app.core.api` provides shared API exceptions (`GeneralException`, `InvalidInput`, `NotFoundException`, `NotAuthorizedException`, `ConflictException`, `RateLimitExceededException`, `ActionNotAllowed`) and core `ErrorKey` values with optional `error_key`, `error_params`, `title`, and HTTP `headers` support, serialized uniformly as RFC 9457 `application/problem+json` (`ProblemDetail`) by `app.core.exception_handlers.ExceptionHandlers` (module-specific error keys live in each module's `enums.py`). `configure_problem_openapi(app)` aligns OpenAPI `422` validation schemas to `ProblemDetail`, and `problem_responses(...)` documents additional error status codes cleanly on routes.

### Config

**Key Notes:**

- Application settings are accessed via `app.core.configs.app_config`.
- Each module can define its own `config.py` (when needed), inheriting from `app.core.configs.BaseConfig`.
- Configs load parameters from `.env`.
- `.test.env` overrides configuration parameters for the `testing` environment.
- `.sample.env` documents all available settings and should be copied to `.env` on initial setup.

### Dependency Injection

While external DI containers like [python-dependency-injector](https://github.com/ets-labs/python-dependency-injector) can make certain patterns more portable across frameworks, for simplicity and consistency this project sticks with FastAPI's built-in DI system.

### Policies: Action access logic

**Key Notes:**

- Policy files should be placed in the `policies/` directory of a module.

Separating action access logic from business logic works well on medium-to-large projects and keeps authorization rules much easier to maintain long term—without needing any third-party library. This pattern isn't wired into a module yet, so here is how it looks in practice.

In `app/modules/our_module/policies/users.py`:

```python
from app.modules.account import ActiveUser
from app.core.api import ActionNotAllowed


async def can_update(user: ActiveUser) -> bool:
    # Any logic needed to restrict access to this action.
    if not user.is_admin:
        raise ActionNotAllowed("You don't have permission to update the user")

    return True
```

Use it directly in a path operation function:

```python
@router.patch('/{user_id}', dependencies=[Depends(can_update)])
async def update(user_id: int) -> None: ...
```

You can also call the policy inside a service method by passing the required parameters:

```python
from app.modules.our_module.policies.users import can_update


async def update_status(self, user_id: int, status_id: UserStatus) -> User:
    user = await self.get(user_id)
    # Raises ActionNotAllowed if the check fails.
    await can_update(user)
    ...
```

This keeps action access checks centralized, reusable, and aligned with the Single Responsibility Principle (SRP).

### Gateways: Sync cross-module communication

**Key Notes:**

- Gateways should be placed in `gateway.py` inside each module.

A Gateway provides a single entry point for all synchronous external calls into a module. First, define the interface that external callers will depend on:

```python
from app.modules.account.schemas.user import UserDTO
from app.core.db import ListParams, PaginatedResult


class AccountGatewayInterface(ABC):
    @abstractmethod
    async def get_user(self, user_id: int) -> UserDTO | None:
        """
        Returns User model by given user_id.
        """
        raise NotImplementedError

    @abstractmethod
    async def get_user_list(self, params: ListParams) -> PaginatedResult[UserDTO]:
        """
        Returns PaginatedResult with a list of User models. ListParams input parameter can be used
        to pass pagination, sort and filter parameters
        """
        raise NotImplementedError
```

Next, implement the interface:

```python
from app.modules.account.services.user import UserService


class AccountGateway(AccountGatewayInterface):
    def __init__(self, user_service: UserService) -> None:
        self._user_service = user_service

    async def get_user(self, user_id: int) -> UserDTO | None:
        user = await self._user_service.get(user_id)

        return UserDTO(**user.to_dict()) if user else None

    async def get_user_list(self, params: ListParams) -> PaginatedResult[UserDTO]:
        return (await self._user_service.get_list(params)).to_schema(UserDTO)
```

Because the Gateway is wired as a FastAPI dependency, FastAPI resolves all underlying service and repository dependencies automatically.

Define the factory function and `Annotated` dependency type:

```python
from app.modules.account.gateway import AccountGateway as AccountGatewayClass
from app.modules.account.gateway import AccountGatewayInterface
from app.modules.account.services.user import UserService as UserServiceClass


async def get_gateway(user_service: Annotated[UserServiceClass, Depends(get_user_service)]) -> AccountGatewayInterface:
    return AccountGatewayClass(user_service=user_service)


AccountGateway = Annotated[AccountGatewayInterface, Depends(get_gateway)]
```

In `app/modules/account/__init__.py`, explicitly declare the module's public exports:

```python
from app.modules.account.dependencies.services import AccountGateway, ActiveUser, CurrentUser
from app.modules.account.events import UserCreated, UserDeleted
from app.modules.account.routers import router_v1
from app.modules.account.schemas.user import UserDTO

__all__ = [
    'router_v1',
    'CurrentUser',
    'ActiveUser',
    'AccountGateway',
    'UserDTO',
    'UserCreated',
    'UserDeleted',
]
```

Other modules can then inject and call the Gateway via FastAPI DI:

```python
from app.modules.account import AccountGateway


@router.get('/comments/{comment_id}')
async def get(account_gateway: AccountGateway) -> CommentResponse:
    ...
    user = await account_gateway.get_user(user_id)
    ...
```

In this structure, a module exposes only dependencies, entity DTOs, events, and routers. While exposing only `AccountGateway` would be slightly stricter, also exposing `ActiveUser` and `CurrentUser` lets routes leverage FastAPI's DI directly while keeping all other cross-module calls routed through the Gateway.

The goal is not to maximize abstraction everywhere, but to strike a healthy balance between abstraction and simplicity so the codebase remains easy to refactor and scale.

Another benefit of the Gateway boundary is microservice readiness: if a module is later extracted into a separate service, you only need a new `AccountGateway` implementation making HTTP calls to that service (the same applies to `CurrentUser`, `ActiveUser`, and events). Because only `UserDTO` is exposed—never the ORM model—other modules continue working without changes.

## Services

### Events service: Typed async cross-module communication

**Used:**

- First-party typed async in-process bus: `InProcessEventsService` (`app/core/services/events/providers/in_process/service.py`)

**Key Notes:**

- Place Events in `events.py` and async Listeners (`async def`) in `listeners.py` within each module.
- Define events by subclassing `app.core.services.events.BaseEvent` (immutable Pydantic `BaseModel` with `frozen=True`, auto-generated `event_id: UUID` and UTC `occurred_at: datetime`, and a non-empty `__event_name__: ClassVar[str]` without whitespace).
- Use the typed `@listener(MyEvent)` decorator from `app.core.services.events` to register an async handler receiving the exact `MyEvent` instance directly (`Callable[[E], Awaitable[None]]`).
- Import all module `listeners.py` files in `app/bootstrap/listeners.py` — loaded on startup by `app/main.py` (and tests) as well as the Taskiq `queue_worker` (`app.bootstrap.tasks app.bootstrap.listeners`), while standalone CLI scripts that expect listeners to run must import `app.bootstrap.listeners` explicitly.
- Use `EventsServiceDep` from `app.core.deps` (or `get_events_service()` from `app.core.services.events` in workers/scripts) and call `await events_service.dispatch(MyEvent(...))` post-commit.
- `await events_service.dispatch(...)` executes listeners **inline and sequentially before the HTTP response returns** (logging `event_listener_failed` with per-listener error isolation outside `testing`, raising on failure in `testing`, and never swallowing `asyncio.CancelledError`). Keep listeners fast and offload slow, external, or retriable work to Taskiq via `await my_task.kiq(...)`. Listeners run **outside FastAPI DI** (never share the caller's session — open a short-lived `async_session()` + `build_*_service(session)` only when DB access is needed).

`InProcessEventsService` keeps the contract clean (`EventsServiceInterface`, `BaseEvent` with `event_id` / `occurred_at`, and `resolve_event_type()`) so adding a **transactional outbox** or swapping in an **external message broker** (RabbitMQ, Redis Streams, or Kafka) later requires no changes to existing `BaseEvent` models or `@listener` handlers.

Example Event:

```python
from typing import ClassVar
from pydantic import EmailStr
from app.core.services.events import BaseEvent


class UserCreated(BaseEvent):
    __event_name__: ClassVar[str] = 'user_created'

    id: int
    email: EmailStr
    username: str
```

Example Listener using `@listener`:

```python
from app.modules.account import UserCreated
from app.core.services.events import listener


@listener(UserCreated)
async def user_created_listener(event: UserCreated) -> None: ...
```

Dispatching an event with `EventsServiceDep`:

```python
from app.modules.account import UserCreated
from app.core.deps import EventsServiceDep


@router.post('/users', status_code=201)
async def create_user(events_service: EventsServiceDep) -> UserResponse:
    ...
    await events_service.dispatch(UserCreated(id=user.id, email=user.email, username=user.username))
    ...
```

### Cache service

**Used:**

- Async Redis client: [redis-py (`redis.asyncio`)](https://redis.readthedocs.io)
- Serialization: `pydantic_core` JSON (`to_json` / `from_json`, supporting Pydantic models, `UUID`, `datetime`, `Decimal`, `Enum`, dataclasses, and primitives)
- Storage provider: [Redis](https://redis.io)

**Key Notes:**

- `RedisCacheService` shares the application's `redis.asyncio` client wired in `app/main.py` lifespan (`init_cache_service` / `close_cache_service`) and lazily opens a loop-scoped client when called from background workers or scripts.
- Controlled by `CACHE_ENABLED` (disabled in `.test.env`), `CACHE_KEY_PREFIX` (defaults to `cache`), and `REDIS_SOCKET_TIMEOUT`; fails open with structured warnings on Redis connectivity or deserialization errors.
- Use `CacheServiceDep` from `app.core.deps` to inject `CacheServiceInterface` (`get`, `set`, `get_or_set`, `delete`, `delete_by_prefix`, `exists`) into services or routes, or call `get_cache_service()` from `app.core.services.cache` in Taskiq workers and standalone scripts.
- `get` and `get_or_set` support an optional `model` (`type[BaseModel]`) for typed Pydantic JSON rehydration (`model_validate_json`), failing open on schema drift; `delete_by_prefix` scans with glob-escaped prefixes and removes keys via non-blocking `UNLINK`.

Cache-aside reads and explicit invalidation in a service:

```python
from app.core.services.cache import CacheServiceInterface


class CatalogService:
    def __init__(self, product_repo: ProductRepository, cache: CacheServiceInterface) -> None:
        self._product_repo = product_repo
        self._cache = cache

    async def get_product(self, product_id: int) -> ProductDTO | None:
        return await self._cache.get_or_set(
            key=f'catalog:product:{product_id}',
            ttl=300,
            factory=lambda: self._load_product(product_id),
            model=ProductDTO,
        )

    async def update_product(self, product_id: int, data: ProductUpdate) -> Product:
        ...
        await self._product_repo.commit()
        await self._cache.delete(f'catalog:product:{product_id}')
        return product
```

Direct cache operations via `CacheServiceDep` (or `get_cache_service()` in workers):

```python
from app.core.deps import CacheServiceDep


@router.get('/')
async def index(cache_service: CacheServiceDep) -> dict[str, str]:
    ...
    await cache_service.set(key='items:1', value={'name': 'Widget'}, ttl=60)
    await cache_service.get('items:1')
    await cache_service.exists('items:1')
    await cache_service.delete('items:1')
    await cache_service.delete_by_prefix('items:')
```

### Queue service

**Used:**

- Async distributed task manager: [Taskiq](https://taskiq-python.github.io)
- Taskiq Redis broker: [Taskiq-Redis](https://github.com/taskiq-python/taskiq-redis)
- Message broker: [Redis](https://redis.io)

**Key Notes:**

- Import `broker` from `app.core.queue` and decorate typed `async def` functions with `@broker.task(task_name='<mod>.<action>')`; always set an explicit `task_name` so in-flight messages survive module/function refactors.
- Non-testing environments use `RedisStreamBroker` (`consumer_id='0'`, `xread_count=1`, `idle_timeout=300_000` for at-least-once delivery — keep tasks idempotent — and bounded `maxlen=10_000`) with a `JSONSerializer`-backed `RedisAsyncResultBackend` (`result_ex_time=3600`); `testing` uses `InMemoryBroker`.
- Periodic/scheduled tasks pass `schedule=[{'cron': '...'}]` directly to `@broker.task(...)`; `queue_scheduler` (`TaskiqScheduler` with `LabelScheduleSource`) picks up and triggers them automatically.
- Broker startup/shutdown (`init_queue()` / `close_queue()` from `app.core.queue`) is wired into FastAPI `lifespan` alongside non-testing DB engine disposal (`engine.dispose()`), while Taskiq `WORKER_SHUTDOWN` logs and continues past individual cleanup errors (cache, storage, `engine.dispose()`) so broker and result-backend pools still disconnect.
- Place module tasks in `tasks.py` and import them in `app/bootstrap/tasks.py` so workers and the scheduler discover them. Enqueue tasks directly via `await my_task.kiq(...)` (preserving static type-checking, Taskiq parameter parsing, and `.kicker().with_labels(...)`).
- `routes | listeners -> tasks -> services` (enforced by `import-linter`): `routes` and `listeners` are independent top-level entrypoints above `tasks`, which sits above `services`. `tasks` must never import `routes` or `listeners`, and services must never import `tasks.py` — trigger background work from `routes` or `listeners`, or inject an `enqueue` callable (`JobService.start_job` / `app/core/services/mail/service.py`).

Example queue task:

```python
from app.core.queue import broker
from app.core.services.mail.base_service import EmailData
from app.core.services.mail.providers.aiosmtplib.service import AioSmtpLibMailService


@broker.task(task_name='mail.send')
async def send_email_task(content: str, email_data: EmailData) -> None:
    await AioSmtpLibMailService.send_raw(content=content, email_data=email_data)
```

Enqueueing a task:

```python
await send_email_task.kiq(content=template.render(), email_data=email_data)
```

#### Triggering Tasks Without Circular Dependencies

Because background tasks sit below `routes | listeners` and above `services` (`routes | listeners -> tasks -> services`, enforced by `import-linter`), **`services` must never import `tasks.py`**. Otherwise, services importing tasks to enqueue work while tasks import services to run business logic creates the classic `service <-> tasks` circular dependency.

To keep dependencies strictly acyclic as your codebase grows, use these three standard patterns:

1. **Entrypoint Dispatch (`routes -> tasks` & `routes -> services`) — for user-triggered async jobs:**
   The HTTP route validates input, coordinates state via a service, and enqueues the task directly (`await my_task.kiq(...)`), or passes an `enqueue` callback into `job_service.start_job(..., enqueue=lambda job_id: my_task.kiq(job_id=job_id, ...))` (see `app/modules/jobs/services.py`).
2. **Domain Events (`service -> BaseEvent -> listeners -> tasks`) — for post-commit business side effects:**
   The domain service commits its transaction and dispatches a `BaseEvent` via `EventsServiceDep` (`await self._events.dispatch(OrderPaid(...))`). An async handler in `listeners.py` (entrypoint layer) subscribes to the typed event (`@listener(OrderPaid)`) and calls `await generate_invoice_task.kiq(...)`, keeping services 100% ignorant of queues.
3. **Dependency Inversion at the Composition Root (`Protocol` / callable injection) — for reusable infrastructure ports like `MailService`:**
   When a shared service contract genuinely includes `.queue()`, define the typed `Protocol` once in the package's shared contracts module (`EnqueueEmailFn` in `app/core/services/mail/base_service.py`) instead of inside a provider or per caller. Keep `tasks.py` depending strictly downward on `service.py` (`send_email_task` -> `AioSmtpLibMailService.send_raw(...)`), and wire them together at the composition root (`app/core/services/mail/service.py` passing `enqueue=send_email_task.kiq`). If a domain module grows to multiple services triggering several internal tasks, group the enqueue methods into one shared `<Module>TaskDispatcher` `Protocol` (e.g., in `ports.py`, implemented in `tasks.py`) rather than repeating per-task callbacks across services.

> [!TIP]
> **Watch out for `deps.py <-> tasks.py` cycles in domain modules:** If a module's `tasks.py` imports `build_*_service` from `deps.py`, do **not** also import `tasks.py` inside `deps.py`. In domain modules, pass `enqueue` from `routes` or `listeners` (method injection) or keep worker `build_*_service` helpers separate from FastAPI DI wiring.

**What to avoid:**

- **String-based task lookups** (e.g., `send_task('mail.send')`) — erases static type checking (`ty`), IDE autocomplete, and safe parameter refactoring.
- **Lazy imports inside methods** (e.g., `from .tasks import ...` inside a service method) — masks architectural cycles from `import-linter` instead of fixing the dependency direction.

### Mail service

**Used:**

- Async email handling: [aiosmtplib](https://aiosmtplib.readthedocs.io/en/stable)
- Test SMTP server: [Mailpit](https://github.com/axllent/mailpit)
- Template engine: [Jinja2](https://jinja.palletsprojects.com)

**Key Notes:**

- Use `MailServiceDep` from `app.core.deps` to inject an `app.core.services.mail.MailServiceInterface` instance via FastAPI DI.
- Each email template must subclass `app.core.services.mail.BaseTemplate` and implement `_get_dir(...)` and `_get_name(...)`.
- Place email template classes in `emails/templates.py` inside each module, and HTML templates in `emails/views/`.
- Emails can be sent immediately (`AioSmtpLibMailService.send`) or dispatched in the background (`send_email_task` via `app/core/services/mail/service.py` wiring `send_email_task.kiq` into `AioSmtpLibMailService`).

Example email template class:

```python
from app.core.services.mail import BaseTemplate


class UserRegistration(BaseTemplate):
    def __init__(self, username: str, project_name: str, link: str):
        self.username = username
        self.project_name = project_name
        self.link = link

    def _get_dir(self) -> Path:
        return Path(__file__).resolve().parent / 'views'

    def _get_name(self) -> str:
        return 'user_registration.html'
```

Corresponding HTML template `user_registration.html`:

```html
<h1>Hello {{ username }}!</h1>

<p>You have successfully registered on <b>{{ project_name }}</b>.</p>
<p>To finish the registration process, please follow this link: <a href="{{ link }}">Finish Registration</a></p>
<p>Thank you and welcome to your new account!</p>
```

Sending an email with `MailServiceDep`:

```python
from app.core.services.mail import EmailData
from app.core.deps import MailServiceDep


@router.get('/')
async def index(mail_service: MailServiceDep) -> MessageResponse:
    ...
    email_data = EmailData(subject='Successful registration', recipient=user.email)
    template = UserRegistration(username=user.username, project_name=app_config.PROJECT_NAME, link=link)
    await mail_service.send(template=template, email_data=email_data)

    # Or send in the background via Taskiq
    await mail_service.queue(template=template, email_data=email_data)
```

### Logging service

**Used:**

- Logging solution: [structlog](https://www.structlog.org/en/stable)

**Key Notes:**

- Customize structlog configuration in `app/core/services/log/providers/structlog/setup.py`.
- `logger` is configured as a Singleton implementing `app.core.services.log.LogServiceInterface` and is exported from `app/core/deps.py`.
- Both sync and async logging methods are supported.

Usage:

```python
from app.core.deps import logger

await logger.a_info('Something happened')
```

### Storage service

**Used:**

- Async S3 client: [aioboto3](https://aioboto3.readthedocs.io)
- Local S3-compatible object storage: [RustFS](https://rustfs.com) (`rustfs` + `rustfs_init` in `docker-compose.yaml`)

**Key Notes:**

- `StorageServiceDep` from `app.core.deps` (or `get_storage_service()` from `app.core.services.storage`) provides an implementation of `StorageServiceInterface`.
- `StorageServiceInterface` exposes `generate_presigned_put_url`, `generate_presigned_get_url` (with optional attachment filename sanitization), `head_object`, `put_object`, `get_object_bytes`, and `delete_object`.
- `S3StorageService` separates `S3_ENDPOINT_URL` (used for internal server-to-S3 operations like `head_object`, `put_object`, `get_object_bytes`, `delete_object`) from `S3_PUBLIC_ENDPOINT_URL` (used to sign presigned URLs returned to clients), and supports configurable `S3_ADDRESSING_STYLE` (`path`, `virtual`, or `auto`).
- On `docker compose up`, `rustfs_init` ensures `S3_TEMP_BUCKET` (`temp-upload`, with a 1-day expiration lifecycle rule) and `S3_MAIN_BUCKET` (`main-storage`) exist.
- `get_storage_service()` returns a process-wide `S3StorageService` singleton that keeps lazily opened, pooled internal and public aioboto3 clients (pool size `S3_MAX_POOL_CONNECTIONS`). They are closed via `close_storage_service()` on FastAPI app shutdown (lifespan) and on Taskiq `WORKER_SHUTDOWN` (`app/core/queue/setup.py`).

## Modules

### Account (Authorization and Authentication) module

**Used:**

- JWT handling: [PyJWT](https://pyjwt.readthedocs.io/en/stable)
- Password hashing: [PassLib](https://passlib.readthedocs.io/en/stable)

**Key Notes:**

- Login & logout endpoints:
  - **POST** `/api/v1/account/auth/login`
  - **POST** `/api/v1/account/auth/logout`
- Registration & email verification endpoints:
  - **POST** `/api/v1/account/auth/register`
  - **POST** `/api/v1/account/auth/verify-email`
  - **POST** `/api/v1/account/auth/resend-verification-email`
- Token refresh endpoint:
  - **POST** `/api/v1/account/auth/refresh-token`
- Password recovery endpoints:
  - **POST** `/api/v1/account/auth/restore-password`
  - **POST** `/api/v1/account/auth/reset-password`
- Users read endpoints (returns `PublicUserResponse` with `id`, `username`, `status_id` — no email PII):
  - **GET** `/api/v1/account/users?sort=id:desc,username:asc&page=1&per_page=3&id=1&id=2`
  - **GET** `/api/v1/account/users/2`
- Profile CRUD & verification endpoints:
  - **GET** `/api/v1/account/profile`
  - **PATCH** `/api/v1/account/profile` (supports username, email change via pending verification, `cancel_pending_email`, and password change verified with `current_password`)
  - **POST** `/api/v1/account/profile/resend-verification`
  - **DELETE** `/api/v1/account/profile`
- Dependencies `CurrentUser` (allows authenticated non-active users) and `ActiveUser` (requires `UserStatus.ACTIVE`) retrieve the authenticated `UserDTO` from the bearer access token for cross-module routes; inside `app/modules/account/`, `CurrentUserDep` and `ActiveUserDep` return the ORM `User`.
- `AccountGateway` provides centralized synchronous access to the module's capabilities.
- Exposes `UserCreated` and `UserDeleted` events for other modules to subscribe to.
- Module-specific error keys live in `AccountErrorKey` (`app/modules/account/enums.py`).

The Account module implements authorization/authentication, email verification, and profile management based on JWT access tokens and DB-backed tokens. It lives in `app/modules/account/`, with its public interface declared in `app/modules/account/__init__.py`.

- **OAuth2-compatible login & token refresh:** `POST /api/v1/account/auth/login` and `POST /api/v1/account/auth/refresh-token` return an RFC 6749 §5.1-compliant flat `TokenResponse` (`access_token`, `token_type: "bearer"`, `expires_in`, `refresh_token`, `refresh_token_expires_at`) with `Cache-Control: no-store`, so Swagger UI's OAuth2 **Authorize** flow works directly with `OAuth2PasswordBearer`.
- **Email verification & password reset links:** newly registered users start with `UserStatus.NOT_VERIFIED`; verification emails link to `FRONTEND_URL/verify-email?token=...` (and password reset emails link to `FRONTEND_URL/reset-password?token=...`), which the frontend confirms via `POST /api/v1/account/auth/verify-email` (`204 No Content`, preventing email scanners from consuming one-time tokens via link prefetch) or `POST /api/v1/account/auth/reset-password`. Verification lifetime and resend cooldown are controlled by `VERIFICATION_TOKEN_EXPIRE_HOURS` and `VERIFICATION_TOKEN_RATE_MINUTES`. Public `resend-verification-email` and `restore-password` endpoints return generic `202 Accepted` (`MessageResponse`) responses to prevent account enumeration.
- **Profile updates & email changes:** updating `email` stores the requested address in `pending_email` and sends a confirmation link until verified (can be cancelled with `cancel_pending_email=True` or resent via `POST /api/v1/account/profile/resend-verification`); changing `password` requires `current_password` verification. Both password changes and password resets revoke all active refresh tokens for the user.
- **Unified DB-backed tokens:** `account_tokens` stores HMAC-SHA256 hashed refresh, email verification, and password reset tokens (indexed by 24-character token prefix and `type_id`, verified in constant time against the full token hash), supporting multiple concurrent refresh-token sessions per user (`POST /api/v1/account/auth/logout` revokes the targeted session).
- **Soft-delete uniqueness:** active `email` and `username` uniqueness uses PostgreSQL partial unique indexes (`WHERE deleted_at IS NULL`) so soft-deleted users' emails and usernames can be reused.

### Files (File uploads) module

**Used:**

- Persistent file metadata table: `files_storage_files` (`app.modules.files.models.StorageFile`)
- Direct-to-object-storage presigned upload flow: `FileService`
- Scheduled cleanup task: `cleanup_expired_files` (`app.modules.files.tasks`)

**Key Notes:**

- `app.modules.files` is a built-in peer module coordinating DB records in `files_storage_files` (storing `user_id` as an opaque integer identifier without cross-module SQL FKs or ORM relationships) with object storage operations via `StorageServiceInterface`.
- `FileStatus` (`INIT`, `SUCCESS`) and `FileErrorKey` live in `app/modules/files/enums.py`. Pass any module-defined `IntEnum` or `int` as `file_type` on an `UploadPolicy`.
- Define upload validation rules (bucket attribute, key prefix, allowed extensions/MIME types, max size, TTL, and optional async `pre_sign_guard` accepting `UserDTO`) using `UploadPolicy` and register them at module startup via `register_upload_policy(...)` from `app.modules.files` (conflicting `upload_type` or `file_type` registrations fail fast with `ValueError`).
- `FileService` is injected into routes/services via `FileServiceDep` (from `app.modules.files`), or constructed inside background workers via `build_file_service(session)`.
- Clients request a presigned PUT URL via **POST** `/api/v1/storage/upload-url`, upload directly to S3/RustFS, and finalize via **POST** `/api/v1/storage/files/{external_id}/finish` (verifying ownership via `ActiveUser.id`, expiration, and object existence/size via `head_object`).
- `FileService.create_download_url(...)`, `get_content(...)`, and `delete(...)` handle private presigned downloads, byte reads, and coordinated DB + object deletion.
- `cleanup_expired_files` runs daily at 03:00 UTC (`schedule=[{'cron': '0 3 * * *'}]`) via `queue_scheduler` to purge expired files and stale `INIT` records (older than 24 hours).

### Jobs (Background jobs) module

**Used:**

- Persistent job tracking table: `jobs_tasks` (`app.modules.jobs.models.Job`)
- JSONB metadata updates and active-job queries: `JobRepository`

**Key Notes:**

- `app.modules.jobs` is a built-in peer module providing DB-backed tracking for asynchronous background tasks.
- `JobStatus` (`PENDING`, `RUNNING`, `COMPLETED`, `FAILED`, `CANCELLED`) and `JobErrorKey` live in `app/modules/jobs/enums.py`. Pass any module-defined `IntEnum` or `int` as `type_id` when starting jobs.
- `jobs_tasks.user_id` is stored as an opaque integer identifier (indexed, with no cross-module SQL foreign key or ORM relationship).
- `JobService` is injected into routes/services via `JobServiceDep` (from `app.modules.jobs`), or constructed inside background workers via `build_job_service(session)` with an `AsyncSession`.
- `job_service.start_job(...)` creates a `PENDING` job record and invokes the supplied `enqueue(job_id)` callback, marking the job `FAILED` with `JobErrorKey.ENQUEUE_FAILED` if enqueueing fails.
- Workers update state using lifecycle helpers: `mark_running`, `update_progress`, `mark_completed`, `mark_failed` (accepting `JobErrorKey`, any `StrEnum`, or `str` plus optional `error_params`), and `mark_cancelled` (atomically merging JSONB `meta` patches).
- Clients can poll job status and metadata via **GET** `/api/v1/jobs/{external_id}` (scoped to `ActiveUser.id`).

## Development Environment and Tooling

### Package manager and deployment

**Used:**

- Package manager: [uv](https://docs.astral.sh/uv)
- Development environment: [Docker](https://www.docker.com) and [Docker Compose](https://docs.docker.com/compose)

See [Quick Start](#quick-start) for initial Docker Compose setup. Common container and local workflows:

**Check application logs:**

- `docker compose logs web`

**Install dependencies locally:**

- `uv sync --extra dev`

**Manage Alembic migrations:**

- `docker compose exec web alembic upgrade head` — apply all pending migrations
- `docker compose exec web alembic downgrade -1` — revert the latest migration
- `docker compose exec web alembic revision --autogenerate -m "create some table."` — generate a new migration

**Production Docker image:**

`Dockerfile` is multi-stage: `docker-compose.yaml` targets the `dev` stage (with dev dependencies, `uv`, and `--reload` via `start.sh`), while the default `prod` stage excludes `uv` and dev extras, precompiles bytecode, runs as the non-root `app` user (UID `10001`), and launches `uvicorn` without `--reload` (configured via `HOST`, `PORT`, `WEB_CONCURRENCY`, `TIMEOUT_GRACEFUL_SHUTDOWN`, and `FORWARDED_ALLOW_IPS`).

```bash
# Build the default non-root production image
docker build -t my-app:latest .

# Run DB readiness + Alembic migrations as a one-off release job / initContainer
docker run --rm --env-file .env.prod my-app:latest ./prestart.sh

# Run the API server (configure /health and /ready probes in your orchestrator)
docker run -d --stop-timeout 30 --env-file .env.prod -p 8000:8000 my-app:latest

# Reuse the same image for Taskiq worker and scheduler
docker run -d --stop-timeout 30 --env-file .env.prod my-app:latest \
  taskiq worker --max-async-tasks 15 --wait-tasks-timeout 20 app.core.queue:broker app.bootstrap.tasks app.bootstrap.listeners
# Run only a single scheduler replica to avoid duplicate cron triggers
docker run -d --env-file .env.prod my-app:latest \
  taskiq scheduler app.core.queue:scheduler app.bootstrap.tasks
```

> [!NOTE]
> Each Uvicorn worker creates its own SQLAlchemy connection pool (`pool_size=5, max_overflow=10`). When scaling horizontally across Kubernetes pods, consider setting `WEB_CONCURRENCY=1` per pod and keeping `LOG_HANDLERS=stream` in multi-worker containers.

### Static code analyzers, linters and boundary checks

**Used:**

- Linter and code formatter: [Ruff](https://docs.astral.sh/ruff)
- Type checker: [ty](https://docs.astral.sh/ty)
- Architectural boundary linter: [Import Linter](https://import-linter.readthedocs.io)

**Key Notes:**

- `Ruff` enforces consistent style and lint rules, `ty` handles static type checking, and `import-linter` enforces modular monolith and layered architecture contracts.
- All three tools are configured in `pyproject.toml`.

**Ruff:**

- `ruff check .` — check without fixing
- `ruff check --fix .` — check and auto-fix
- `ruff format .` — format code

**ty:**

- `ty check` — run type checking

**import-linter:**

- `lint-imports` — verify cross-module and layered architecture contracts

### Testing

**Used:**

- Test framework: [pytest](https://docs.pytest.org/en/stable)
- Environment management: [pytest-dotenv](https://pypi.org/project/pytest-dotenv)
- AsyncIO support: [pytest-asyncio](https://pypi.org/project/pytest-asyncio)
- Fake data generator: [Faker](https://faker.readthedocs.io/en/master)
- Factories: [Factory Boy](https://factoryboy.readthedocs.io/en/stable)
- Datetime mocking: [freezegun](https://github.com/spulec/freezegun)
- ASGI lifespan support: [asgi-lifespan](https://github.com/florimondmanca/asgi-lifespan)
- Tests coverage: [Coverage.py](https://coverage.readthedocs.io/en/stable)
- Async HTTP client: [HTTPX](https://www.python-httpx.org/)

**Key Notes:**

- `.test.env` overrides `.env` settings for the `testing` environment.
- Database tables are created once before the test session and dropped once afterward to keep tests fast; the `db` fixture in `tests/conftest.py` handles per-test rollback and `TRUNCATE ... RESTART IDENTITY CASCADE` cleanup, while `client` wraps the app with `LifespanManager` so startup/shutdown hooks execute during integration tests.
- Use the `tests.utils.login_user` helper to authenticate users in integration tests.
- All model factories must inherit from `tests.factories.async_alchemy_factory.AsyncSQLAlchemyModelFactory`, which extends `factory.alchemy.SQLAlchemyModelFactory` for async SQLAlchemy sessions.
- Configure `pytest` options in `pyproject.toml`.

**pytest:**

- `docker compose exec web pytest` — run all tests
- `docker compose exec web pytest -v -s` — run tests with verbose output and stdout
- `docker compose exec web pytest tests/modules/account/unit/repositories/test_user.py` — run tests in a specific file

**Coverage:**

- `docker compose exec web coverage run -m pytest` — run tests with coverage
- `docker compose exec web coverage report` — print coverage summary
- `docker compose exec web coverage html` — generate an HTML coverage report

### AI-Assisted Development

This starter kit uses progressive disclosure to keep coding-agent instructions token-efficient across tools (Codex, Cursor, Antigravity, Claude Code, Copilot, etc.):

- [`AGENTS.md`](AGENTS.md) provides compact architectural boundaries, mandatory central wiring checklists, key conventions, and verification commands.
- [`docs/agents/`](docs/agents/) contains focused on-demand guides ([`new-module.md`](docs/agents/new-module.md), [`core-patterns.md`](docs/agents/core-patterns.md), [`testing.md`](docs/agents/testing.md)) that agents read only when relevant to the task.

After forking the repository, fill in the **Project Context (Customize After Forking)** section at the top of `AGENTS.md` with your application's domain, custom modules, and project-specific invariants.

## Contributing

Contributions, bug reports, and architecture suggestions are welcome! Please read the [Contributing Guide](CONTRIBUTING.md) before opening a pull request, or start a thread in [GitHub Discussions](https://github.com/arctikant/fastapi-modular-monolith-starter-kit/discussions) for questions.

To report a security vulnerability privately, see the [Security Policy](SECURITY.md). See [CHANGELOG.md](CHANGELOG.md) for release history.

## License

This project is licensed under the MIT License — see the [LICENSE](LICENSE) file for details.

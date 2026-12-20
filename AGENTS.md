# AGENTS.md

FastAPI Modular Monolith Starter Kit (`Python 3.12+`, fully async I/O). Built around **Layered Architecture**, **Modular Monolith** boundaries, and **pragmatic simplicity** over unnecessary abstraction.

## Project Context (Customize After Forking)

<!-- Replace or fill in after forking; keep concise to preserve token budget. -->
- **Domain:** <!-- e.g., B2B SaaS invoicing API -->
- **Built-in Modules:** `app/modules/account/` (auth, JWT + DB tokens, registration, verification, password reset, profile, users), `app/modules/files/` (presigned S3 uploads, `UploadPolicy`, cleanup task), `app/modules/jobs/` (persistent background job tracking & status polling API), `app/core/` (pure shared infra & provider-abstracted services), `app/bootstrap/` (composition root wiring `models.py`, `routers.py`, `listeners.py`, `tasks.py`).
- **Custom Modules:** <!-- e.g., `app/modules/billing/` (invoices, Stripe webhooks), `app/modules/catalog/` (products) -->
- **Project-Specific Invariants:** <!-- e.g., All monetary amounts stored as integer cents; multi-tenant scoping by `org_id` -->
- **Workspace / Shared Docs:** <!-- Optional if embedded in a monorepo: e.g., see `../AGENTS.md` and `../docs/README.md` -->

## Architecture & Ideology (Non-Negotiable)

- **Intra-module layering:** `routes | listeners -> tasks -> services -> repositories -> models`, using Pydantic `schemas` at API and module boundaries and optional `policies/` for action access checks (enforced by `import-linter`). `routes` and `listeners` are independent top-level entrypoints; `tasks` must never import `routes` or `listeners`; `services`, `repositories`, and `models` must never import `tasks`. Trigger background tasks from `routes` or `listeners.py` (via `BaseEvent`), or invert the dependency by passing an `enqueue` callable/`Protocol` (method-injected like `JobService.start_job`, or constructor-injected at the composition root like `app/core/services/mail/service.py`). Also keep worker `build_*_service` helpers free of `tasks` imports if `tasks.py` imports `deps.py`.
- **Strict cross-module boundaries:** A module must **never** import another module's `models`, `repositories`, `services`, or internal dependencies (`dependencies/`).
  - **Sync cross-module calls:** Import exclusively from `app/modules/<module>/__init__.py` (e.g., `AccountGateway`, `ActiveUser`, `CurrentUser`, `UserDTO` from `app.modules.account`). Gateways expose Pydantic DTOs — never ORM models.
  - **Async cross-module calls:** Dispatch `BaseEvent` subclasses via `EventsServiceDep` and subscribe via `@listener` in `listeners.py`.
- **Unidirectional package direction:** Dependencies flow downward (`app/main.py` + `app/bootstrap/` -> `app/modules/` -> `app/core/`). Domain modules must never import `app/main.py` or `app/bootstrap/`, and `app/core/` must never import `app/modules/` or the composition root (enforced by `import-linter`).
- **Pragmatic compromises (do NOT over-abstract):**
  - Stick to FastAPI's built-in DI (`Depends` / `Annotated`). Never add external DI containers.
  - `AsyncSession` is intentionally shared across repositories within a service so services manage multi-repository transactions (`await repo.commit()` at the service boundary). Do not wrap SQLAlchemy in a Unit-of-Work layer.
- **Async-first I/O:** All DB, Redis, SMTP, S3, HTTP, and queue I/O must be async. Never introduce blocking I/O inside routes or async Taskiq tasks.
- **Canonical reference:** Treat `app/modules/account/` as the live golden example for module layout, naming, DI, and conventions.

## Central Wiring Checklists (Mandatory on Additions)

| When adding... | Required central updates |
|---|---|
| SQLAlchemy model (`<module>_<plural>`, inherits `BaseModel` + optional `SoftDeleteMixin`) | Import in `app/bootstrap/models.py` (automatically wires Alembic and test DB `TRUNCATE` cleanup); generate & review Alembic migration |
| Module router (`router_v1` in `app/modules/<mod>/routers.py`) | Register in `app/bootstrap/routers.py` under `router_v1` |
| Domain module (`app/modules/<mod>/`) | Core/composition-root isolation, account DAG, and intra-module layering are auto-covered by `[tool.importlinter]` wildcards in `pyproject.toml` (keep `app/modules/` strictly for module packages and use canonical plural layer names: `routes`, `listeners`, `tasks`, `services`, `repositories`, `models` — single file or subpackage). Declare one `type = "protected"` facade contract for `app.modules.<mod>.*` in `pyproject.toml` (enforced by `tests/bootstrap/unit/test_wiring.py`); only add extra `forbidden`/`independence` rules for cross-module DAG or zero-coupling boundaries |
| Event listener (`@listener(Event)` in `app/modules/<mod>/listeners.py`) | Import module listeners in `app/bootstrap/listeners.py` (loaded by `app/main.py` and `queue_worker` via `app.bootstrap.tasks app.bootstrap.listeners`); listeners run inline before HTTP responses return and outside FastAPI DI (keep fast / offload via `.kiq(...)`, or open `async_session()` + `build_*_service(session)`) |
| Background/cron task (`@broker.task(task_name=...)` in `app/modules/<mod>/tasks.py`) | Sits between `routes \| listeners` and `services` (`tasks` never imports `routes`/`listeners`; `services` never import `tasks`). Import `broker` from `app.core.queue` and import module tasks in `app/bootstrap/tasks.py`; open DB sessions via `async_session()` (`app.core.db.session`) and build services with `build_*_service(session)` (no FastAPI DI in workers) |
| Upload type | Define a module-local `IntEnum`/`int` ID and register an `UploadPolicy` via `register_upload_policy(...)` at startup (conflicting duplicates raise `ValueError`) |
| Background job type | Define a module-local `IntEnum`/`int` ID and pass it as `type_id` to `JobService` |
| API / domain error key | Add `<domain>.<snake_case>` to a module-local `StrEnum` (e.g., `AccountErrorKey` in `app/modules/account/enums.py`); keep `ErrorKey` (`app/core/api/error_keys.py`) for shared core/permission keys only |
| Environment variable | Add typed field to `AppConfig` (`app/core/configs/app.py`) or module `config.py` (`BaseConfig`), document in `.sample.env`, and set test-safe default in `.test.env` if needed |
| Startup / seed script | Keep idempotent; invoke from `prestart.sh` (run as `python -m app.<...>`) |

## Key Coding & API Conventions

- **API responses & errors:** Return resource schemas directly (`MyResponse`, `PaginatedResponse[T]` with `items` + `pagination`, `MessageResponse` on `202 Accepted`, or `None` with `204 No Content`; `201 Created` on resource creation; RFC 6749 `TokenResponse` with `Cache-Control: no-store` on `/login` & `/refresh-token` so Swagger UI OAuth2 Authorize works). Raise `GeneralException` subclasses (`InvalidInput`, `NotFoundException`, `NotAuthorizedException`, `ConflictException`, `RateLimitExceededException`, `ActionNotAllowed`) with `error_key` — never raise raw `HTTPException`. All errors serialize as RFC 9457 `application/problem+json` (`ProblemDetail`), and `configure_problem_openapi(app)` aligns OpenAPI `422` schemas (`problem_responses(...)` documents explicit error status codes).
- **Repository staging vs committing:** `BaseRepository.create()`, `update()`, and `save()` are **synchronous** (stage in session); `delete()`, `delete_all()`, `flush()`, `commit()`, and `refresh()` are **async**. `create()` and `update()` call `model_dump(exclude_unset=True)`, so passing explicit `None` clears nullable fields natively; `commit()` maps `IntegrityError` to `DatabaseIntegrityException` (subclass of `DatabaseException`).
- **Auth dependencies & module DAG:** Inside `app/modules/account/` use `ActiveUserDep` / `CurrentUserDep` (ORM `User`); in all peer modules (`app/modules/files/`, `app/modules/jobs/`, custom domain modules) import `ActiveUser` / `CurrentUser` from `app.modules.account` (`UserDTO`). `CurrentUser` allows non-active authenticated users, while `ActiveUser` enforces `is_active()`. `app/modules/account/` sits at the bottom of the module DAG and must never import peer modules under `app/modules/`. Cross-module actor references (`user_id: Mapped[int]`) remain opaque integers without cross-module SQL FKs or ORM relationships.
- **Config secrets:** List sensitive fields in `_default_secrets` on `BaseConfig` subclasses so `'changethis'` is rejected.
- **Linter/type/boundary rules:** Configured in `pyproject.toml` (Ruff, `ty`, and `import-linter`, 120-char lines, single quotes). Do not duplicate config rules, and never bypass a broken `import-linter` contract via `ignore_imports` or loosened contracts without user approval.
- **Tests:** Keep tests solid, but lean — prioritize critical invariants, permissions, edge cases, and error paths over boilerplate. Mirror `app/` under `tests/` (`tests/modules/<module>/{unit,integration}/`); factories subclass `AsyncSQLAlchemyModelFactory` (`tests/factories/async_alchemy_factory.py`) and bind `_meta.sqlalchemy_session = db` in an `autouse` fixture.
- **Docs hygiene:** Use repo-relative backtick paths in docs (never machine-specific `file://` URIs) and favor contracts/invariants over large code snippets.
- **Git safety:** Do not run `git add`, `git commit`, `git push`, or `git pull` unless explicitly requested by the user.

## Commands & Verification Loop

Run from repo root locally (`uv run ...`) or inside the container (`docker compose exec web ...`, e.g. when no local `.venv` exists):

```bash
# Lint & format check (fix with: ruff check --fix . && ruff format <changed_files>)
uv run ruff check . && uv run ruff format --check <changed_files>

# Static type check
uv run ty check

# Architectural boundary check
uv run lint-imports

# Tests (requires running Postgres/test DB from .test.env via docker compose)
docker compose exec web pytest
docker compose exec web pytest tests/<path_or_test_file>.py

# Alembic migrations (after importing model in app/bootstrap/models.py)
docker compose exec web alembic revision --autogenerate -m "<message>"
docker compose exec web alembic upgrade head
docker compose exec web alembic downgrade -1
```

Always run `ruff check`, `ty check`, `lint-imports`, and relevant `pytest` targets after code changes. Always inspect autogenerated Alembic migrations before finishing.

## On-Demand Guides (Read Only When Relevant)

| Task | Guide |
|---|---|
| Creating or refactoring a domain module, gateway, or policy | `docs/agents/new-module.md` (+ inspect `app/modules/account/`) |
| Using DB pagination, jobs, file uploads, events, queues, cache, mail, rate limits, logging, config | `docs/agents/core-patterns.md` |
| Writing unit/integration tests or factories | `docs/agents/testing.md` |
| Human project overview & Docker quickstart | `README.md` |

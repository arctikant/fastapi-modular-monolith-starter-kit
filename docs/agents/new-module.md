# Guide: Creating a New Domain Module

Use `app/account/` as the live canonical example. Only create subfiles/directories your module actually needs.

## Canonical Module Layout

```text
app/<module>/
├── __init__.py                  # Public exports ONLY: router_v1, Gateway, DTOs, Events, shared DI deps
├── config.py                    # Optional module BaseConfig subclass
├── enums.py                     # Module StrEnum / IntEnum types
├── events.py                    # Public BaseEvent subclasses (dispatched by this module)
├── exceptions.py                # Optional module GeneralException subclasses (core exports ActionNotAllowed, InvalidInput, etc.)
├── gateway.py                   # <Module>GatewayInterface(ABC) + <Module>Gateway implementation
├── listeners.py                 # Optional @listener(...) handlers subscribed to other modules' events
├── routers.py                   # Aggregates versioned route files into router_v1
├── tasks.py                     # Optional @broker.task workers/cron tasks
├── dependencies/
│   ├── __init__.py
│   ├── repositories.py          # *RepoDep Annotated aliases using DBSessionDep
│   └── services.py              # Internal *ServiceDep + "# External" Gateway/auth DI aliases
├── models/                      # SQLAlchemy models inheriting BaseModel (+ optional SoftDeleteMixin)
├── policies/                    # Optional action authorization checks (can_update, can_delete, ...)
├── repositories/                # BaseRepository[Model, CreateSchema, UpdateSchema] subclasses
├── routes/
│   └── v1/                      # APIRouter per resource
├── schemas/                     # Pydantic request, response, repo Create/Update, ListQuery, and DTOs
├── services/                    # Business logic & transaction boundaries (await repo.commit())
└── emails/                      # Optional BaseTemplate subclasses (templates.py) + Jinja2 HTML views/
```

## Layer Conventions (Refer to `app/account/` for Code)

- **Models (`models/`):**
  - Inherit `BaseModel` (and `SoftDeleteMixin` when soft-delete is needed) from `app.core.db`.
  - Prefix `__tablename__` with module name in plural snake_case (`<module>_<entities>`, e.g., `account_users`).
  - Expose opaque public IDs via `external_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), unique=True, index=True, nullable=False, default=uuid4)` when internal sequential IDs shouldn't leak (see `app/jobs/models.py` and `app/files/models.py`). Keep cross-module actor references like `user_id: Mapped[int]` as opaque integer identifiers without cross-module SQL foreign keys or ORM `relationship()`.
- **Schemas (`schemas/`):**
  - Split cleanly: `*Base` (`ConfigDict(use_enum_values=True, from_attributes=True)`), `*CreateRequest` / `*UpdateRequest`, `*Response`, internal repository DTOs (`*Create` / `*Update`), cross-module `*DTO`, and optional `*ListQuery` (see `app/account/schemas/user.py`).
- **Repositories (`repositories/`):**
  - Subclass `BaseRepository[Model, CreateSchema, UpdateSchema]`. Define `search_fields: tuple[str, ...] = (...)` to enable `search` in `get_paginated_list`.
  - Use `Model.select_not_deleted()` instead of `select(Model)` in custom queries on `SoftDeleteMixin` models.
  - Keep repositories free of password hashing, authentication checks, and business decisions, and avoid calling `commit()` inside them; let services control transactions across repositories (and offload CPU-bound password hashing in services via async `hash_password`/`verify_password`).
- **Services (`services/`):**
  - Constructor-inject repositories and core interfaces (`EventsServiceInterface`, `MailServiceInterface`, `StorageServiceInterface`, etc.) — see `app/account/services/user.py`.
  - Never accept raw HTTP `Request` objects or raise raw `HTTPException`; raise `GeneralException` subclasses (`app.core.api`) with a module-owned `<Module>ErrorKey(StrEnum)` (or core `ErrorKey` for shared errors).
  - Stage writes via synchronous `repo.create(...)` / `repo.update(...)` / `repo.save(...)`, finish with `await repo.commit()`, then dispatch domain events via `await self._events.dispatch(...)`.
  - Services must never import `tasks.py` (enforced by `import-linter`). Trigger background tasks from `routes`, from `listeners.py` reacting to a `BaseEvent`, or via Dependency Inversion (pass an `enqueue` callable/`Protocol` from routes/composition root; keep `deps.py` free of `tasks` imports when `tasks.py` imports `build_*_service` from `deps.py`).
- **Policies (`policies/`):**
  - Place authorization/ownership checks in `app/<module>/policies/<resource>.py` taking `ActiveUser` (`ActiveUserDep` inside `app/account/`, plus loaded entity or ID when needed) and raising `ActionNotAllowed` (`app.core.api`).
  - Attach to routes with `dependencies=[Depends(can_...)]` or await directly inside service methods.
- **Dependencies (`dependencies/`):**
  - `dependencies/repositories.py`: define `get_<entity>_repository(db: DBSessionDep)` and `<Entity>RepoDep = Annotated[..., Depends(...)]`.
  - `dependencies/services.py`: define internal `<Entity>ServiceDep` and a `# External` section exposing `<Module>Gateway = Annotated[<Module>GatewayInterface, Depends(get_gateway)]` (see `app/account/dependencies/services.py`).
- **Gateway & Public Surface (`gateway.py`, `__init__.py`):**
  - Define `<Module>GatewayInterface(ABC)` + `<Module>Gateway` in `gateway.py` (see `app/account/gateway.py`). Convert ORM models to `*DTO` (`DTO(**model.to_dict())` or `(await service.get_list(params)).to_schema(DTO)`).
  - Export ONLY `router_v1`, `<Module>Gateway`, `*DTO`, domain `BaseEvent` classes, and intentional auth/DI helpers in `app/<module>/__init__.py` (`__all__`). Other modules must import exclusively from `app.<module>`.
- **Routes & Routers (`routes/v1/`, `routers.py`):**
  - Keep routes thin: validate input via Pydantic, enforce auth/rate-limits/policies via `Depends`, delegate to service, and return resource schemas directly (`MyResponse` via `MyResponse.model_validate(...)`, `PaginatedResponse[MyResponse]`, `MessageResponse` on `202 Accepted`, or `None` with `204 No Content`; use `201 Created` when creating resources).
  - Aggregate versioned route routers into `router_v1` in `app/<module>/routers.py` (see `app/account/routers.py`).

## Architectural Boundary Contracts (`pyproject.toml`)

- **Core isolation:** `source_modules = ["app.core"]` covers all of `app/core/` automatically. Add `"app.<mod>"` to `forbidden_modules` in `"Core infrastructure must not import domain modules or composition root"` and to `source_modules` in `"Domain modules must not import composition root"`.
- **Facade enforcement (`forbidden`, NOT `independence`):** Add `"app.<mod>"` to `source_modules` of existing module facade contracts, and add a new facade `forbidden` contract with `allow_indirect_imports = true` listing `app.<mod>.*` internals in `forbidden_modules` (so cross-module callers can only import `app/<mod>/__init__.py`). Use `independence` only between modules with zero coupling (not even via public facades).
- **Central wiring isolation:** Include `"app.bootstrap.routers"` and `"app.main"` in facade `source_modules`, and keep `app.bootstrap.{models,listeners,tasks}` out of facade `source_modules` so module `models`, `listeners`, and `tasks` (when present) can be listed in `forbidden_modules` and stay private to the module.
- **Keep submodule lists synced & add `layers`:** Whenever you add or remove an internal file/subpackage (e.g., `policies/`, `exceptions.py`), update the module's `forbidden_modules` in `pyproject.toml` immediately, and define a `layers` contract (`containers = ["app.<mod>"]`, `layers = ["routes | (listeners)", "(tasks)", "services", "repositories", "models"]`) for every domain module.
- **No silent contract bypasses:** Never silence a broken `import-linter` contract by adding `ignore_imports` or weakening `forbidden_modules` without explicit user approval.

## End-to-End Wiring Checklist

1. Import every new model in `app/bootstrap/models.py` (automatically wires Alembic migrations and test DB `TRUNCATE` cleanup).
2. Generate & inspect migration: `docker compose exec web alembic revision --autogenerate -m "<msg>"`, then apply with `alembic upgrade head`.
3. Include `router_v1` in `app/bootstrap/routers.py` (`router_v1.include_router(..., prefix='/<module>')`).
4. If `listeners.py` exists, import it in `app/bootstrap/listeners.py`.
5. If `tasks.py` exists, import it in `app/bootstrap/tasks.py` (use `async_session()` + `build_*_service(session)` inside tasks).
6. Define module-local `enums.py` types (`<Mod>ErrorKey`, `<Mod>FileType`, `<Mod>JobType`), register any `UploadPolicy` via `register_upload_policy(...)`, configure `.sample.env` / `.test.env`, and add the module to `[tool.importlinter]` in `pyproject.toml`.
7. Add unit tests (`tests/<module>/unit/`) and integration tests (`tests/<module>/integration/`) plus factories, then run `ruff`, `ty`, `lint-imports`, and `pytest`.

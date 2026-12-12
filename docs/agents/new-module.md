# Guide: Creating a New Domain Module

Use `app/account/` as the live canonical example. Only create subfiles/directories your module actually needs.

## Canonical Module Layout

```text
app/<module>/
├── __init__.py                  # Public exports ONLY: router_v1, Gateway, DTOs, Events, shared DI deps
├── config.py                    # Optional module BaseConfig subclass
├── enums.py                     # Module StrEnum / IntEnum types
├── events.py                    # Public BaseEvent subclasses (dispatched by this module)
├── exceptions.py                # Module GeneralException subclasses (e.g., ActionNotAllowed)
├── gateway.py                   # <Module>GatewayInterface(ABC) + <Module>Gateway implementation
├── listeners.py                 # Optional @listener(...) handlers subscribed to other modules' events
├── routers.py                   # Aggregates versioned route files into router_v1
├── tasks.py                     # Optional @queued BaseTask workers/cron tasks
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
  - Expose opaque public IDs via `external_id: Mapped[UUID] = mapped_column(PG_UUID(as_uuid=True), unique=True, index=True, nullable=False, default=uuid4)` when internal sequential IDs shouldn't leak (see `app/core/jobs/models.py` and `app/core/files/models.py`).
- **Schemas (`schemas/`):**
  - Split cleanly: `*Base` (`ConfigDict(use_enum_values=True, from_attributes=True)`), `*CreateRequest` / `*UpdateRequest`, `*Response`, internal repository DTOs (`*Create` / `*Update`), cross-module `*DTO`, and optional `*ListQuery` (see `app/account/schemas/user.py`).
- **Repositories (`repositories/`):**
  - Subclass `BaseRepository[Model, CreateSchema, UpdateSchema]`. Define `search_fields: tuple[str, ...] = (...)` to enable `search` in `get_paginated_list`.
  - Use `Model.select_not_deleted()` instead of `select(Model)` in custom queries on `SoftDeleteMixin` models.
  - Keep repositories free of password hashing, authentication checks, and business decisions, and avoid calling `commit()` inside them; let services control transactions across repositories (and offload CPU-bound password hashing in services via async `hash_password`/`verify_password`).
- **Services (`services/`):**
  - Constructor-inject repositories and core interfaces (`EventsServiceInterface`, `MailServiceInterface`, `QueueServiceInterface`, etc.) — see `app/account/services/user.py`.
  - Never accept raw HTTP `Request` objects or raise raw `HTTPException`; raise `GeneralException` subclasses with `ErrorKey`.
  - Stage writes via synchronous `repo.create(...)` / `repo.update(...)` / `repo.save(...)`, finish with `await repo.commit()`, then dispatch domain events via `self._events.dispatch(...)`.
- **Policies (`policies/`):**
  - Place authorization/ownership checks in `app/<module>/policies/<resource>.py` taking `ActiveUser` (`ActiveUserDep` inside `app/account/`, plus loaded entity or ID when needed) and raising `ActionNotAllowed` (`app.account.exceptions`).
  - Attach to routes with `dependencies=[Depends(can_...)]` or await directly inside service methods.
- **Dependencies (`dependencies/`):**
  - `dependencies/repositories.py`: define `get_<entity>_repository(db: DBSessionDep)` and `<Entity>RepoDep = Annotated[..., Depends(...)]`.
  - `dependencies/services.py`: define internal `<Entity>ServiceDep` and a `# External` section exposing `<Module>Gateway = Annotated[<Module>GatewayInterface, Depends(get_gateway)]` (see `app/account/dependencies/services.py`).
- **Gateway & Public Surface (`gateway.py`, `__init__.py`):**
  - Define `<Module>GatewayInterface(ABC)` + `<Module>Gateway` in `gateway.py` (see `app/account/gateway.py`). Convert ORM models to `*DTO` (`DTO(**model.to_dict())` or `service.get_list(params, DTO)`).
  - Export ONLY `router_v1`, `<Module>Gateway`, `*DTO`, domain `BaseEvent` classes, and intentional auth/DI helpers in `app/<module>/__init__.py` (`__all__`). Other modules must import exclusively from `app.<module>`.
- **Routes & Routers (`routes/v1/`, `routers.py`):**
  - Keep routes thin: validate input via Pydantic, enforce auth/rate-limits/policies via `Depends`, delegate to service, return `Response[T]` or `PaginatedResponse[list[T]]`.
  - Aggregate versioned route routers into `router_v1` in `app/<module>/routers.py` (see `app/account/routers.py`).

## End-to-End Wiring Checklist

1. Import every new model in `app/core/models.py`.
2. Generate & inspect migration: `docker compose exec web alembic revision --autogenerate -m "<msg>"`, then apply with `alembic upgrade head`.
3. Add `await session.execute(delete(Model))` in FK-safe order to the `db` fixture in `tests/conftest.py`.
4. Include `router_v1` in `app/core/routers.py` (`router_v1.include_router(..., prefix='/<module>')`).
5. If `listeners.py` exists, import it in `app/core/listeners.py`.
6. If `tasks.py` exists, import it in `app/core/tasks.py` (use `async_session()` + `build_*_service(session)` inside tasks).
7. Register any new `FileType` + `UploadPolicy`, `JobType`, `ErrorKey` / `JobErrorKey`, and config keys (`.sample.env` / `.test.env`).
8. Add unit tests (`tests/<module>/unit/`) and integration tests (`tests/<module>/integration/`) plus factories, then run `ruff`, `ty`, and `pytest`.

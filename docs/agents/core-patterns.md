# Guide: Core Infrastructure Patterns

Reference for built-in capabilities under `app/core/`. Import DI aliases from `app.core.deps` unless noted otherwise.

## Database & `BaseRepository` (`app.core.db`)

- **Session injection:** Use `DBSessionDep` (`app.core.deps`) in FastAPI dependencies. In Taskiq tasks (outside FastAPI DI), open a session with `async with async_session() as session:` from `app.core.db.session`.
- **Sync vs async repository methods:**
  - **Synchronous (stage in session):** `create(schema)`, `update(model, schema)`, `save(model)`.
  - **Async (execute on DB):** `get(...)`, `first(...)`, `exists(...)`, `count(...)`, `get_list(...)`, `get_paginated_list(...)`, `delete(...)`, `delete_all(...)`, `refresh(...)`, `flush()`, `commit()`.
- **`exclude_unset=True` & DB exceptions:** `BaseRepository.create()` and `update()` dump schemas via `model_dump(exclude_unset=True)` (omitted fields keep defaults/existing values; explicit `None` clears nullable columns natively). `commit()` raises `DatabaseIntegrityException` on `IntegrityError` and `DatabaseException` on other `SQLAlchemyError`s (both preserve `__cause__`).
- **Eager loading & pagination:** Pass typed SQLAlchemy loader options (`options=[selectinload(Model.rel)]`) to `get_paginated_list(params=...)` (or call standalone `paginate(db, query, params, order_by=..., options=..., unique=...)` from `app.core.db` for custom queries) to return `PaginatedResult[Model]`, and convert at the gateway boundary with `.to_schema(MyDTO)` (`PaginatedResult[MyDTO]`). Avoid `joinedload` on paginated 1-to-many collections (`selectinload` is preferred; pass `unique=True` if `joinedload` is used on `get`/`first`/`get_list`). Set `search_fields = ('col1', 'col2')` on the repository subclass to enable `params.search`.

## List Endpoints (`app.core.api.ListQuery`)

1. Subclass `ListQuery` (`app.core.api`), declare `_sortable_fields = frozenset({...})` and typed optional filter fields (`app/modules/account/schemas/user.py`).
2. Inject `query: Annotated[MyListQuery, Query()]` on the route and pass `query.to_list_params()` to the service.
3. Return `PaginatedResponse[MyResponse](items=[MyResponse.model_validate(item) for item in result.items], pagination=result.pagination)` directly (see `app/modules/account/routes/v1/users.py`).

## Health Probes, Rate Limiting & Caching

- **Health & readiness probes:** Root-mounted `health_router` (`app/core/health.py`) exposes unauthenticated, non-rate-limited `GET /health` (liveness, no external I/O) and `GET /ready` (concurrent PostgreSQL + Redis ping checks with 2s timeouts, returning `200`/`503`, `Cache-Control: no-store`, and no raw exception details in responses). `LoggingMiddleware` skips success (`< 400`) access logs for `/health` and `/ready` while preserving `X-Request-ID` and logging `503`/error probes. Because `/ready` is unauthenticated/unthrottled and hits PostgreSQL and Redis directly, production reverse proxies/ingress must restrict `/ready` (and optionally `/health`) to internal/cluster networks.
- **Rate limiter:** Attach `Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.<TIER>))` (presets: `STRICT` 5/60s, `AUTH` 10/60s, `WRITE` 30/60s, `READ` 60/60s) or custom `ConfigurableRateLimiter(times=..., seconds=...)` to a router or route (`app.core.api`). Controlled by `RATE_LIMITER_ENABLED` (disabled in `.test.env`). Keys on `request.client.host`, HTTP method, and matched route template (ignoring raw `X-Forwarded-For`), so deployments behind a reverse proxy must configure `FORWARDED_ALLOW_IPS` for Uvicorn.
- **Caching:** Inject `CacheServiceDep` (`get(key, default=None, model=...)`, `set(key, value, ttl=...)`, `get_or_set(key, ttl=..., factory=..., model=...)`, `delete(key)`, `delete_by_prefix(prefix)`, `exists(key)`) into services/routes, or call `get_cache_service()` from `app.core.services.cache` in Taskiq workers/scripts. Controlled by `CACHE_ENABLED` (disabled in `.test.env`) and `CACHE_KEY_PREFIX`.

## Exceptions & Error Keys (`app.core.api`)

- Raise `GeneralException` subclasses handled by `app/core/exception_handlers.py`:
  - `InvalidInput` (default `400`), `NotFoundException` (`404`), `NotAuthorizedException` (`401`), `ConflictException` (`409`), `RateLimitExceededException` (`429`), or `ActionNotAllowed` (`403`).
- Pass a module-owned `StrEnum` (e.g., `AccountErrorKey`, `FileErrorKey`, `JobErrorKey`) or core `ErrorKey` (`app/core/api/error_keys.py`) plus optional `error_params`, `headers`, and `title`. Never raise raw `fastapi.HTTPException`.
- All error handlers serialize RFC 9457 `ProblemDetail` (`Content-Type: application/problem+json` / `PROBLEM_MEDIA_TYPE`) with `type` (`urn:problem:<error_key>` or `about:blank`), `title`, `status`, `detail`, `instance`, and sanitized `errors` (`ValidationErrorDetail` without raw `input`). `configure_problem_openapi(app)` updates OpenAPI `422` schemas to `ProblemDetail`; use `responses=problem_responses(401, 404)` on routes/routers to document additional error statuses cleanly.

## Domain Events & Listeners

- **Define event:** Subclass immutable `BaseEvent` (`app.core.services.events`, `frozen=True`, auto `event_id: UUID` & UTC `occurred_at: datetime`) with `__event_name__: ClassVar[str] = '<domain>_<event>'` without whitespace (see `app/modules/account/events.py`).
- **Dispatch:** Inject `EventsServiceDep` (or call `get_events_service()` from `app.core.services.events` in workers/scripts) and call `await events_service.dispatch(MyEvent(...))` right after `await repo.commit()`. Works identically across HTTP, Taskiq workers, tests, and standalone scripts (scripts expecting listeners to run must import `app.bootstrap.listeners` explicitly).
- **Listen:** Decorate typed `async def` handlers in `app/modules/<mod>/listeners.py` with `@listener(MyEvent)` receiving `event: MyEvent` directly (`app.core.services.events`). `dispatch()` executes listeners inline and sequentially before the HTTP response returns (logging `event_listener_failed` with per-listener isolation outside `testing`, raising in `testing`, and never swallowing `asyncio.CancelledError`) — keep listeners fast and delegate slow/external/retriable work to Taskiq (`await my_task.kiq(...)`). Listeners run outside FastAPI DI (if DB access is needed, open a short-lived `async_session()` + `build_*_service(session)`). Import the module's `listeners` in `app/bootstrap/listeners.py` (loaded by `app/main.py` and `queue_worker` via `app.bootstrap.tasks app.bootstrap.listeners`).

## Queue Tasks & Cron Scheduling

- **Broker & isolation:** Non-testing environments use `RedisStreamBroker` (`consumer_id='0'`, `xread_count=1`, `idle_timeout=300_000`, `maxlen=10_000`; at-least-once delivery — tasks should be idempotent) with a `JSONSerializer`-backed `RedisAsyncResultBackend` (`result_ex_time=3600`); `testing` uses `InMemoryBroker`.
- **Define task:** Decorate a plain typed `async def` function in `app/modules/<mod>/tasks.py` with `@broker.task(task_name='<mod>.<action>')` (`from app.core.queue import broker`). For cron schedules, pass `schedule=[{'cron': '0 3 * * *'}]` (see `app/modules/files/tasks.py`).
- **Register & enqueue:** Import the module's `tasks` in `app/bootstrap/tasks.py`. Enqueue natively with `await my_task.kiq(...)` (preserving static typing, `parse_params`, and `.kicker().with_labels(...)`).
- **Layering & triggering:** `routes | listeners -> tasks -> services` (enforced by `import-linter`): `routes` and `listeners` are independent top-level entrypoints above `tasks`, which sits above `services`. `tasks` must never import `routes` or `listeners`, and `services` must never import `tasks.py`. Trigger tasks via (1) `routes` (e.g., `job_service.start_job(..., enqueue=...)`), (2) `listeners.py` reacting to a post-commit `BaseEvent`, or (3) Dependency Inversion (define shared `enqueue` `Protocol`s once in `base_service.py`/`ports.py` — or group multiple module tasks into a `<Module>TaskDispatcher` `Protocol` as a module grows — and wire at the method boundary or composition root; avoid importing `tasks` inside `deps.py` if `tasks.py` imports `build_*_service` from `deps.py`).
- **Lifecycle & worker DI rule:** FastAPI `lifespan` registers `close_queue()` before `init_queue()` (`app.core.queue`) and `engine.dispose()` outside `testing`, while Taskiq `WORKER_SHUTDOWN` logs and continues past individual cleanup failures (cache, storage, `engine.dispose()`) so broker/result-backend pools still disconnect. Taskiq workers cannot use FastAPI `Depends` — construct sessions with `async_session()` and services with `build_*_service(session)`.

## Persistent Background Jobs (`app.modules.jobs`)

- Define job type IDs in your module's `enums.py` (`IntEnum` / `int`). `JobErrorKey` lives in `app.modules.jobs` (`app/modules/jobs/enums.py`).
- Start a tracked job from an endpoint via `JobServiceDep` (imported from `app.modules.jobs`), or from a listener/worker via `async with async_session() as session: job_service = build_job_service(session)`: `await job_service.start_job(user_id=user.id, type_id=MyJobType.MY_JOB, enqueue=lambda job_id: my_task.kiq(job_id=job_id, ...), meta={...})`. This persists a `PENDING` row in `jobs_tasks`, passes `job.id` to `enqueue`, and marks `FAILED` with `JobErrorKey.ENQUEUE_FAILED` if enqueueing fails.
- Inside the worker task, import `build_job_service(session)` from `app.modules.jobs` and call `mark_running(job_id, meta_patch=...)`, `update_progress(job_id, meta_patch=...)`, `mark_completed(...)`, `mark_failed(job_id, error=..., error_key=..., error_params=...)`, or `mark_cancelled(...)`.
- Polling endpoint `GET /api/v1/jobs/{external_id}` (`app/modules/jobs/routes.py`) uses `ActiveUser` (`app.modules.account`) and stores `jobs_tasks.user_id` as an opaque integer without a cross-module FK or ORM relationship.

## Direct-to-Storage Uploads (`app.modules.files`)

- Define file type IDs in your module's `enums.py` (`IntEnum` / `int`). `FileErrorKey` lives in `app.modules.files` (`app/modules/files/enums.py`).
- Define an `UploadPolicy` (`app.modules.files`: `upload_type`, `file_type`, `bucket_attr`, `key_prefix`, `allowed_extensions`, `allowed_content_types`, `extension_content_types`, `max_size_bytes`, `ttl`, optional async `pre_sign_guard` receiving `UserDTO`) and register it at module startup via `register_upload_policy(...)` (conflicting `upload_type` or `file_type` registrations fail fast with `ValueError`).
- Presigned upload endpoints `POST /api/v1/storage/upload-url` and `POST /api/v1/storage/files/{external_id}/finish` (`app/modules/files/routes.py`) use `ActiveUser` (`app.modules.account`) and store `files_storage_files.user_id` as an opaque integer without a cross-module FK or ORM relationship. Import `FileServiceDep` / `build_file_service(session)` from `app.modules.files` for `create_download_url`, `get_content`, and `delete`. `cleanup_expired_files` (`app/modules/files/tasks.py`) purges expired/stale files daily.

## Mail, Storage, Logging & Config

- **Mail:** Subclass `BaseTemplate` (`app.core.services.mail`) implementing `_get_dir()` and `_get_name()` (`app/modules/account/emails/templates.py`); inject `MailServiceDep` and call `await mail_service.send(template=..., email_data=EmailData(...))` or `.queue(...)`. `EnqueueEmailFn` lives in `app/core/services/mail/base_service.py`; `AioSmtpLibMailService` owns message building and SMTP delivery without importing `tasks.py`; `app/core/services/mail/service.py` injects `send_email_task.kiq` at initialization, while `send_email_task` delegates down to `AioSmtpLibMailService.send_raw(...)`.
- **Storage:** Inject `StorageServiceDep` (or call `get_storage_service()` in workers) for raw S3 calls (`S3_ENDPOINT_URL` for internal calls, `S3_PUBLIC_ENDPOINT_URL` for presigned client URLs). It is a pooled singleton closed on app/worker shutdown — never instantiate `S3StorageService` or open `session.client(...)` per call.
- **Logging:** Import `logger` from `app.core.deps`; use `await logger.a_info(...)`, `await logger.a_exception(...)` in async paths.
- **Config:** Inherit `BaseConfig` (`app.core.configs`), put secret field names in `_default_secrets`, and keep `.sample.env` and `.test.env` in sync.

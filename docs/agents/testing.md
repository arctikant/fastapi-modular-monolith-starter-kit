# Guide: Testing & Factories

Keep tests solid, but lean — focus on critical invariants, permissions, edge cases, and error paths rather than repetitive boilerplate.

## Directory Structure

Mirror `app/` under `tests/`:

- `tests/conftest.py` — session `db_engine`, per-test `db` cleanup, `faker`, and `LifespanManager`-wrapped `AsyncClient` `client` fixture.
- `tests/utils.py` — `login_user(client, user)` helper returning auth token dict.
- `tests/factories/` — shared `AsyncSQLAlchemyModelFactory` base and cross-module factories (`user.py`, `job.py`, `file.py`).
- `tests/modules/<module>/factories/` — module-internal factories (e.g., `tests/modules/account/factories/token.py`).
- `tests/modules/<module>/unit/` (or `tests/modules/<module>/unit/{repositories,services}/`) — repository & service unit tests.
- `tests/modules/<module>/integration/routes/v1/` — HTTP endpoint integration tests.

## Environment & DB Lifecycle

- `pyproject.toml` configures `asyncio_mode = "auto"` (no `@pytest.mark.asyncio` needed) and loads `.test.env` (`ENVIRONMENT=testing`, `RATE_LIMITER_ENABLED=False`).
- `db_engine` (session scope) creates all `BaseModel.metadata` tables once and drops them at session end.
- The `db` fixture rolls back the test session and runs `TRUNCATE TABLE ... RESTART IDENTITY CASCADE` across `BaseModel.metadata.tables` after each test. Importing a model in `app/bootstrap/models.py` automatically includes it in test cleanup — no manual teardown list is needed.

## Async Factories

- Subclass `AsyncSQLAlchemyModelFactory` (`tests/factories/async_alchemy_factory.py`) — `pyproject.toml` ignores `ty` `incompatible-attribute-override` inside `tests/**/factories/**`.
- Bind the session in every test class with an `autouse` fixture:

```python
@pytest.fixture(autouse=True)
def init_factories(self, db: AsyncSession) -> None:
    MyFactory._meta.sqlalchemy_session = db
```

- Create records with `await MyFactory.create(...)` or `await MyFactory.create_batch_async(n, ...)`.

## Unit Test Conventions (Refer to `tests/modules/account/unit/`)

- **Repositories (`test_user.py`):** Instantiate `MyRepository(db=db, model=MyModel)` in a fixture. Remember `repo.create(...)` / `repo.update(...)` are synchronous; always `await repo.commit()` before asserting persisted DB state via `db.get(...)` or SQLAlchemy `select(...)`. Expect `DatabaseIntegrityException` (subclass of `DatabaseException`) on constraint violations.
- **Services (`test_user.py`):** Construct the service with real repositories (`get_*_repository(db)`) and `Mock` / `AsyncMock` / `MagicMock` for infrastructure ports (`events`, `mail`, `storage`). Assert raised domain exceptions AND exact `exc.value.error_key == <Module>ErrorKey.<...>.value` (or `ErrorKey.<...>.value` for core errors).

## Integration Test Conventions (Refer to `tests/modules/account/integration/routes/v1/test_users.py`)

- Use `client: AsyncClient`, create actors via factories, and authenticate via `tokens = await login_user(client=client, user=user)` (`headers={'Authorization': f"Bearer {tokens['access_token']}"}`).
- Assert HTTP status code (`fastapi.status`). On error paths, assert `response.headers['content-type'] == PROBLEM_MEDIA_TYPE` (`'application/problem+json'`), validate `problem = ProblemDetail.model_validate(body, extra='forbid')`, and assert `problem.error_key == <Module>ErrorKey.<...>.value` (or `ErrorKey.<...>.value`) and `problem.type == f'urn:problem:{problem.error_key}'`. On success paths, validate direct Pydantic response schemas (`parsed = MyResponse.model_validate(body, extra='forbid')`, `PaginatedResponse[MyResponse].model_validate(body, extra='forbid')`, or `MessageResponse.model_validate(body, extra='forbid')`), asserting `response.content == b''` for `204 No Content` endpoints and explicitly asserting excluded sensitive fields are absent when relevant.

## Running Tests & Coverage

```bash
# Full suite
docker compose exec web pytest

# Specific file or test name
docker compose exec web pytest tests/modules/account/unit/services/test_user.py -k test_update

# Coverage report
docker compose exec web coverage run -m pytest && docker compose exec web coverage report
```

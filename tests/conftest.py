from collections.abc import AsyncGenerator

import pytest
from asgi_lifespan import LifespanManager
from faker import Faker
from httpx import ASGITransport, AsyncClient
from sqlalchemy import text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession

from app.bootstrap.models import BaseModel
from app.core.configs import app_config
from app.core.db.session import async_session, engine
from app.main import app


@pytest.fixture(scope='session')
async def db_engine() -> AsyncGenerator[AsyncEngine, None]:
    assert app_config.ENVIRONMENT == 'testing'

    async with engine.begin() as conn:
        await conn.run_sync(BaseModel.metadata.drop_all)
        await conn.run_sync(BaseModel.metadata.create_all)

    try:
        yield engine
    finally:
        async with engine.begin() as conn:
            await conn.run_sync(BaseModel.metadata.drop_all)
        await engine.dispose()


@pytest.fixture
async def db(db_engine: AsyncEngine) -> AsyncGenerator[AsyncSession, None]:
    try:
        async with async_session() as session:
            try:
                yield session
            finally:
                await session.rollback()
    finally:
        tables = sorted(BaseModel.metadata.tables.values(), key=lambda t: t.fullname)
        if tables:
            preparer = db_engine.dialect.identifier_preparer
            table_names = ', '.join(preparer.format_table(table) for table in tables)
            async with db_engine.begin() as conn:
                await conn.execute(text("SET LOCAL lock_timeout = '5s'"))
                await conn.execute(text(f'TRUNCATE TABLE {table_names} RESTART IDENTITY CASCADE'))


@pytest.fixture(scope='session')
def faker() -> Faker:
    return Faker()


@pytest.fixture
async def client(db: AsyncSession) -> AsyncGenerator[AsyncClient, None]:  # noqa: ARG001
    async with (
        LifespanManager(app) as manager,
        AsyncClient(transport=ASGITransport(app=manager.app), base_url=app_config.app_url) as client,
    ):
        yield client

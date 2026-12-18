import asyncio
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from asgi_lifespan import LifespanManager
from fastapi import FastAPI
from fastapi import status as http_status
from httpx import ASGITransport, AsyncClient
from redis.asyncio import Redis as AsyncRedis

from app.core import health as health_module
from app.core.health import HealthResponse, ReadinessResponse, health_router
from app.main import app


def _make_probe_app(redis_client: Any = None) -> FastAPI:
    probe_app = FastAPI()
    probe_app.include_router(health_router)
    if redis_client is not None:
        probe_app.state.redis = redis_client
    return probe_app


def _make_mock_engine(*, error: Exception | None = None, delay: float = 0.0) -> MagicMock:
    mock_conn = AsyncMock()
    mock_conn.execute = AsyncMock(return_value=None)

    async def enter() -> AsyncMock:
        if delay > 0:
            await asyncio.sleep(delay)
        if error is not None:
            raise error
        return mock_conn

    connect_cm = MagicMock()
    connect_cm.__aenter__ = AsyncMock(side_effect=enter)
    connect_cm.__aexit__ = AsyncMock(return_value=None)

    mock_engine = MagicMock()
    mock_engine.connect.return_value = connect_cm
    return mock_engine


def _make_mock_redis(*, ping_result: bool = True, error: Exception | None = None) -> MagicMock:
    mock_redis = MagicMock(spec=AsyncRedis)
    if error is not None:
        mock_redis.ping = AsyncMock(side_effect=error)
    else:
        mock_redis.ping = AsyncMock(return_value=ping_result)
    return mock_redis


class TestHealthRoutes:
    async def test_health_returns_200_without_external_checks(self) -> None:
        probe_app = _make_probe_app()

        async with AsyncClient(transport=ASGITransport(app=probe_app), base_url='http://test') as client:
            response = await client.get('/health')

        assert response.status_code == http_status.HTTP_200_OK
        assert response.headers['cache-control'] == 'no-store'
        parsed = HealthResponse.model_validate(response.json(), extra='forbid')
        assert parsed.status == 'ok'

    async def test_ready_returns_200_when_db_and_redis_are_healthy(self) -> None:
        mock_engine = _make_mock_engine()
        mock_redis = _make_mock_redis(ping_result=True)
        probe_app = _make_probe_app(redis_client=mock_redis)

        with patch.object(health_module, 'engine', mock_engine):
            async with AsyncClient(transport=ASGITransport(app=probe_app), base_url='http://test') as client:
                response = await client.get('/ready')

        assert response.status_code == http_status.HTTP_200_OK
        assert response.headers['cache-control'] == 'no-store'
        parsed = ReadinessResponse.model_validate(response.json(), extra='forbid')
        assert parsed.status == 'ok'
        assert parsed.checks == {'database': 'ok', 'redis': 'ok'}
        mock_engine.connect.assert_called_once()
        mock_redis.ping.assert_awaited_once()

    async def test_ready_returns_503_when_database_fails_without_leaking_error(self) -> None:
        secret_error = 'postgresql://user:supersecret@db:5432/app connection refused'
        mock_engine = _make_mock_engine(error=RuntimeError(secret_error))
        mock_redis = _make_mock_redis(ping_result=True)
        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()
        probe_app = _make_probe_app(redis_client=mock_redis)

        with (
            patch.object(health_module, 'engine', mock_engine),
            patch.object(health_module, 'get_log_service', return_value=mock_logger),
        ):
            async with AsyncClient(transport=ASGITransport(app=probe_app), base_url='http://test') as client:
                response = await client.get('/ready')

        assert response.status_code == http_status.HTTP_503_SERVICE_UNAVAILABLE
        assert response.headers['cache-control'] == 'no-store'
        assert 'supersecret' not in response.text
        parsed = ReadinessResponse.model_validate(response.json(), extra='forbid')
        assert parsed.status == 'error'
        assert parsed.checks == {'database': 'error', 'redis': 'ok'}
        mock_logger.a_warning.assert_awaited_once_with(
            'readiness_check_failed',
            dependency='database',
            error_type='RuntimeError',
            error=secret_error,
        )

    @pytest.mark.parametrize(
        ('redis_case', 'expected_error'),
        [
            ('missing', 'Redis client is not initialized'),
            ('false_ping', 'Unexpected ping response'),
            ('exception', 'redis://:secret@redis:6379/0 timed out'),
        ],
    )
    async def test_ready_returns_503_when_redis_is_unavailable(
        self,
        redis_case: str,
        expected_error: str,
    ) -> None:
        mock_engine = _make_mock_engine()
        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()

        if redis_case == 'missing':
            redis_client = None
        elif redis_case == 'false_ping':
            redis_client = _make_mock_redis(ping_result=False)
        else:
            redis_client = _make_mock_redis(error=RuntimeError(expected_error))

        probe_app = _make_probe_app(redis_client=redis_client)

        with (
            patch.object(health_module, 'engine', mock_engine),
            patch.object(health_module, 'get_log_service', return_value=mock_logger),
        ):
            async with AsyncClient(transport=ASGITransport(app=probe_app), base_url='http://test') as client:
                response = await client.get('/ready')

        assert response.status_code == http_status.HTTP_503_SERVICE_UNAVAILABLE
        assert response.headers['cache-control'] == 'no-store'
        assert expected_error not in response.text
        parsed = ReadinessResponse.model_validate(response.json(), extra='forbid')
        assert parsed.status == 'error'
        assert parsed.checks == {'database': 'ok', 'redis': 'error'}
        expected_log_kwargs: dict[str, str] = {
            'dependency': 'redis',
            'error': expected_error,
        }
        if redis_case == 'exception':
            expected_log_kwargs['error_type'] = 'RuntimeError'
        mock_logger.a_warning.assert_awaited_once_with('readiness_check_failed', **expected_log_kwargs)

    async def test_ready_returns_503_on_timeout_and_concurrent_failures(self) -> None:
        mock_engine = _make_mock_engine(delay=0.2)
        mock_redis = _make_mock_redis(error=RuntimeError('redis down'))
        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()
        probe_app = _make_probe_app(redis_client=mock_redis)

        with (
            patch.object(health_module, 'READINESS_CHECK_TIMEOUT_SECONDS', 0.01),
            patch.object(health_module, 'engine', mock_engine),
            patch.object(health_module, 'get_log_service', return_value=mock_logger),
        ):
            async with AsyncClient(transport=ASGITransport(app=probe_app), base_url='http://test') as client:
                response = await client.get('/ready')

        assert response.status_code == http_status.HTTP_503_SERVICE_UNAVAILABLE
        parsed = ReadinessResponse.model_validate(response.json(), extra='forbid')
        assert parsed.status == 'error'
        assert parsed.checks == {'database': 'error', 'redis': 'error'}
        assert mock_logger.a_warning.await_count == 2
        logged_by_dependency = {
            call.kwargs['dependency']: call.kwargs for call in mock_logger.a_warning.await_args_list
        }
        assert set(logged_by_dependency) == {'database', 'redis'}
        assert logged_by_dependency['database']['error_type'] == 'TimeoutError'
        assert logged_by_dependency['database']['error'] == 'TimeoutError'
        assert logged_by_dependency['redis']['error_type'] == 'RuntimeError'
        assert logged_by_dependency['redis']['error'] == 'redis down'

    async def test_app_lifespan_binds_and_clears_redis_state_and_serves_health(self) -> None:
        async with LifespanManager(app) as manager:
            assert isinstance(app.state.redis, AsyncRedis)
            async with AsyncClient(transport=ASGITransport(app=manager.app), base_url='http://test') as client:
                response = await client.get('/health')
            assert response.status_code == http_status.HTTP_200_OK
            assert HealthResponse.model_validate(response.json(), extra='forbid').status == 'ok'

        assert app.state.redis is None

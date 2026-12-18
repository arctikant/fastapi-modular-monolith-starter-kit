import asyncio
import inspect
from typing import Literal

from fastapi import APIRouter, Request, Response
from fastapi import status as http_status
from pydantic import BaseModel
from redis.asyncio import Redis as AsyncRedis
from sqlalchemy import select

from app.core.db.session import engine
from app.core.services.log import get_log_service

READINESS_CHECK_TIMEOUT_SECONDS = 2.0

type CheckStatus = Literal['ok', 'error']


class HealthResponse(BaseModel):
    """Liveness probe response confirming the ASGI process is responsive."""

    status: Literal['ok'] = 'ok'


class ReadinessResponse(BaseModel):
    """Readiness probe response reporting aggregate and per-dependency status."""

    status: CheckStatus
    checks: dict[str, CheckStatus]


async def _check_database() -> bool:
    try:
        async with asyncio.timeout(READINESS_CHECK_TIMEOUT_SECONDS):
            async with engine.connect() as conn:
                await conn.execute(select(1))
        return True
    except Exception as exc:
        await get_log_service().a_warning(
            'readiness_check_failed',
            dependency='database',
            error_type=type(exc).__name__,
            error=str(exc) or type(exc).__name__,
        )
        return False


async def _check_redis(redis_client: AsyncRedis | None) -> bool:
    if redis_client is None:
        await get_log_service().a_warning(
            'readiness_check_failed',
            dependency='redis',
            error='Redis client is not initialized',
        )
        return False

    try:
        async with asyncio.timeout(READINESS_CHECK_TIMEOUT_SECONDS):
            result = redis_client.ping()
            pong = await result if inspect.isawaitable(result) else result
        if not pong:
            await get_log_service().a_warning(
                'readiness_check_failed',
                dependency='redis',
                error='Unexpected ping response',
            )
            return False
        return True
    except Exception as exc:
        await get_log_service().a_warning(
            'readiness_check_failed',
            dependency='redis',
            error_type=type(exc).__name__,
            error=str(exc) or type(exc).__name__,
        )
        return False


health_router = APIRouter(tags=['health'])


@health_router.get('/health')
async def health(response: Response) -> HealthResponse:
    """Liveness probe: returns 200 without querying external dependencies."""
    response.headers['Cache-Control'] = 'no-store'
    return HealthResponse()


@health_router.get(
    '/ready',
    responses={
        http_status.HTTP_503_SERVICE_UNAVAILABLE: {'model': ReadinessResponse, 'description': 'Service Unavailable'}
    },
)
async def ready(request: Request, response: Response) -> ReadinessResponse:
    """Readiness probe: checks PostgreSQL and Redis connectivity concurrently."""
    redis_client: AsyncRedis | None = getattr(request.app.state, 'redis', None)
    db_ok, redis_ok = await asyncio.gather(_check_database(), _check_redis(redis_client))
    all_ok = db_ok and redis_ok

    response.headers['Cache-Control'] = 'no-store'
    if not all_ok:
        response.status_code = http_status.HTTP_503_SERVICE_UNAVAILABLE

    return ReadinessResponse(
        status='ok' if all_ok else 'error',
        checks={
            'database': 'ok' if db_ok else 'error',
            'redis': 'ok' if redis_ok else 'error',
        },
    )

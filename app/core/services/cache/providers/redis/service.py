import asyncio
from typing import Any

import redis.asyncio as redis
from pydantic import BaseModel, ValidationError
from pydantic_core import from_json, to_json
from redis.asyncio import Redis as AsyncRedis
from redis.exceptions import RedisError

from app.core.configs import app_config
from app.core.services.cache.base_service import CacheServiceInterface
from app.core.services.log import get_log_service

_SCAN_BATCH_SIZE = 200


def _escape_glob(prefix: str) -> str:
    for ch in ('\\', '*', '?', '[', ']'):
        prefix = prefix.replace(ch, f'\\{ch}')
    return prefix


class RedisCacheService(CacheServiceInterface):
    """Redis-backed cache service using ``redis.asyncio`` and JSON serialization.

    Supports binding an application-managed Redis client via ``init()`` (not closed on ``close()``)
    or lazily creating an event-loop-scoped client for workers and standalone scripts.
    """

    def __init__(
        self,
        redis_client: AsyncRedis | None = None,
        *,
        redis_url: str | None = None,
        key_prefix: str | None = None,
        socket_timeout: float | None = None,
        enabled: bool | None = None,
    ) -> None:
        self._external_client: AsyncRedis | None = redis_client
        self._owned_client: AsyncRedis | None = None
        self._owned_loop: asyncio.AbstractEventLoop | None = None
        self._redis_url = redis_url
        self._key_prefix = key_prefix
        self._socket_timeout = socket_timeout
        self._enabled = enabled

    def init(self, redis_client: AsyncRedis) -> None:
        """Bind a caller-managed async Redis client (not closed by ``close()``)."""
        self._external_client = redis_client

    async def close(self) -> None:
        """Unbind an external client or close any lazily created internal Redis client."""
        self._external_client = None
        owned = self._owned_client
        owned_loop = self._owned_loop
        self._owned_client = None
        self._owned_loop = None
        if owned is not None and owned_loop is asyncio.get_running_loop():
            await owned.aclose()

    def _is_enabled(self) -> bool:
        return self._enabled if self._enabled is not None else app_config.CACHE_ENABLED

    def _format_key(self, key: str) -> str:
        raw_prefix = self._key_prefix if self._key_prefix is not None else app_config.CACHE_KEY_PREFIX
        prefix = raw_prefix.rstrip(':')
        return f'{prefix}:{key}' if prefix else key

    def _get_client(self) -> AsyncRedis:
        if self._external_client is not None:
            return self._external_client

        loop = asyncio.get_running_loop()
        if self._owned_client is None or self._owned_loop is not loop:
            timeout = self._socket_timeout if self._socket_timeout is not None else app_config.REDIS_SOCKET_TIMEOUT
            url = self._redis_url if self._redis_url is not None else str(app_config.REDIS_URL)
            self._owned_client = redis.from_url(
                url,
                socket_connect_timeout=timeout,
                socket_timeout=timeout,
            )
            self._owned_loop = loop

        return self._owned_client

    async def _log_failure(self, operation: str, exc: Exception, **context: Any) -> None:
        await get_log_service().a_warning(
            'cache_operation_failed',
            operation=operation,
            error=str(exc),
            **context,
        )

    async def get(self, key: str, default: Any = None, *, model: type[BaseModel] | None = None) -> Any:
        if not self._is_enabled():
            return default

        try:
            raw = await self._get_client().get(self._format_key(key))
        except (RedisError, OSError) as exc:
            await self._log_failure('get', exc, key=key)
            return default

        if raw is None:
            return default

        try:
            return model.model_validate_json(raw) if model is not None else from_json(raw)
        except ValidationError as exc:
            await get_log_service().a_warning(
                'cache_deserialization_failed',
                key=key,
                error=type(exc).__name__,
                errors=exc.errors(include_input=False, include_url=False),
            )
            return default
        except ValueError as exc:
            await get_log_service().a_warning(
                'cache_deserialization_failed',
                key=key,
                error=str(exc),
            )
            return default

    async def set(self, key: str, value: Any, ttl: int | None = None) -> None:
        if ttl is not None and ttl <= 0:
            raise ValueError('ttl must be a positive integer')

        if not self._is_enabled():
            return

        payload = to_json(value)
        try:
            await self._get_client().set(self._format_key(key), payload, ex=ttl)
        except (RedisError, OSError) as exc:
            await self._log_failure('set', exc, key=key)

    async def delete(self, key: str) -> None:
        if not self._is_enabled():
            return

        try:
            await self._get_client().unlink(self._format_key(key))
        except (RedisError, OSError) as exc:
            await self._log_failure('delete', exc, key=key)

    async def delete_by_prefix(self, prefix: str) -> int:
        if not prefix:
            raise ValueError('prefix must be a non-empty string')

        if not self._is_enabled():
            return 0

        pattern = f'{_escape_glob(self._format_key(prefix))}*'
        deleted = 0
        batch: list[Any] = []
        try:
            client = self._get_client()
            async for key in client.scan_iter(match=pattern, count=_SCAN_BATCH_SIZE):
                batch.append(key)
                if len(batch) >= _SCAN_BATCH_SIZE:
                    deleted += int(await client.unlink(*batch))
                    batch.clear()
            if batch:
                deleted += int(await client.unlink(*batch))
        except (RedisError, OSError) as exc:
            await self._log_failure('delete_by_prefix', exc, prefix=prefix)
            return deleted

        return deleted

    async def exists(self, key: str) -> bool:
        if not self._is_enabled():
            return False

        try:
            return bool(await self._get_client().exists(self._format_key(key)))
        except (RedisError, OSError) as exc:
            await self._log_failure('exists', exc, key=key)
            return False

from collections.abc import Callable
from dataclasses import dataclass
from enum import Enum
from typing import Self

from fastapi_limiter.depends import RateLimiter
from pyrate_limiter import (
    AbstractBucket,
    BucketFactory,
    Duration,
    Limiter,
    Rate,
    RateItem,
    RedisStateStore,
    StateBucket,
    WallClock,
)
from redis.asyncio import Redis as AsyncRedis
from starlette.requests import Request
from starlette.responses import Response

from app.core.api.exceptions import RateLimitExceededException
from app.core.configs import app_config


async def default_rate_limit_callback(_request: Request, _response: Response) -> None:
    """Default rate limit callback raising a structured RateLimitExceededException."""
    raise RateLimitExceededException()


def _resolve_route_path(request: Request) -> str:
    # FastAPI's include_router stores the full prefixed route template on effective_route_context.path,
    # whereas scope['route'].path only holds the sub-router relative path.
    fastapi_scope = request.scope.get('fastapi')
    if isinstance(fastapi_scope, dict):
        effective_ctx = fastapi_scope.get('effective_route_context')
        effective_path = getattr(effective_ctx, 'path', None)
        if effective_path:
            return str(effective_path)

    route = request.scope.get('route')
    route_path = getattr(route, 'path', None)
    if route_path:
        return str(route_path)

    return str(request.scope.get('path', ''))


async def client_ip_identifier(request: Request) -> str:
    """Rate-limit key built from the peer IP (resolved by trusted proxy config), HTTP method, and route template."""
    ip = request.client.host if request.client else 'unknown'
    path = _resolve_route_path(request)
    return f'{ip}:{request.method}:{path}'


@dataclass(frozen=True, slots=True)
class RateLimitRule:
    """Rate-limit window configuration expressed in request count and duration units."""

    times: int
    milliseconds: int = 0
    seconds: int = 0
    minutes: int = 0
    hours: int = 0


class RateLimitPreset(Enum):
    """Standard API rate-limit tiers shared across routers and routes."""

    STRICT = RateLimitRule(times=5, seconds=60)
    AUTH = RateLimitRule(times=10, seconds=60)
    WRITE = RateLimitRule(times=30, seconds=60)
    READ = RateLimitRule(times=60, seconds=60)


class RedisBucketFactory(BucketFactory):
    """Bucket factory that creates Redis-backed state buckets per rate-limit key."""

    def __init__(self, rates: list[Rate], redis_client_getter: Callable[[], AsyncRedis | None]) -> None:
        self._rates = rates
        self._redis_client_getter = redis_client_getter
        self._clock = WallClock()

    def wrap_item(self, name: str, weight: int = 1) -> RateItem:
        return RateItem(name, self._clock.now(), weight=weight)

    def get(self, item: RateItem) -> AbstractBucket:
        redis_client = self._redis_client_getter()
        if redis_client is None:
            raise RuntimeError('Rate limiter Redis client is not initialized.')

        return StateBucket(
            rates=self._rates,
            store=RedisStateStore(redis=redis_client, key=f'rate_limit:{item.name}'),
            clock=self._clock,
        )


class ConfigurableRateLimiter(RateLimiter):
    """Configurable Redis-backed rate limiter dependency compatible with route-level limits."""

    _redis_client: AsyncRedis | None = None

    @classmethod
    def init(cls, redis_client: AsyncRedis) -> None:
        """Bind the async Redis client used by all configurable rate limiters."""
        cls._redis_client = redis_client

    @classmethod
    def close(cls) -> None:
        """Clear the bound async Redis client on shutdown."""
        cls._redis_client = None

    @classmethod
    def from_preset(
        cls,
        preset: RateLimitPreset,
        *,
        identifier: Callable = client_ip_identifier,
        callback: Callable = default_rate_limit_callback,
        blocking: bool = False,
    ) -> Self:
        """Build a fresh rate limiter dependency configured from a standard preset."""
        rule = preset.value
        return cls(
            times=rule.times,
            milliseconds=rule.milliseconds,
            seconds=rule.seconds,
            minutes=rule.minutes,
            hours=rule.hours,
            identifier=identifier,
            callback=callback,
            blocking=blocking,
        )

    def __init__(
        self,
        times: int = 1,
        milliseconds: int = 0,
        seconds: int = 0,
        minutes: int = 0,
        hours: int = 0,
        identifier: Callable = client_ip_identifier,
        callback: Callable = default_rate_limit_callback,
        blocking: bool = False,
    ) -> None:
        interval_ms = (
            milliseconds
            + seconds * Duration.SECOND.value
            + minutes * Duration.MINUTE.value
            + hours * Duration.HOUR.value
        )
        if interval_ms <= 0:
            raise ValueError('Rate limiter interval must be greater than 0 milliseconds.')

        rate = Rate(times, interval_ms)
        bucket_factory = RedisBucketFactory(rates=[rate], redis_client_getter=lambda: type(self)._redis_client)
        super().__init__(
            limiter=Limiter(bucket_factory),
            identifier=identifier,
            callback=callback,
            blocking=blocking,
        )

    async def __call__(self, request: Request, response: Response):
        if app_config.RATE_LIMITER_ENABLED:
            await super().__call__(request=request, response=response)

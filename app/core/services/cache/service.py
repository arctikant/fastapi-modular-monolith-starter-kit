from redis.asyncio import Redis as AsyncRedis

from app.core.services.cache.base_service import CacheServiceInterface
from app.core.services.cache.providers.redis import RedisCacheService

_cache_service = RedisCacheService()


def get_cache_service() -> CacheServiceInterface:
    return _cache_service


def init_cache_service(redis_client: AsyncRedis) -> None:
    _cache_service.init(redis_client)


async def close_cache_service() -> None:
    await _cache_service.close()

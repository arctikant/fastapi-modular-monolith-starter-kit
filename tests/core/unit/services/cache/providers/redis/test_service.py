from datetime import UTC, datetime
from typing import Annotated, Any, cast
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID, uuid4

import pytest
from fastapi import APIRouter, Depends, FastAPI
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel
from pydantic_core import to_json
from redis.asyncio import Redis as AsyncRedis
from redis.exceptions import RedisError

from app.core.api import Response
from app.core.deps import CacheServiceDep
from app.core.services.cache import CacheServiceInterface, get_cache_service
from app.core.services.cache.providers.redis.service import RedisCacheService

_MISSING = object()


class SamplePayload(BaseModel):
    id: UUID
    name: str
    created_at: datetime


class InMemoryRedisStub:
    """Minimal async Redis client stub storing raw bytes per key."""

    def __init__(self) -> None:
        self.store: dict[str, bytes] = {}
        self.last_ex: dict[str, int | None] = {}
        self.aclose = AsyncMock()

    async def get(self, key: str) -> bytes | None:
        return self.store.get(key)

    async def set(self, key: str, value: bytes, ex: int | None = None) -> bool:
        self.store[key] = value
        self.last_ex[key] = ex
        return True

    async def delete(self, *keys: str) -> int:
        removed = 0
        for key in keys:
            if key in self.store:
                del self.store[key]
                removed += 1
        return removed

    async def exists(self, key: str) -> int:
        return int(key in self.store)

    async def scan_iter(self, match: str, count: int = 200):  # noqa: ARG002
        prefix = match.removesuffix('*').replace('\\', '')
        for key in list(self.store):
            if key.startswith(prefix):
                yield key.encode()

    async def unlink(self, *keys: bytes | str) -> int:
        str_keys = [k.decode() if isinstance(k, bytes) else k for k in keys]
        return await self.delete(*str_keys)


def _as_redis(stub: InMemoryRedisStub) -> AsyncRedis:
    return cast(AsyncRedis, stub)


class TestRedisCacheService:
    async def test_set_and_get_roundtrip_with_prefix(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache:', enabled=True)

        # Primitives and falsy values
        for idx, value in enumerate([0, False, '', [], {'nested': [1, 2]}]):
            key = f'k:{idx}'
            await service.set(key, value, ttl=60)
            assert f'cache:{key}' in stub.store
            assert await service.get(key) == value

        # Pydantic Response with UUID and datetime
        item_id = uuid4()
        ts = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
        payload = Response(data=SamplePayload(id=item_id, name='widget', created_at=ts))
        await service.set('item:1', payload, ttl=30)

        decoded = await service.get('item:1')
        assert decoded['code'] == 0
        assert decoded['data']['id'] == str(item_id)
        assert decoded['data']['name'] == 'widget'
        assert Response[SamplePayload].model_validate(decoded).data == SamplePayload(
            id=item_id, name='widget', created_at=ts
        )

    async def test_empty_key_prefix_produces_unprefixed_keys(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='', enabled=True)

        await service.set('plain', {'ok': True})
        assert 'plain' in stub.store
        assert await service.get('plain') == {'ok': True}

    async def test_get_distinguishes_missing_key_from_stored_none(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)

        assert await service.get('missing') is None
        assert await service.get('missing', default=_MISSING) is _MISSING

        await service.set('null_val', None, ttl=10)
        assert stub.store['cache:null_val'] == b'null'
        assert await service.get('null_val', default=_MISSING) is None

    async def test_delete_and_exists(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)

        assert await service.exists('item:1') is False
        await service.set('item:1', 'hello')
        assert await service.exists('item:1') is True

        await service.delete('item:1')
        assert await service.exists('item:1') is False

    async def test_delete_by_prefix_escapes_glob_and_batches_unlink(self) -> None:
        matched_keys = [f'cache:user:[1]*?:{i}'.encode() for i in range(450)]
        captured_match: dict[str, Any] = {}

        async def fake_scan_iter(*, match: str, count: int):
            captured_match['match'] = match
            captured_match['count'] = count
            for k in matched_keys:
                yield k

        mock_client = MagicMock()
        mock_client.scan_iter = fake_scan_iter
        mock_client.unlink = AsyncMock(side_effect=lambda *keys: len(keys))

        service = RedisCacheService(redis_client=mock_client, key_prefix='cache', enabled=True)
        deleted = await service.delete_by_prefix('user:[1]*?:')

        assert deleted == 450
        assert captured_match == {'match': r'cache:user:\[1\]\*\?:*', 'count': 200}
        assert [len(call.args) for call in mock_client.unlink.await_args_list] == [200, 200, 50]

    @pytest.mark.parametrize('ttl', [0, -1, -60])
    @pytest.mark.parametrize('enabled', [True, False])
    async def test_set_invalid_ttl_raises(self, ttl: int, enabled: bool) -> None:
        mock_client = MagicMock()
        service = RedisCacheService(redis_client=mock_client, enabled=enabled)

        with pytest.raises(ValueError, match='ttl must be a positive integer'):
            await service.set('key', 'value', ttl=ttl)

    @pytest.mark.parametrize('enabled', [True, False])
    async def test_delete_by_prefix_empty_prefix_raises(self, enabled: bool) -> None:
        service = RedisCacheService(redis_client=MagicMock(), enabled=enabled)

        with pytest.raises(ValueError, match='prefix must be a non-empty string'):
            await service.delete_by_prefix('')

    async def test_disabled_cache_is_noop(self) -> None:
        mock_client = MagicMock()
        mock_client.get = AsyncMock()
        mock_client.set = AsyncMock()
        mock_client.unlink = AsyncMock()
        mock_client.exists = AsyncMock()
        mock_client.scan_iter = MagicMock()

        service = RedisCacheService(redis_client=mock_client, enabled=False)

        assert await service.get('key', default='fallback') == 'fallback'
        await service.set('key', 'value', ttl=60)
        await service.delete('key')
        assert await service.delete_by_prefix('key') == 0
        assert await service.exists('key') is False

        mock_client.get.assert_not_called()
        mock_client.set.assert_not_called()
        mock_client.unlink.assert_not_called()
        mock_client.exists.assert_not_called()
        mock_client.scan_iter.assert_not_called()

    @pytest.mark.parametrize('exc', [RedisError('redis down'), OSError('connection reset')])
    async def test_fail_open_on_redis_and_os_errors(self, exc: Exception) -> None:
        async def failing_scan_iter(**_kwargs: Any):
            if False:
                yield b''
            raise exc

        mock_client = MagicMock()
        mock_client.get = AsyncMock(side_effect=exc)
        mock_client.set = AsyncMock(side_effect=exc)
        mock_client.unlink = AsyncMock(side_effect=exc)
        mock_client.exists = AsyncMock(side_effect=exc)
        mock_client.scan_iter = failing_scan_iter

        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()

        service = RedisCacheService(redis_client=mock_client, key_prefix='cache', enabled=True)

        with patch('app.core.services.cache.providers.redis.service.get_log_service', return_value=mock_logger):
            assert await service.get('k', default='fallback') == 'fallback'
            await service.set('k', {'a': 1}, ttl=10)
            await service.delete('k')
            assert await service.delete_by_prefix('k') == 0
            assert await service.exists('k') is False

        assert mock_logger.a_warning.await_count == 5

    async def test_get_fail_open_on_corrupt_json(self) -> None:
        stub = InMemoryRedisStub()
        stub.store['cache:bad'] = b'{corrupt-json'
        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()

        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)

        with patch('app.core.services.cache.providers.redis.service.get_log_service', return_value=mock_logger):
            assert await service.get('bad', default='fallback') == 'fallback'

        mock_logger.a_warning.assert_awaited_once()
        assert mock_logger.a_warning.await_args is not None
        assert mock_logger.a_warning.await_args.args[0] == 'cache_deserialization_failed'

    async def test_get_with_model_rehydrates_and_fails_open_on_schema_drift(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)

        item_id = uuid4()
        ts = datetime(2026, 12, 14, 12, 0, tzinfo=UTC)
        payload = SamplePayload(id=item_id, name='widget', created_at=ts)
        await service.set('sample:1', payload, ttl=60)

        loaded = await service.get('sample:1', model=SamplePayload)
        assert isinstance(loaded, SamplePayload)
        assert loaded == payload

        # Incompatible schema payload returns default and logs cache_deserialization_failed without input values
        stub.store['cache:sample:1'] = to_json({'wrong': 'secret-pii-value'})
        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()
        with patch('app.core.services.cache.providers.redis.service.get_log_service', return_value=mock_logger):
            assert await service.get('sample:1', default=_MISSING, model=SamplePayload) is _MISSING

        mock_logger.a_warning.assert_awaited_once()
        assert mock_logger.a_warning.await_args is not None
        assert mock_logger.a_warning.await_args.args[0] == 'cache_deserialization_failed'
        assert 'secret-pii-value' not in str(mock_logger.a_warning.await_args)
        errors = mock_logger.a_warning.await_args.kwargs['errors']
        assert errors and all('input' not in err for err in errors)

    async def test_lifecycle_external_vs_owned_client(self) -> None:
        external = InMemoryRedisStub()
        service = RedisCacheService(key_prefix='cache', enabled=True)
        service.init(_as_redis(external))

        await service.set('a', 1)
        assert await service.get('a') == 1

        await service.close()
        external.aclose.assert_not_awaited()

        # Without external client, service lazily creates and later closes owned client.
        owned_one = InMemoryRedisStub()
        owned_two = InMemoryRedisStub()
        with patch(
            'app.core.services.cache.providers.redis.service.redis.from_url',
            side_effect=[owned_one, owned_two],
        ) as mock_from_url:
            await service.set('b', 2)
            await service.get('b')
            assert mock_from_url.call_count == 1

            await service.close()
            owned_one.aclose.assert_awaited_once()

            await service.set('c', 3)
            assert mock_from_url.call_count == 2
            await service.close()
            owned_two.aclose.assert_awaited_once()


class ItemOut(BaseModel):
    id: int
    name: str


class TestCacheGetOrSet:
    async def test_miss_then_hit_stores_ttl(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)
        calls = 0

        async def load() -> dict[str, Any]:
            nonlocal calls
            calls += 1
            return {'id': 1, 'calls': calls}

        first = await service.get_or_set('items:1', ttl=120, factory=load)
        second = await service.get_or_set('items:1', ttl=120, factory=load)

        assert first == {'id': 1, 'calls': 1}
        assert second == {'id': 1, 'calls': 1}
        assert calls == 1
        assert stub.last_ex['cache:items:1'] == 120

    async def test_falsy_values_hit_and_none_is_skipped(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)

        falsy_values: list[Any] = [0, False, '', []]
        for idx, expected in enumerate(falsy_values):
            calls = 0

            async def load_falsy(val: Any = expected) -> Any:
                nonlocal calls
                calls += 1
                return val

            assert await service.get_or_set(f'falsy:{idx}', ttl=60, factory=load_falsy) == expected
            assert await service.get_or_set(f'falsy:{idx}', ttl=60, factory=load_falsy) == expected
            assert calls == 1

        none_calls = 0

        async def load_none() -> None:
            nonlocal none_calls
            none_calls += 1
            return None

        assert await service.get_or_set('none:skip', ttl=60, factory=load_none) is None
        assert await service.get_or_set('none:skip', ttl=60, factory=load_none) is None
        assert none_calls == 2
        assert 'cache:none:skip' not in stub.store

    async def test_model_rehydrates_and_recovers_on_schema_drift(self) -> None:
        stub = InMemoryRedisStub()
        service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)
        calls = 0

        async def load_item() -> Response[ItemOut]:
            nonlocal calls
            calls += 1
            return Response(data=ItemOut(id=42, name=f'v{calls}'))

        first = await service.get_or_set('items:42', ttl=60, factory=load_item, model=Response[ItemOut])
        assert isinstance(first, Response)
        assert isinstance(first.data, ItemOut)
        assert first.data.name == 'v1'

        second = await service.get_or_set('items:42', ttl=60, factory=load_item, model=Response[ItemOut])
        assert isinstance(second, Response)
        assert isinstance(second.data, ItemOut)
        assert second.data.name == 'v1'
        assert calls == 1

        # Simulate incompatible cached JSON from an older schema version
        stub.store['cache:items:42'] = to_json({'code': 0, 'data': {'unexpected': 'shape'}})
        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()

        with patch('app.core.services.cache.providers.redis.service.get_log_service', return_value=mock_logger):
            recovered = await service.get_or_set('items:42', ttl=60, factory=load_item, model=Response[ItemOut])

        assert calls == 2
        assert isinstance(recovered, Response)
        assert isinstance(recovered.data, ItemOut)
        assert recovered.data.name == 'v2'
        mock_logger.a_warning.assert_awaited_once()
        assert mock_logger.a_warning.await_args is not None
        assert mock_logger.a_warning.await_args.args[0] == 'cache_deserialization_failed'

        # Subsequent call hits the refreshed entry
        third = await service.get_or_set('items:42', ttl=60, factory=load_item, model=Response[ItemOut])
        assert third.data is not None and third.data.name == 'v2'
        assert calls == 2

    @pytest.mark.parametrize('ttl', [0, -1, -60])
    @pytest.mark.parametrize('enabled', [True, False])
    async def test_invalid_ttl_raises(self, ttl: int, enabled: bool) -> None:
        service = RedisCacheService(redis_client=MagicMock(), enabled=enabled)

        with pytest.raises(ValueError, match='ttl must be a positive integer'):
            await service.get_or_set('key', ttl=ttl, factory=AsyncMock(return_value='v'))

    async def test_disabled_cache_passes_through_without_redis_calls(self) -> None:
        mock_client = MagicMock()
        mock_client.get = AsyncMock()
        mock_client.set = AsyncMock()
        service = RedisCacheService(redis_client=mock_client, enabled=False)
        factory = AsyncMock(side_effect=[1, 2])

        assert await service.get_or_set('k', ttl=60, factory=factory) == 1
        assert await service.get_or_set('k', ttl=60, factory=factory) == 2
        assert factory.await_count == 2
        mock_client.get.assert_not_called()
        mock_client.set.assert_not_called()

    async def test_fail_open_on_redis_error(self) -> None:
        mock_client = MagicMock()
        mock_client.get = AsyncMock(side_effect=RedisError('redis down'))
        mock_client.set = AsyncMock(side_effect=RedisError('redis down'))
        mock_logger = MagicMock()
        mock_logger.a_warning = AsyncMock()

        service = RedisCacheService(redis_client=mock_client, key_prefix='cache', enabled=True)
        factory = AsyncMock(return_value={'id': 1})

        with patch('app.core.services.cache.providers.redis.service.get_log_service', return_value=mock_logger):
            result = await service.get_or_set('items:1', ttl=60, factory=factory)

        assert result == {'id': 1}
        factory.assert_awaited_once()
        assert mock_logger.a_warning.await_count == 2

    async def test_fastapi_di_service_integration_and_invalidation(self) -> None:
        stub = InMemoryRedisStub()
        cache_service = RedisCacheService(redis_client=_as_redis(stub), key_prefix='cache', enabled=True)

        class ItemService:
            def __init__(self, cache: CacheServiceInterface) -> None:
                self._cache = cache
                self.reads = 0
                self.version = 1

            async def get_item(self, item_id: int) -> ItemOut:
                async def _load() -> ItemOut:
                    self.reads += 1
                    return ItemOut(id=item_id, name=f'item-{item_id}-v{self.version}')

                return await self._cache.get_or_set(
                    key=f'items:{item_id}',
                    ttl=60,
                    factory=_load,
                    model=ItemOut,
                )

            async def bump_item(self, item_id: int) -> ItemOut:
                self.version += 1
                await self._cache.delete(f'items:{item_id}')
                return ItemOut(id=item_id, name=f'item-{item_id}-v{self.version}')

            async def invalidate_all(self) -> int:
                self.version += 1
                return await self._cache.delete_by_prefix('items:')

        item_service_holder: dict[str, ItemService] = {}

        def get_item_service(cache: CacheServiceDep) -> ItemService:
            if 'svc' not in item_service_holder:
                item_service_holder['svc'] = ItemService(cache=cache)
            return item_service_holder['svc']

        router = APIRouter()

        @router.get('/items/{item_id}')
        async def get_item(
            item_id: int,
            service: Annotated[ItemService, Depends(get_item_service)],
        ) -> Response[ItemOut]:
            return Response(data=await service.get_item(item_id))

        @router.patch('/items/{item_id}')
        async def update_item(
            item_id: int,
            service: Annotated[ItemService, Depends(get_item_service)],
        ) -> Response[ItemOut]:
            return Response(data=await service.bump_item(item_id))

        @router.post('/items/invalidate')
        async def invalidate_items(
            service: Annotated[ItemService, Depends(get_item_service)],
        ) -> Response[int]:
            return Response(data=await service.invalidate_all())

        test_app = FastAPI()
        test_app.include_router(router)
        test_app.dependency_overrides[get_cache_service] = lambda: cache_service

        async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
            # Miss -> Hit
            r1 = await client.get('/items/1')
            r2 = await client.get('/items/1')
            assert r1.status_code == 200
            assert r1.json() == r2.json() == {'code': 0, 'message': 'success', 'data': {'id': 1, 'name': 'item-1-v1'}}
            assert item_service_holder['svc'].reads == 1

            # Single-key invalidation on update
            upd = await client.patch('/items/1')
            assert upd.status_code == 200
            assert upd.json()['data'] == {'id': 1, 'name': 'item-1-v2'}

            r3 = await client.get('/items/1')
            assert r3.json()['data'] == {'id': 1, 'name': 'item-1-v2'}
            assert item_service_holder['svc'].reads == 2

            # Prefix invalidation across items
            await client.get('/items/2')
            assert item_service_holder['svc'].reads == 3

            inv = await client.post('/items/invalidate')
            assert inv.status_code == 200
            assert inv.json()['data'] == 2

            r4 = await client.get('/items/1')
            assert r4.json()['data'] == {'id': 1, 'name': 'item-1-v3'}
            assert item_service_holder['svc'].reads == 4

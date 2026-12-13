from fastapi import APIRouter, Depends, FastAPI, Request
from httpx import ASGITransport, AsyncClient

from app.core.api import ConfigurableRateLimiter
from app.core.api.controlled_rate_limiter import client_ip_identifier


class TestClientIpIdentifier:
    async def test_ignores_spoofed_x_forwarded_for_header(self) -> None:
        req1 = Request(
            {
                'type': 'http',
                'method': 'POST',
                'path': '/api/v1/account/auth/login',
                'client': ('203.0.113.10', 54321),
                'headers': [(b'x-forwarded-for', b'1.1.1.1')],
            }
        )
        req2 = Request(
            {
                'type': 'http',
                'method': 'POST',
                'path': '/api/v1/account/auth/login',
                'client': ('203.0.113.10', 54322),
                'headers': [(b'x-forwarded-for', b'8.8.8.8, 9.9.9.9')],
            }
        )

        key1 = await client_ip_identifier(req1)
        key2 = await client_ip_identifier(req2)

        assert key1 == '203.0.113.10:POST:/api/v1/account/auth/login'
        assert key1 == key2

    async def test_falls_back_to_unknown_when_client_is_missing(self) -> None:
        req = Request(
            {
                'type': 'http',
                'method': 'GET',
                'path': '/health',
                'headers': [(b'x-forwarded-for', b'198.51.100.2')],
            }
        )

        assert await client_ip_identifier(req) == 'unknown:GET:/health'

    async def test_nested_routers_use_full_route_template_and_method(self) -> None:
        keys: list[str] = []

        async def record_key(request: Request) -> None:
            keys.append(await client_ip_identifier(request))

        users_router = APIRouter(dependencies=[Depends(record_key)])

        @users_router.get('')
        async def list_users() -> dict[str, bool]:
            return {'ok': True}

        @users_router.get('/{user_id}')
        async def get_user(user_id: int) -> dict[str, int]:
            return {'id': user_id}

        profile_router = APIRouter(dependencies=[Depends(record_key)])

        @profile_router.get('')
        async def get_profile() -> dict[str, bool]:
            return {'ok': True}

        @profile_router.patch('')
        async def update_profile() -> dict[str, bool]:
            return {'ok': True}

        account_router = APIRouter()
        account_router.include_router(users_router, prefix='/users')
        account_router.include_router(profile_router, prefix='/profile')

        test_app = FastAPI()
        test_app.include_router(account_router, prefix='/api/v1/account')

        async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
            await client.get('/api/v1/account/users/1')
            await client.get('/api/v1/account/users/2')
            await client.get('/api/v1/account/users')
            await client.get('/api/v1/account/profile')
            await client.patch('/api/v1/account/profile')

        assert keys == [
            '127.0.0.1:GET:/api/v1/account/users/{user_id}',
            '127.0.0.1:GET:/api/v1/account/users/{user_id}',
            '127.0.0.1:GET:/api/v1/account/users',
            '127.0.0.1:GET:/api/v1/account/profile',
            '127.0.0.1:PATCH:/api/v1/account/profile',
        ]

    async def test_direct_fastapi_route_uses_route_template(self) -> None:
        keys: list[str] = []

        async def record_key(request: Request) -> None:
            keys.append(await client_ip_identifier(request))

        test_app = FastAPI()

        @test_app.get('/items/{item_id}', dependencies=[Depends(record_key)])
        async def get_item(item_id: int) -> dict[str, int]:
            return {'id': item_id}

        async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
            await client.get('/items/10')
            await client.get('/items/99')

        assert keys == [
            '127.0.0.1:GET:/items/{item_id}',
            '127.0.0.1:GET:/items/{item_id}',
        ]


class TestConfigurableRateLimiter:
    def test_defaults_to_client_ip_identifier(self) -> None:
        limiter = ConfigurableRateLimiter(times=5, seconds=60)
        assert limiter.identifier is client_ip_identifier

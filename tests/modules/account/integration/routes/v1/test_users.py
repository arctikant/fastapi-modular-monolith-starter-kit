import pytest
from fastapi import status as http_status
from httpx import AsyncClient
from sqlalchemy import update
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api import PROBLEM_MEDIA_TYPE, PaginatedResponse, ProblemDetail
from app.core.configs import app_config
from app.modules.account.enums import AccountErrorKey
from app.modules.account.models.user import User, UserStatus
from app.modules.account.schemas.user import PublicUserResponse
from tests.factories.user import UserFactory
from tests.utils import login_user


class TestUsersRouter:
    # Fixtures

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_user_can_get_user_by_id(self, client: AsyncClient):
        users = await UserFactory.create_batch_async(3)
        tokens = await login_user(client=client, user=users[0])

        response = await client.get(
            f'{app_config.API_V1_STR}/account/users/{users[1].id}',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        parsed = PublicUserResponse.model_validate(body, extra='forbid')
        assert parsed.id == users[1].id
        assert parsed.username == users[1].username
        assert 'email' not in body
        assert 'pending_email' not in body

    async def test_unauthorized_user_cant_get_user_by_id(self, client: AsyncClient):
        user = await UserFactory.create()

        response = await client.get(
            f'{app_config.API_V1_STR}/account/users/{user.id}',
            headers={'Authorization': 'Bearer wrong_token'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_401_UNAUTHORIZED
        assert problem.type == f'urn:problem:{AccountErrorKey.INVALID_ACCESS_TOKEN.value}'
        assert problem.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

    async def test_user_can_get_404_user_not_exists(self, client: AsyncClient):
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        response = await client.get(
            f'{app_config.API_V1_STR}/account/users/123',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_404_NOT_FOUND
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_404_NOT_FOUND
        assert problem.type == f'urn:problem:{AccountErrorKey.USER_NOT_FOUND.value}'
        assert problem.error_key == AccountErrorKey.USER_NOT_FOUND.value

    async def test_user_can_get_list_of_users(self, client: AsyncClient, db: AsyncSession):
        users = await UserFactory.create_batch_async(5)
        tokens = await login_user(client=client, user=users[0])

        await db.execute(update(User).where(User.id == users[4].id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        response = await client.get(
            f'{app_config.API_V1_STR}/account/users',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
            params={
                'page': 2,
                'per_page': 2,
                'status_id': UserStatus.ACTIVE.value,
                'sort': 'id:desc,username:asc',
            },
        )

        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        parsed = PaginatedResponse[PublicUserResponse].model_validate(body, extra='forbid')
        assert len(parsed.items) == 2
        assert parsed.pagination.total == 4
        assert parsed.pagination.page == 2
        assert parsed.pagination.per_page == 2
        for item in body['items']:
            assert 'email' not in item
            assert 'pending_email' not in item

    async def test_unauthorized_user_cant_get_list_of_users(self, client: AsyncClient):
        await UserFactory.create()

        response = await client.get(
            f'{app_config.API_V1_STR}/account/users',
            headers={'Authorization': 'Bearer wrong_token'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_401_UNAUTHORIZED
        assert problem.type == f'urn:problem:{AccountErrorKey.INVALID_ACCESS_TOKEN.value}'
        assert problem.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

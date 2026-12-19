from unittest.mock import AsyncMock, patch

import pytest
from fastapi import status as http_status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api import PROBLEM_MEDIA_TYPE, MessageResponse, ProblemDetail
from app.core.configs import app_config
from app.modules.account.config import account_config
from app.modules.account.enums import AccountErrorKey
from app.modules.account.schemas.user import UserResponse
from tests.factories.user import UserFactory
from tests.utils import login_user


class TestProfileRouter:
    # Fixtures

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_user_can_get_its_profile(self, client: AsyncClient):
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        response = await client.get(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        parsed = UserResponse.model_validate(body, extra='forbid')
        assert parsed.id == user.id
        assert parsed.username == user.username
        assert parsed.email == user.email

    async def test_unauthorized_user_cant_get_profile(self, client: AsyncClient):
        response = await client.get(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': 'Bearer wrong_token'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_401_UNAUTHORIZED
        assert problem.type == f'urn:problem:{AccountErrorKey.INVALID_ACCESS_TOKEN.value}'
        assert problem.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

    async def test_user_can_update_its_profile(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
            json={'username': 'new_username'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        parsed = UserResponse.model_validate(body, extra='forbid')
        assert parsed.id == user.id
        assert parsed.username == 'new_username'

        await db.refresh(user)
        assert user.username == 'new_username'

    async def test_user_can_update_password_with_current_password(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        # Wrong current_password fails with 400
        bad_response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
            json={'current_password': 'wrong_password', 'password': 'newpassword123'},
        )
        assert bad_response.status_code == http_status.HTTP_400_BAD_REQUEST
        assert bad_response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        bad_problem = ProblemDetail.model_validate(bad_response.json(), extra='forbid')
        assert bad_problem.error_key == AccountErrorKey.INCORRECT_CURRENT_PASSWORD.value

        # Correct current_password succeeds and revokes existing refresh tokens
        ok_response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
            json={
                'current_password': UserFactory.get_password(),
                'password': 'newpassword123',
            },
        )
        assert ok_response.status_code == http_status.HTTP_200_OK
        UserResponse.model_validate(ok_response.json(), extra='forbid')

        refresh_response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': tokens['refresh_token']},
        )
        assert refresh_response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert refresh_response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        refresh_problem = ProblemDetail.model_validate(refresh_response.json(), extra='forbid')
        assert refresh_problem.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

    async def test_unauthorized_user_cant_update_profile(self, client: AsyncClient):
        response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': 'Bearer wrong_token'},
            json={'username': 'new_username'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_401_UNAUTHORIZED
        assert problem.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

    async def test_user_can_delete_its_profile(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        response = await client.delete(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )

        assert response.status_code == http_status.HTTP_204_NO_CONTENT
        assert response.content == b''

        await db.refresh(user)
        assert user and user.deleted_at is not None

    async def test_unauthorized_user_cant_delete_profile(self, client: AsyncClient):
        response = await client.delete(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': 'Bearer wrong_token'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_401_UNAUTHORIZED
        assert problem.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

    async def test_user_can_request_email_change(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create(email='current@example.com')
        tokens = await login_user(client=client, user=user)

        with patch(
            'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
            new_callable=AsyncMock,
        ) as mock_queue:
            response = await client.patch(
                f'{app_config.API_V1_STR}/account/profile',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
                json={'email': 'requested@example.com'},
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        parsed = UserResponse.model_validate(body, extra='forbid')
        assert parsed.email == 'current@example.com'
        assert parsed.pending_email == 'requested@example.com'

        await db.refresh(user)
        assert user.email == 'current@example.com'
        assert user.pending_email == 'requested@example.com'

        # Confirming via POST /verify-email promotes pending_email to primary email
        token = mock_queue.call_args.kwargs['template'].link.split('token=')[1]
        verify_response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/verify-email',
            json={'token': token},
        )
        assert verify_response.status_code == http_status.HTTP_204_NO_CONTENT
        assert verify_response.content == b''

        await db.refresh(user)
        assert user.email == 'requested@example.com'
        assert user.pending_email is None

    async def test_user_can_cancel_pending_email(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create(email='current@example.com', pending_email='pending@example.com')
        tokens = await login_user(client=client, user=user)

        response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
            json={'cancel_pending_email': True},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        parsed = UserResponse.model_validate(body, extra='forbid')
        assert parsed.pending_email is None

        await db.refresh(user)
        assert user.pending_email is None

    async def test_user_can_resend_verification_email(self, client: AsyncClient):
        user = await UserFactory.create(email='current@example.com', pending_email='pending@example.com')
        tokens = await login_user(client=client, user=user)

        with patch(
            'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
            new_callable=AsyncMock,
        ) as mock_queue:
            response = await client.post(
                f'{app_config.API_V1_STR}/account/profile/resend-verification',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
            )
            limited_response = await client.post(
                f'{app_config.API_V1_STR}/account/profile/resend-verification',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_202_ACCEPTED
        msg = MessageResponse.model_validate(body, extra='forbid')
        assert msg.message == 'Verification email has been queued'
        mock_queue.assert_awaited_once()

        assert limited_response.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert limited_response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        assert int(limited_response.headers['retry-after']) >= 1
        limited_problem = ProblemDetail.model_validate(limited_response.json(), extra='forbid')
        assert limited_problem.type == f'urn:problem:{AccountErrorKey.VERIFICATION_RATE_LIMITED.value}'
        assert limited_problem.error_key == AccountErrorKey.VERIFICATION_RATE_LIMITED.value
        assert limited_problem.error_params == {'minutes': account_config.VERIFICATION_TOKEN_RATE_MINUTES}

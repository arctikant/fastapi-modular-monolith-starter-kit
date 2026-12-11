from unittest.mock import AsyncMock, patch

import pytest
from cerberus import Validator
from fastapi import status as http_status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api import ErrorKey, ResponseStatus
from app.core.configs import app_config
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
            headers={'Authorization': f"Bearer {tokens['access_token']}"},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value
        assert self._validate_profile_response_structure(body)

    async def test_unauthorized_user_cant_get_profile(self, client: AsyncClient):
        response = await client.get(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': 'Bearer wrong_token'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert body['code'] == ResponseStatus.NOT_AUTHORIZED.value
        assert body['error_key'] == ErrorKey.AUTH_INVALID_ACCESS_TOKEN.value

    async def test_user_can_update_its_profile(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f"Bearer {tokens['access_token']}"},
            json={'username': 'new_username'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value
        assert body['data']['username'] == 'new_username'
        assert self._validate_profile_response_structure(body)

        await db.refresh(user)
        assert user.username == 'new_username'

    async def test_user_can_update_password_with_current_password(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        # Wrong current_password fails with 400
        bad_response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f"Bearer {tokens['access_token']}"},
            json={'current_password': 'wrong_password', 'password': 'newpassword123'},
        )
        assert bad_response.status_code == http_status.HTTP_400_BAD_REQUEST
        assert bad_response.json()['error_key'] == ErrorKey.AUTH_INCORRECT_CURRENT_PASSWORD.value

        # Correct current_password succeeds
        ok_response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f"Bearer {tokens['access_token']}"},
            json={
                'current_password': UserFactory.get_password(),
                'password': 'newpassword123',
            },
        )
        assert ok_response.status_code == http_status.HTTP_200_OK

    async def test_unauthorized_user_cant_update_profile(self, client: AsyncClient):
        response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': 'Bearer wrong_token'},
            json={'username': 'new_username'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert body['code'] == ResponseStatus.NOT_AUTHORIZED.value
        assert body['error_key'] == ErrorKey.AUTH_INVALID_ACCESS_TOKEN.value

    async def test_user_can_delete_its_profile(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        response = await client.delete(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f"Bearer {tokens['access_token']}"},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value

        await db.refresh(user)
        assert user and user.deleted_at is not None

    async def test_unauthorized_user_cant_delete_profile(self, client: AsyncClient):
        response = await client.delete(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': 'Bearer wrong_token'},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert body['code'] == ResponseStatus.NOT_AUTHORIZED.value
        assert body['error_key'] == ErrorKey.AUTH_INVALID_ACCESS_TOKEN.value

    async def test_user_can_request_email_change(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create(email='current@example.com')
        tokens = await login_user(client=client, user=user)

        with patch(
            'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
            new_callable=AsyncMock,
        ) as mock_queue:
            response = await client.patch(
                f'{app_config.API_V1_STR}/account/profile',
                headers={'Authorization': f"Bearer {tokens['access_token']}"},
                json={'email': 'requested@example.com'},
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['data']['email'] == 'current@example.com'
        assert body['data']['pending_email'] == 'requested@example.com'
        assert self._validate_profile_response_structure(body)

        await db.refresh(user)
        assert user.email == 'current@example.com'
        assert user.pending_email == 'requested@example.com'

        # Confirming via verify-email promotes pending_email to primary email
        token = mock_queue.call_args.kwargs['template'].link.split('token=')[1]
        verify_response = await client.get(
            f'{app_config.API_V1_STR}/account/auth/verify-email',
            params={'token': token},
        )
        assert verify_response.status_code == http_status.HTTP_307_TEMPORARY_REDIRECT
        assert verify_response.headers['location'] == app_config.FRONTEND_VERIFY_EMAIL_SUCCESS_URL

        await db.refresh(user)
        assert user.email == 'requested@example.com'
        assert user.pending_email is None

    async def test_user_can_cancel_pending_email(self, client: AsyncClient, db: AsyncSession):
        user = await UserFactory.create(email='current@example.com', pending_email='pending@example.com')
        tokens = await login_user(client=client, user=user)

        response = await client.patch(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f"Bearer {tokens['access_token']}"},
            json={'cancel_pending_email': True},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['data']['pending_email'] is None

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
                headers={'Authorization': f"Bearer {tokens['access_token']}"},
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value
        assert body['message'] == 'Verification email successfully sent'
        mock_queue.assert_awaited_once()

    def _validate_profile_response_structure(self, body: dict) -> bool:
        schema = {
            'code': {'type': 'integer'},
            'message': {'type': 'string'},
            'data': {
                'type': 'dict',
                'schema': {
                    'id': {'type': 'integer'},
                    'username': {'type': 'string'},
                    'email': {'type': 'string'},
                    'pending_email': {'type': 'string', 'nullable': True, 'required': False},
                    'status_id': {'type': 'integer'},
                },
            },
        }

        return Validator(schema).validate(body)

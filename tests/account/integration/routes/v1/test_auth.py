from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from cerberus import Validator
from fastapi import status as http_status
from freezegun import freeze_time
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.account.config import account_config
from app.account.enums import UserStatus
from app.account.models.user import User
from app.account.security import verify_hash
from app.core.api import ErrorKey, ResponseStatus
from app.core.configs import app_config
from tests.factories.user import UserFactory


class TestAuthRouter:
    # Fixtures

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_user_can_verify_email(self, client: AsyncClient, db: AsyncSession) -> None:
        email = 'verify_me@test.com'
        password = 'password123'

        with (
            patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
            patch(
                'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
                new_callable=AsyncMock,
            ) as mock_queue,
        ):
            # 1. Register
            response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/register',
                json={
                    'username': 'verify_me',
                    'email': email,
                    'password': password,
                },
            )
            assert response.status_code == http_status.HTTP_200_OK
            assert response.json()['data']['status_id'] == UserStatus.NOT_VERIFIED.value

            # 2. Try to login before verification (should fail)
            login_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/login',
                data={
                    'username': email,
                    'password': password,
                },
            )
            assert login_response.status_code == http_status.HTTP_400_BAD_REQUEST

            # 3. Extract full 48-char token from queued verification email
            template_arg = mock_queue.call_args.kwargs['template']
            token = template_arg.link.split('token=')[1]
            assert len(token) == 48

            # 4. Invalid token redirects to failure URL
            bad_verify_response = await client.get(
                f'{app_config.API_V1_STR}/account/auth/verify-email',
                params={'token': 'wrong_token'},
            )
            assert bad_verify_response.status_code == http_status.HTTP_307_TEMPORARY_REDIRECT
            assert bad_verify_response.headers['location'] == app_config.FRONTEND_VERIFY_EMAIL_FAILURE_URL

            # 5. Valid token redirects to success URL
            verify_response = await client.get(
                f'{app_config.API_V1_STR}/account/auth/verify-email',
                params={'token': token},
            )
            assert verify_response.status_code == http_status.HTTP_307_TEMPORARY_REDIRECT
            assert verify_response.headers['location'] == app_config.FRONTEND_VERIFY_EMAIL_SUCCESS_URL

            # 6. Login succeeds after verification
            login_response_success = await client.post(
                f'{app_config.API_V1_STR}/account/auth/login',
                data={
                    'username': email,
                    'password': password,
                },
            )
            assert login_response_success.status_code == http_status.HTTP_200_OK

            # 7. Trailing slash /verify-email/ also works
            second_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/register',
                json={
                    'username': 'verify_slash',
                    'email': 'verify_slash@test.com',
                    'password': password,
                },
            )
            assert second_response.status_code == http_status.HTTP_200_OK
            second_token = mock_queue.call_args.kwargs['template'].link.split('token=')[1]
            verify_slash_response = await client.get(
                f'{app_config.API_V1_STR}/account/auth/verify-email/',
                params={'token': second_token},
            )
            assert verify_slash_response.status_code == http_status.HTTP_307_TEMPORARY_REDIRECT
            assert verify_slash_response.headers['location'] == app_config.FRONTEND_VERIFY_EMAIL_SUCCESS_URL

    async def test_user_can_resend_verification_email(self, client: AsyncClient) -> None:
        email = 'resend_me@test.com'

        with (
            patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
            patch(
                'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
                new_callable=AsyncMock,
            ) as mock_queue,
        ):
            register_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/register',
                json={
                    'username': 'resend_me',
                    'email': email,
                    'password': 'password123',
                },
            )
            assert register_response.status_code == http_status.HTTP_200_OK
            assert mock_queue.call_count == 1

            # Immediate resend is rate limited
            limited_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                json={'email': email},
            )
            assert limited_response.status_code == http_status.HTTP_400_BAD_REQUEST
            limited_body = limited_response.json()
            assert limited_body['code'] == ResponseStatus.INVALID_INPUT.value
            assert limited_body['error_key'] == ErrorKey.AUTH_VERIFICATION_RATE_LIMITED.value
            assert limited_body['error_params'] == {'minutes': account_config.VERIFICATION_TOKEN_RATE_MINUTES}

            # After rate limit window expires, resend succeeds
            with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.VERIFICATION_TOKEN_RATE_MINUTES + 1)):
                resend_response = await client.post(
                    f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                    json={'email': email},
                )
            assert resend_response.status_code == http_status.HTTP_200_OK
            assert resend_response.json()['message'] == 'Verification email successfully sent'
            assert mock_queue.call_count == 2

    async def test_user_can_login(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/login',
            data={
                'username': user.email,
                'password': UserFactory.get_password(),
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value

        schema = {
            'code': {'type': 'integer'},
            'message': {'type': 'string'},
            'data': {
                'type': 'dict',
                'schema': {
                    'access_token': {'type': 'string'},
                    'refresh_token': {
                        'type': 'dict',
                        'schema': {
                            'token': {'type': 'string'},
                            'expires_at': {
                                'type': 'string',
                                'check_with': lambda f, s, e: datetime.strptime(s, '%Y-%m-%dT%H:%M:%S.%fZ'),
                            },
                        },
                    },
                    'token_type': {'type': 'string'},
                },
            },
        }

        assert Validator(schema).validate(body)

    async def test_user_cant_login_with_wrong_password(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/login',
            data={
                'username': user.email,
                'password': 'wrong_password',
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_400_BAD_REQUEST
        assert body['code'] == ResponseStatus.INVALID_INPUT.value
        assert body['error_key'] == ErrorKey.AUTH_INVALID_CREDENTIALS.value
        assert response.headers.get('www-authenticate') == 'Bearer'

    async def test_user_can_refresh_token(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        login_response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/login',
            data={
                'username': user.email,
                'password': UserFactory.get_password(),
            },
        )

        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': login_response.json()['data']['refresh_token']['token']},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value

        schema = {
            'code': {'type': 'integer'},
            'message': {'type': 'string'},
            'data': {
                'type': 'dict',
                'schema': {
                    'access_token': {'type': 'string'},
                    'refresh_token': {
                        'type': 'dict',
                        'schema': {
                            'token': {'type': 'string'},
                            'expires_at': {
                                'type': 'string',
                                'check_with': lambda f, s, e: datetime.strptime(s, '%Y-%m-%dT%H:%M:%S.%fZ'),
                            },
                        },
                    },
                    'token_type': {'type': 'string'},
                },
            },
        }

        assert Validator(schema).validate(body)

    async def test_user_cant_refresh_token_with_wrong_token(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        await client.post(
            f'{app_config.API_V1_STR}/account/auth/login',
            data={
                'username': user.email,
                'password': UserFactory.get_password(),
            },
        )

        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={
                'refresh_token': 'wrong_refresh_token',
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_400_BAD_REQUEST
        assert body['code'] == ResponseStatus.INVALID_INPUT.value
        assert body['error_key'] == ErrorKey.AUTH_INVALID_REFRESH_TOKEN.value
        assert response.headers.get('www-authenticate') == 'Bearer'

    async def test_user_can_register(self, client: AsyncClient, db: AsyncSession) -> None:
        with (
            patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
            patch(
                'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
                new_callable=AsyncMock,
            ),
        ):
            response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/register',
                json={
                    'username': 'username',
                    'email': 'username@test.com',
                    'password': '11111111',
                },
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value
        assert body['data']['status_id'] == UserStatus.NOT_VERIFIED.value

        schema = {
            'code': {'type': 'integer'},
            'message': {'type': 'string'},
            'data': {
                'type': 'dict',
                'schema': {
                    'id': {'type': 'integer'},
                    'username': {'type': 'string'},
                    'email': {'type': 'string', 'regex': '^[a-zA-Z0-9_.+-]+@[a-zA-Z0-9-]+\\.[a-zA-Z0-9-.]+$'},
                    'pending_email': {'type': 'string', 'nullable': True, 'required': False},
                    'status_id': {'type': 'integer'},
                },
            },
        }

        assert Validator(schema).validate(body)

        result = await db.execute(select(count()).select_from(User).where(User.email == 'username@test.com'))
        assert result.scalar_one() == 1

    async def test_user_cant_register_when_disabled(self, client: AsyncClient) -> None:
        with patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', False):
            response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/register',
                json={
                    'username': 'disabled_user',
                    'email': 'disabled@test.com',
                    'password': '11111111',
                },
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_403_FORBIDDEN
        assert body['code'] == ResponseStatus.ACTION_NOT_ALLOWED.value
        assert body['error_key'] == ErrorKey.AUTH_REGISTRATION_DISABLED.value

    async def test_user_cant_register_with_short_password(self, client: AsyncClient) -> None:
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/register',
            json={
                'username': 'username',
                'email': 'username@test.com',
                'password': '1111111',
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert body['code'] == ResponseStatus.VALIDATION_ERROR.value

    async def test_user_can_reset_password(self, client: AsyncClient, db: AsyncSession) -> None:
        user = await UserFactory.create()

        with patch(
            'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
            new_callable=AsyncMock,
        ) as mock_queue:
            response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/restore-password',
                json={
                    'email': user.email,
                },
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value

        token = mock_queue.call_args.kwargs['template'].token
        assert len(token) == 48

        new_password = '11111111'
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/reset-password',
            json={
                'token': token,
                'password': new_password,
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value

        await db.refresh(user)

        assert user
        assert verify_hash(data=new_password, hashed_data=user.password_hash)

    async def test_user_cant_restore_password_for_non_existent_account(self, client: AsyncClient) -> None:
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/restore-password',
            json={
                'email': 'non-existing@example.com',
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_400_BAD_REQUEST
        assert body['code'] == ResponseStatus.INVALID_INPUT.value
        assert body['error_key'] == ErrorKey.AUTH_PASSWORD_RESTORE_UNAVAILABLE.value

    async def test_user_cant_reset_password_with_wrong_token(self, client: AsyncClient) -> None:
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/reset-password',
            json={
                'token': 'wrong_token',
                'password': 'new_password',
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_400_BAD_REQUEST
        assert body['code'] == ResponseStatus.INVALID_INPUT.value
        assert body['error_key'] == ErrorKey.AUTH_INVALID_RESET_TOKEN.value

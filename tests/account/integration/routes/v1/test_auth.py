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
from app.account.enums import AccountErrorKey, UserStatus
from app.account.models.user import User
from app.account.security import verify_password
from app.core.api import ResponseStatus
from app.core.configs import app_config
from tests.factories.user import UserFactory
from tests.utils import login_user


class TestAuthRouter:
    # Fixtures

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_user_can_verify_email(self, client: AsyncClient) -> None:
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

            # 2. Try to login before verification (should fail with 401)
            login_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/login',
                data={
                    'username': email,
                    'password': password,
                },
            )
            assert login_response.status_code == http_status.HTTP_401_UNAUTHORIZED

            # 3. Extract full 48-char token from queued verification email
            template_arg = mock_queue.call_args.kwargs['template']
            assert template_arg.link.startswith(f'{app_config.FRONTEND_VERIFY_EMAIL_URL}?token=')
            token = template_arg.link.split('token=')[1]
            assert len(token) == 48

            # 4. Invalid token fails with 400
            bad_verify_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/verify-email',
                json={'token': 'wrong_token'},
            )
            assert bad_verify_response.status_code == http_status.HTTP_400_BAD_REQUEST
            assert bad_verify_response.json()['error_key'] == AccountErrorKey.INVALID_VERIFICATION_TOKEN.value

            # 5. Valid token verifies email
            verify_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/verify-email',
                json={'token': token},
            )
            assert verify_response.status_code == http_status.HTTP_200_OK
            assert verify_response.json()['code'] == ResponseStatus.SUCCESS.value

            # 6. Login succeeds after verification
            login_response_success = await client.post(
                f'{app_config.API_V1_STR}/account/auth/login',
                data={
                    'username': email,
                    'password': password,
                },
            )
            assert login_response_success.status_code == http_status.HTTP_200_OK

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

            # Immediate resend returns generic 200 without sending email (anti-enumeration)
            limited_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                json={'email': email},
            )
            assert limited_response.status_code == http_status.HTTP_200_OK
            assert limited_response.json()['code'] == ResponseStatus.SUCCESS.value
            assert mock_queue.call_count == 1

            # Unknown email returns generic 200 without sending email
            unknown_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                json={'email': 'missing@test.com'},
            )
            assert unknown_response.status_code == http_status.HTTP_200_OK
            assert mock_queue.call_count == 1

            # After rate limit window expires, resend succeeds
            with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.VERIFICATION_TOKEN_RATE_MINUTES + 1)):
                resend_response = await client.post(
                    f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                    json={'email': email},
                )
            assert resend_response.status_code == http_status.HTTP_200_OK
            assert (
                resend_response.json()['message'] == 'If an eligible account exists, a verification email has been sent'
            )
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

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert body['code'] == ResponseStatus.NOT_AUTHORIZED.value
        assert body['error_key'] == AccountErrorKey.INVALID_CREDENTIALS.value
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

        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert body['code'] == ResponseStatus.NOT_AUTHORIZED.value
        assert body['error_key'] == AccountErrorKey.INVALID_REFRESH_TOKEN.value
        assert response.headers.get('www-authenticate') == 'Bearer'

    async def test_user_can_logout_without_revoking_other_sessions(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        session1 = await login_user(client=client, user=user)
        session2 = await login_user(client=client, user=user)

        logout_response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/logout',
            json={'refresh_token': session1['refresh_token']['token']},
        )
        assert logout_response.status_code == http_status.HTTP_200_OK
        assert logout_response.json()['code'] == ResponseStatus.SUCCESS.value

        revoked_refresh = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': session1['refresh_token']['token']},
        )
        assert revoked_refresh.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert revoked_refresh.json()['error_key'] == AccountErrorKey.INVALID_REFRESH_TOKEN.value

        active_refresh = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': session2['refresh_token']['token']},
        )
        assert active_refresh.status_code == http_status.HTTP_200_OK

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

    async def test_user_can_reregister_after_soft_delete(self, client: AsyncClient, db: AsyncSession) -> None:
        user = await UserFactory.create(email='reregister@test.com', username='reregister_user')
        tokens = await login_user(client=client, user=user)

        delete_response = await client.delete(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )
        assert delete_response.status_code == http_status.HTTP_200_OK

        with (
            patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
            patch(
                'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
                new_callable=AsyncMock,
            ),
        ):
            reregister_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/register',
                json={
                    'username': 'reregister_user',
                    'email': 'reregister@test.com',
                    'password': 'password123',
                },
            )
        assert reregister_response.status_code == http_status.HTTP_200_OK

        total_rows = await db.scalar(select(count()).select_from(User).where(User.email == 'reregister@test.com'))
        assert total_rows == 2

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
        assert body['error_key'] == AccountErrorKey.REGISTRATION_DISABLED.value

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
        tokens = await login_user(client=client, user=user)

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
        assert await verify_password(password=new_password, hashed_password=user.password_hash)

        # Existing refresh token is revoked after password reset
        refresh_response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': tokens['refresh_token']['token']},
        )
        assert refresh_response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert refresh_response.json()['error_key'] == AccountErrorKey.INVALID_REFRESH_TOKEN.value

    async def test_user_cant_reset_password_with_short_password(self, client: AsyncClient) -> None:
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/reset-password',
            json={
                'token': 'some_token',
                'password': '1111111',
            },
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert body['code'] == ResponseStatus.VALIDATION_ERROR.value

    async def test_restore_password_returns_generic_200_for_non_existent_account(self, client: AsyncClient) -> None:
        with patch(
            'app.core.services.mail.providers.aiosmtplib.service.AioSmtpLibMailService.queue',
            new_callable=AsyncMock,
        ) as mock_queue:
            response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/restore-password',
                json={
                    'email': 'non-existing@example.com',
                },
            )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert body['code'] == ResponseStatus.SUCCESS.value
        assert body['message'] == 'If an eligible account exists, a password recovery email has been sent'
        mock_queue.assert_not_called()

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
        assert body['error_key'] == AccountErrorKey.INVALID_RESET_TOKEN.value

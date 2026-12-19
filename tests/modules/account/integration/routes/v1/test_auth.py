from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import status as http_status
from freezegun import freeze_time
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.core.api import PROBLEM_MEDIA_TYPE, ErrorKey, MessageResponse, ProblemDetail
from app.core.configs import app_config
from app.modules.account.config import account_config
from app.modules.account.enums import AccountErrorKey, UserStatus
from app.modules.account.models.user import User
from app.modules.account.schemas.token import TokenResponse
from app.modules.account.schemas.user import UserResponse
from app.modules.account.security import verify_password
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
            patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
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
            assert response.status_code == http_status.HTTP_201_CREATED
            registered = UserResponse.model_validate(response.json(), extra='forbid')
            assert registered.status_id == UserStatus.NOT_VERIFIED.value

            # 2. Try to login before verification (should fail with 401)
            login_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/login',
                data={
                    'username': email,
                    'password': password,
                },
            )
            assert login_response.status_code == http_status.HTTP_401_UNAUTHORIZED
            assert login_response.headers['content-type'] == PROBLEM_MEDIA_TYPE

            # 3. Extract full 48-char token from queued verification email
            template_arg = mock_queue.call_args.kwargs['template']
            assert template_arg.link.startswith(f'{app_config.FRONTEND_URL}/verify-email?token=')
            token = template_arg.link.split('token=')[1]
            assert len(token) == 48

            # 4. Invalid token fails with 400
            bad_verify_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/verify-email',
                json={'token': 'wrong_token'},
            )
            assert bad_verify_response.status_code == http_status.HTTP_400_BAD_REQUEST
            assert bad_verify_response.headers['content-type'] == PROBLEM_MEDIA_TYPE
            bad_problem = ProblemDetail.model_validate(bad_verify_response.json(), extra='forbid')
            assert bad_problem.type == f'urn:problem:{AccountErrorKey.INVALID_VERIFICATION_TOKEN.value}'
            assert bad_problem.error_key == AccountErrorKey.INVALID_VERIFICATION_TOKEN.value

            # 5. Valid token verifies email
            verify_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/verify-email',
                json={'token': token},
            )
            assert verify_response.status_code == http_status.HTTP_204_NO_CONTENT
            assert verify_response.content == b''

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
            patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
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
            assert register_response.status_code == http_status.HTTP_201_CREATED
            assert mock_queue.call_count == 1

            # Immediate resend returns generic 202 without sending email (anti-enumeration)
            limited_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                json={'email': email},
            )
            assert limited_response.status_code == http_status.HTTP_202_ACCEPTED
            limited_msg = MessageResponse.model_validate(limited_response.json(), extra='forbid')
            assert limited_msg.message == 'If an eligible account exists, a verification email has been sent'
            assert mock_queue.call_count == 1

            # Unknown email returns generic 202 without sending email
            unknown_response = await client.post(
                f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                json={'email': 'missing@test.com'},
            )
            assert unknown_response.status_code == http_status.HTTP_202_ACCEPTED
            MessageResponse.model_validate(unknown_response.json(), extra='forbid')
            assert mock_queue.call_count == 1

            # After rate limit window expires, resend succeeds
            with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.VERIFICATION_TOKEN_RATE_MINUTES + 1)):
                resend_response = await client.post(
                    f'{app_config.API_V1_STR}/account/auth/resend-verification-email',
                    json={'email': email},
                )
            assert resend_response.status_code == http_status.HTTP_202_ACCEPTED
            resend_msg = MessageResponse.model_validate(resend_response.json(), extra='forbid')
            assert resend_msg.message == 'If an eligible account exists, a verification email has been sent'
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
        assert response.headers.get('cache-control') == 'no-store'
        parsed = TokenResponse.model_validate(body, extra='forbid')
        assert parsed.access_token
        assert parsed.token_type == 'bearer'
        assert parsed.expires_in == account_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        assert isinstance(parsed.refresh_token, str)
        assert len(parsed.refresh_token) == 48
        assert parsed.refresh_token_expires_at is not None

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
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        assert response.headers.get('www-authenticate') == 'Bearer'
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_401_UNAUTHORIZED
        assert problem.type == f'urn:problem:{AccountErrorKey.INVALID_CREDENTIALS.value}'
        assert problem.error_key == AccountErrorKey.INVALID_CREDENTIALS.value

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
            json={'refresh_token': login_response.json()['refresh_token']},
        )
        body = response.json()

        assert response.status_code == http_status.HTTP_200_OK
        assert response.headers.get('cache-control') == 'no-store'
        parsed = TokenResponse.model_validate(body, extra='forbid')
        assert parsed.access_token
        assert parsed.token_type == 'bearer'
        assert parsed.expires_in == account_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        assert len(parsed.refresh_token) == 48
        assert parsed.refresh_token_expires_at is not None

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
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        assert response.headers.get('www-authenticate') == 'Bearer'
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_401_UNAUTHORIZED
        assert problem.type == f'urn:problem:{AccountErrorKey.INVALID_REFRESH_TOKEN.value}'
        assert problem.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

    async def test_user_can_logout_without_revoking_other_sessions(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        session1 = await login_user(client=client, user=user)
        session2 = await login_user(client=client, user=user)

        logout_response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/logout',
            json={'refresh_token': session1['refresh_token']},
        )
        assert logout_response.status_code == http_status.HTTP_204_NO_CONTENT
        assert logout_response.content == b''

        revoked_refresh = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': session1['refresh_token']},
        )
        assert revoked_refresh.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert revoked_refresh.headers['content-type'] == PROBLEM_MEDIA_TYPE
        revoked_problem = ProblemDetail.model_validate(revoked_refresh.json(), extra='forbid')
        assert revoked_problem.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

        active_refresh = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': session2['refresh_token']},
        )
        assert active_refresh.status_code == http_status.HTTP_200_OK

    async def test_user_can_register(self, client: AsyncClient, db: AsyncSession) -> None:
        with (
            patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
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

        assert response.status_code == http_status.HTTP_201_CREATED
        parsed = UserResponse.model_validate(body, extra='forbid')
        assert parsed.email == 'username@test.com'
        assert parsed.username == 'username'
        assert parsed.status_id == UserStatus.NOT_VERIFIED.value

        result = await db.execute(select(count()).select_from(User).where(User.email == 'username@test.com'))
        assert result.scalar_one() == 1

    async def test_user_can_reregister_after_soft_delete(self, client: AsyncClient, db: AsyncSession) -> None:
        user = await UserFactory.create(email='reregister@test.com', username='reregister_user')
        tokens = await login_user(client=client, user=user)

        delete_response = await client.delete(
            f'{app_config.API_V1_STR}/account/profile',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )
        assert delete_response.status_code == http_status.HTTP_204_NO_CONTENT
        assert delete_response.content == b''

        with (
            patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', True),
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
        assert reregister_response.status_code == http_status.HTTP_201_CREATED

        total_rows = await db.scalar(select(count()).select_from(User).where(User.email == 'reregister@test.com'))
        assert total_rows == 2

    async def test_user_cant_register_when_disabled(self, client: AsyncClient) -> None:
        with patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', False):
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
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_403_FORBIDDEN
        assert problem.type == f'urn:problem:{AccountErrorKey.REGISTRATION_DISABLED.value}'
        assert problem.error_key == AccountErrorKey.REGISTRATION_DISABLED.value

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
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert problem.type == f'urn:problem:{ErrorKey.COMMON_VALIDATION_ERROR.value}'
        assert problem.error_key == ErrorKey.COMMON_VALIDATION_ERROR.value
        assert problem.errors is not None and len(problem.errors) == 1
        assert '1111111' not in response.text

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

        assert response.status_code == http_status.HTTP_202_ACCEPTED
        msg = MessageResponse.model_validate(body, extra='forbid')
        assert msg.message == 'If an eligible account exists, a password recovery email has been sent'

        template_arg = mock_queue.call_args.kwargs['template']
        token = template_arg.token
        assert template_arg.link == f'{app_config.FRONTEND_URL}/reset-password?token={token}'
        assert len(token) == 48

        new_password = '11111111'
        response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/reset-password',
            json={
                'token': token,
                'password': new_password,
            },
        )

        assert response.status_code == http_status.HTTP_204_NO_CONTENT
        assert response.content == b''

        await db.refresh(user)

        assert user
        assert await verify_password(password=new_password, hashed_password=user.password_hash)

        # Existing refresh token is revoked after password reset
        refresh_response = await client.post(
            f'{app_config.API_V1_STR}/account/auth/refresh-token',
            json={'refresh_token': tokens['refresh_token']},
        )
        assert refresh_response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert refresh_response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        refresh_problem = ProblemDetail.model_validate(refresh_response.json(), extra='forbid')
        assert refresh_problem.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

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
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert problem.type == f'urn:problem:{ErrorKey.COMMON_VALIDATION_ERROR.value}'
        assert problem.error_key == ErrorKey.COMMON_VALIDATION_ERROR.value
        assert problem.errors is not None and len(problem.errors) == 1
        assert '1111111' not in response.text

    async def test_restore_password_returns_generic_202_for_non_existent_account(self, client: AsyncClient) -> None:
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

        assert response.status_code == http_status.HTTP_202_ACCEPTED
        msg = MessageResponse.model_validate(body, extra='forbid')
        assert msg.message == 'If an eligible account exists, a password recovery email has been sent'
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
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(body, extra='forbid')
        assert problem.status == http_status.HTTP_400_BAD_REQUEST
        assert problem.type == f'urn:problem:{AccountErrorKey.INVALID_RESET_TOKEN.value}'
        assert problem.error_key == AccountErrorKey.INVALID_RESET_TOKEN.value

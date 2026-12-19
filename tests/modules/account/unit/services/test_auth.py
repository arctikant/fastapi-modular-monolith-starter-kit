from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, patch

import pytest
from faker import Faker
from freezegun import freeze_time
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.core.api import (
    ActionNotAllowed,
    ConflictException,
    InvalidInput,
    NotAuthorizedException,
    RateLimitExceededException,
)
from app.core.configs import app_config
from app.core.services.events import EventsServiceInterface
from app.core.services.mail import EmailData
from app.modules.account import security
from app.modules.account.config import account_config
from app.modules.account.dependencies.repositories import get_token_repository, get_user_repository
from app.modules.account.emails.templates import EmailChange, PasswordReset, UserRegistration
from app.modules.account.enums import AccountErrorKey, TokenType
from app.modules.account.events import UserCreated
from app.modules.account.models.token import Token
from app.modules.account.models.user import User, UserStatus
from app.modules.account.schemas.token import TokenBase, TokenGroup
from app.modules.account.schemas.user import UserCreateRequest
from app.modules.account.services.auth import AuthService
from tests.factories.user import UserFactory


class TestAuthService:
    # Fixtures

    @pytest.fixture
    def mock_mail_service(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_event_service(self) -> AsyncMock:
        return AsyncMock(spec=EventsServiceInterface)

    @pytest.fixture
    def auth_service(
        self, db: AsyncSession, mock_mail_service: AsyncMock, mock_event_service: AsyncMock
    ) -> AuthService:
        return AuthService(
            user_repo=get_user_repository(db),
            token_repo=get_token_repository(db),
            mail=mock_mail_service,
            events=mock_event_service,
        )

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_get_access_token(self, auth_service: AuthService, db: AsyncSession) -> None:
        user = await UserFactory.create()

        token = await auth_service.get_access_token(user.email, UserFactory.get_password())
        self._check_token_group(token=token, user=user)

        # Second login preserves existing device session (multi-device refresh tokens)
        second_token = await auth_service.get_access_token(user.email, UserFactory.get_password())
        self._check_token_group(token=second_token, user=user)
        assert second_token.refresh_token.token != token.refresh_token.token

        refresh_count = await db.scalar(
            select(count()).select_from(Token).where(Token.user_id == user.id, Token.type_id == TokenType.REFRESH.value)
        )
        assert refresh_count == 2

        # Check negative cases (all return 401 NotAuthorizedException)
        with pytest.raises(NotAuthorizedException, match='Invalid email or password') as exc:
            await auth_service.get_access_token(user.email, '1111111111')
        assert exc.value.error_key == AccountErrorKey.INVALID_CREDENTIALS.value

        with pytest.raises(NotAuthorizedException, match='Invalid email or password') as exc:
            await auth_service.get_access_token('missing@example.com', UserFactory.get_password())
        assert exc.value.error_key == AccountErrorKey.INVALID_CREDENTIALS.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.NOT_VERIFIED.value))
        await db.commit()

        with pytest.raises(NotAuthorizedException, match='Invalid email or password') as exc:
            await auth_service.get_access_token(user.email, UserFactory.get_password())
        assert exc.value.error_key == AccountErrorKey.INVALID_CREDENTIALS.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        with pytest.raises(NotAuthorizedException, match='Invalid email or password') as exc:
            await auth_service.get_access_token(user.email, UserFactory.get_password())
        assert exc.value.error_key == AccountErrorKey.INVALID_CREDENTIALS.value

    async def test_refresh_token(self, auth_service: AuthService, db: AsyncSession) -> None:
        user = await UserFactory.create()
        session1 = await auth_service.get_access_token(user.email, UserFactory.get_password())
        session2 = await auth_service.get_access_token(user.email, UserFactory.get_password())
        refreshed = await auth_service.refresh_token(session1.refresh_token.token)

        # Check that refreshed token is valid
        self._check_token_group(token=refreshed, user=user)

        # Check first refresh token is not active anymore
        with pytest.raises(NotAuthorizedException, match='Invalid refresh token') as exc:
            await auth_service.refresh_token(session1.refresh_token.token)
        assert exc.value.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

        # Second device session remains valid
        refreshed2 = await auth_service.refresh_token(session2.refresh_token.token)
        self._check_token_group(token=refreshed2, user=user)

        # Check that refresh token can expire
        exp = datetime.now(UTC) + timedelta(days=account_config.REFRESH_TOKEN_EXPIRE_DAYS) + timedelta(minutes=1)
        with freeze_time(exp):
            with pytest.raises(NotAuthorizedException, match='Invalid refresh token') as exc:
                await auth_service.refresh_token(refreshed.refresh_token.token)
            assert exc.value.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        # Check that inactive user can't refresh token
        with pytest.raises(NotAuthorizedException, match='Invalid refresh token') as exc:
            await auth_service.refresh_token(refreshed.refresh_token.token)
        assert exc.value.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

    async def test_logout(self, auth_service: AuthService, db: AsyncSession) -> None:
        user = await UserFactory.create()
        session1 = await auth_service.get_access_token(user.email, UserFactory.get_password())
        session2 = await auth_service.get_access_token(user.email, UserFactory.get_password())

        # Wrong token sharing prefix does not delete session1
        await auth_service.logout(session1.refresh_token.token[:24] + '0' * 24)
        remaining = await db.scalar(
            select(count()).select_from(Token).where(Token.user_id == user.id, Token.type_id == TokenType.REFRESH.value)
        )
        assert remaining == 2

        # Logging out session1 deletes only session1
        await auth_service.logout(session1.refresh_token.token)
        with pytest.raises(NotAuthorizedException) as exc:
            await auth_service.refresh_token(session1.refresh_token.token)
        assert exc.value.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

        # Session2 remains valid
        refreshed2 = await auth_service.refresh_token(session2.refresh_token.token)
        self._check_token_group(token=refreshed2, user=user)

        # Unknown token logout is an idempotent no-op
        await auth_service.logout('non_existent_refresh_token')

    async def test_register(
        self,
        auth_service: AuthService,
        db: AsyncSession,
        faker: Faker,
        mock_mail_service: AsyncMock,
        mock_event_service: AsyncMock,
    ) -> None:
        user_data = UserCreateRequest(
            username=faker.name(),
            email=faker.email(),
            password=faker.password(),
        )

        with patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', True):
            await auth_service.register(user_data)

        # Check email sending
        mock_mail_service.queue.assert_called_once()
        template_arg = mock_mail_service.queue.call_args.kwargs['template']
        email_data_arg = mock_mail_service.queue.call_args.kwargs['email_data']

        assert isinstance(template_arg, UserRegistration)
        assert isinstance(email_data_arg, EmailData)
        assert email_data_arg.subject == 'Successful registration'
        assert email_data_arg.recipient == user_data.email
        assert template_arg.link.startswith(f'{app_config.FRONTEND_URL}/verify-email?token=')

        # Check event dispatching
        mock_event_service.dispatch.assert_awaited_once()
        event_arg = mock_event_service.dispatch.await_args[0][0]

        assert isinstance(event_arg, UserCreated)
        assert event_arg.email == user_data.email
        assert event_arg.username == user_data.username

        result = await db.execute(select(User).where(User.email == user_data.email))
        registered = result.scalars().first()

        assert registered
        assert registered.username == user_data.username
        assert registered.status_id == UserStatus.NOT_VERIFIED.value
        assert await security.verify_password(user_data.password, registered.password_hash)

        # Check negative cases
        with patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', False):
            with pytest.raises(
                ActionNotAllowed, match='User registration is not allowed on this server'
            ) as disabled_exc:
                await auth_service.register(user_data)
            assert disabled_exc.value.error_key == AccountErrorKey.REGISTRATION_DISABLED.value

        with patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', True):
            with pytest.raises(ConflictException, match="Can't register user with this credentials") as conflict_exc:
                await auth_service.register(user_data)
            assert conflict_exc.value.error_key == AccountErrorKey.REGISTRATION_CONFLICT.value

    async def test_verify_email_for_registration(
        self,
        auth_service: AuthService,
        db: AsyncSession,
        faker: Faker,
        mock_mail_service: AsyncMock,
    ) -> None:
        user_data = UserCreateRequest(
            username=faker.user_name(),
            email=faker.email(),
            password=faker.password(),
        )

        with patch('app.modules.account.config.account_config.USER_REGISTRATION_ALLOWED', True):
            user = await auth_service.register(user_data)

        assert user.status_id == UserStatus.NOT_VERIFIED.value
        template_arg = mock_mail_service.queue.call_args.kwargs['template']
        token_str = template_arg.link.split('token=')[1]

        # Wrong full token sharing the 24-char prefix must fail verification
        with pytest.raises(InvalidInput, match='Invalid verification token') as exc:
            await auth_service.verify_email(token_str[:24] + '0' * 24)
        assert exc.value.error_key == AccountErrorKey.INVALID_VERIFICATION_TOKEN.value

        # Unknown token fails
        with pytest.raises(InvalidInput, match='Invalid verification token') as exc:
            await auth_service.verify_email('non_existent_token')
        assert exc.value.error_key == AccountErrorKey.INVALID_VERIFICATION_TOKEN.value

        # Expired token fails
        with freeze_time(datetime.now(UTC) + timedelta(hours=account_config.VERIFICATION_TOKEN_EXPIRE_HOURS + 1)):
            with pytest.raises(InvalidInput, match='Verification token expired') as exc:
                await auth_service.verify_email(token_str)
            assert exc.value.error_key == AccountErrorKey.VERIFICATION_TOKEN_EXPIRED.value

        # Valid token activates user and deletes token
        await auth_service.verify_email(token_str)

        await db.refresh(user)
        assert user.status_id == UserStatus.ACTIVE.value

        remaining_token = await db.scalar(
            select(Token).where(Token.user_id == user.id, Token.type_id == TokenType.VERIFICATION.value)
        )
        assert remaining_token is None

    async def test_verify_email_for_pending_email(
        self, auth_service: AuthService, db: AsyncSession, mock_mail_service: AsyncMock
    ) -> None:
        user = await UserFactory.create(email='old@example.com', pending_email='new@example.com')
        await auth_service.send_email_change_verification(user, 'new@example.com')

        mock_mail_service.queue.assert_called_once()
        template_arg = mock_mail_service.queue.call_args.kwargs['template']
        assert isinstance(template_arg, EmailChange)
        assert template_arg.link.startswith(f'{app_config.FRONTEND_URL}/verify-email?token=')
        token_str = template_arg.link.split('token=')[1]

        await auth_service.verify_email(token_str)

        await db.refresh(user)
        assert user.email == 'new@example.com'
        assert user.pending_email is None

    async def test_resend_verification_email_anti_enumeration(
        self, auth_service: AuthService, db: AsyncSession, mock_mail_service: AsyncMock
    ) -> None:
        # Missing, active, and inactive users return silently without queuing emails
        await auth_service.resend_verification_email('missing@example.com')

        active_user = await UserFactory.create(status_id=UserStatus.ACTIVE.value)
        await auth_service.resend_verification_email(active_user.email)

        inactive_user = await UserFactory.create(status_id=UserStatus.INACTIVE.value)
        await auth_service.resend_verification_email(inactive_user.email)

        assert mock_mail_service.queue.call_count == 0

        unverified = await UserFactory.create(status_id=UserStatus.NOT_VERIFIED.value)
        await auth_service.resend_verification_email(unverified.email)
        assert mock_mail_service.queue.call_count == 1

        # Immediate resend hits cooldown silently without queuing
        await auth_service.resend_verification_email(unverified.email)
        assert mock_mail_service.queue.call_count == 1

        # After cooldown resend succeeds
        with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.VERIFICATION_TOKEN_RATE_MINUTES + 1)):
            await auth_service.resend_verification_email(unverified.email)
        assert mock_mail_service.queue.call_count == 2

    async def test_resend_verification_email_for_pending_email(
        self, auth_service: AuthService, db: AsyncSession, mock_mail_service: AsyncMock
    ) -> None:
        await UserFactory.create(email='old@example.com', pending_email='pending@example.com')
        await auth_service.resend_verification_email('pending@example.com')

        mock_mail_service.queue.assert_called_once()
        email_data = mock_mail_service.queue.call_args.kwargs['email_data']
        assert email_data.recipient == 'pending@example.com'
        assert email_data.subject == 'Confirm email change'

    async def test_resend_pending_email_verification(
        self, auth_service: AuthService, db: AsyncSession, mock_mail_service: AsyncMock
    ) -> None:
        user = await UserFactory.create(email='current@example.com', pending_email=None)

        with pytest.raises(InvalidInput, match='No pending email verification') as exc:
            await auth_service.resend_pending_email_verification(user)
        assert exc.value.error_key == AccountErrorKey.NO_PENDING_EMAIL.value

        user.pending_email = 'pending@example.com'
        await db.commit()

        await auth_service.resend_pending_email_verification(user)
        assert mock_mail_service.queue.call_count == 1

        # Immediate resend raises explicit rate limit error for authenticated user
        with pytest.raises(RateLimitExceededException, match='Please wait') as limit_exc:
            await auth_service.resend_pending_email_verification(user)
        assert limit_exc.value.error_key == AccountErrorKey.VERIFICATION_RATE_LIMITED.value
        assert limit_exc.value.error_params == {'minutes': account_config.VERIFICATION_TOKEN_RATE_MINUTES}
        assert limit_exc.value.retry_after_seconds is not None
        assert limit_exc.value.retry_after_seconds >= 1
        assert limit_exc.value.headers is not None
        assert int(limit_exc.value.headers['Retry-After']) == limit_exc.value.retry_after_seconds

        with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.VERIFICATION_TOKEN_RATE_MINUTES + 1)):
            await auth_service.resend_pending_email_verification(user)
        assert mock_mail_service.queue.call_count == 2

    async def test_reset_password(
        self, auth_service: AuthService, db: AsyncSession, mock_mail_service: AsyncMock
    ) -> None:
        user = await UserFactory.create()
        session = await auth_service.get_access_token(user.email, UserFactory.get_password())

        # Check restore_password action
        await auth_service.restore_password(user.email)

        # Check email sending
        mock_mail_service.queue.assert_called_once()
        template_arg = mock_mail_service.queue.call_args.kwargs['template']
        email_data_arg = mock_mail_service.queue.call_args.kwargs['email_data']

        assert isinstance(template_arg, PasswordReset)
        assert template_arg.link == f'{app_config.FRONTEND_URL}/reset-password?token={template_arg.token}'
        assert isinstance(email_data_arg, EmailData)
        assert email_data_arg.subject == 'Password restore'
        assert email_data_arg.recipient == user.email

        # Check token in DB
        result = await db.execute(
            select(Token).where(
                Token.user_id == user.id,
                Token.type_id == TokenType.PASSWORD_RESET.value,
            )
        )
        db_token = result.unique().scalar_one()
        assert db_token.token == template_arg.token[:24]

        # Anti-enumeration: missing, inactive, and deleted accounts return silently without queuing
        await auth_service.restore_password('missing@example.com')

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()
        await auth_service.restore_password(user.email)

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.ACTIVE.value))
        await auth_service._user_repo.delete(user.id)
        await db.commit()
        await auth_service.restore_password(user.email)

        assert mock_mail_service.queue.call_count == 1

        # Test reset_password action
        await db.execute(update(User).where(User.id == user.id).values(deleted_at=None))
        await db.commit()

        # Wrong full token sharing prefix must fail
        with pytest.raises(InvalidInput, match='Invalid password reset token') as exc:
            await auth_service.reset_password(template_arg.token[:24] + '0' * 24, '11111111')
        assert exc.value.error_key == AccountErrorKey.INVALID_RESET_TOKEN.value

        await auth_service.reset_password(template_arg.token, '11111111')

        user_result = await db.execute(select(User).where(User.email == user.email))
        updated = user_result.scalars().first()

        assert updated
        assert await security.verify_password(password='11111111', hashed_password=updated.password_hash)

        # Existing refresh tokens must be revoked on password reset
        refresh_count = await db.scalar(
            select(count()).select_from(Token).where(Token.user_id == user.id, Token.type_id == TokenType.REFRESH.value)
        )
        assert refresh_count == 0
        with pytest.raises(NotAuthorizedException) as refresh_exc:
            await auth_service.refresh_token(session.refresh_token.token)
        assert refresh_exc.value.error_key == AccountErrorKey.INVALID_REFRESH_TOKEN.value

        # Check negative cases
        with pytest.raises(InvalidInput, match='Invalid password reset token') as exc:
            await auth_service.reset_password('wrong_reset_token', '11111111')
        assert exc.value.error_key == AccountErrorKey.INVALID_RESET_TOKEN.value

        # Check that reset token can expire
        await auth_service.restore_password(user.email)
        new_template_arg = mock_mail_service.queue.call_args.kwargs['template']

        with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.EMAIL_RESET_TOKEN_EXPIRE_MINUTES + 1)):
            with pytest.raises(InvalidInput, match='Password reset token expired') as exc:
                await auth_service.reset_password(new_template_arg.token, '11111111')
            assert exc.value.error_key == AccountErrorKey.RESET_TOKEN_EXPIRED.value

        # Re-create a token for the inactive user test
        await auth_service.restore_password(user.email)
        new_token = mock_mail_service.queue.call_args.kwargs['template'].token

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        with pytest.raises(InvalidInput, match='Invalid password reset token') as exc:
            await auth_service.reset_password(new_token, '11111111')
        assert exc.value.error_key == AccountErrorKey.INVALID_RESET_TOKEN.value

    async def test_get_user_by_token(self, auth_service: AuthService, db: AsyncSession) -> None:
        user = await UserFactory.create()
        token_group = await auth_service.get_access_token(user.email, UserFactory.get_password())
        retrieved = await auth_service.get_user_by_access_token(token_group.access_token)

        assert retrieved
        assert isinstance(retrieved, User)
        assert retrieved.id == user.id

        # Check negative cases
        with pytest.raises(NotAuthorizedException, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token('wrong_access_token')
        assert exc.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

        # Check that access token can expire
        with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.ACCESS_TOKEN_EXPIRE_MINUTES + 1)):
            with pytest.raises(NotAuthorizedException, match='Invalid access token') as exc:
                await auth_service.get_user_by_access_token(token_group.access_token)
            assert exc.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

        # Check inactive user
        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        with pytest.raises(NotAuthorizedException, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token(token_group.access_token)
        assert exc.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

        # Check require_active=False allows NOT_VERIFIED users while still rejecting soft-deleted users
        unverified_user = await UserFactory.create(status_id=UserStatus.NOT_VERIFIED.value)
        unverified_token = security.generate_access_token(
            data={'sub': str(unverified_user.id)},
            expires_delta=timedelta(minutes=account_config.ACCESS_TOKEN_EXPIRE_MINUTES),
        )
        with pytest.raises(NotAuthorizedException, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token(unverified_token)
        assert exc.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

        fetched_unverified = await auth_service.get_user_by_access_token(unverified_token, require_active=False)
        assert fetched_unverified.id == unverified_user.id

        await auth_service._user_repo.delete(unverified_user.id)
        await auth_service._user_repo.commit()

        with pytest.raises(NotAuthorizedException, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token(unverified_token, require_active=False)
        assert exc.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.ACTIVE.value))
        await auth_service._user_repo.delete(user.id)
        await auth_service._user_repo.commit()

        with pytest.raises(NotAuthorizedException, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token(token_group.access_token)
        assert exc.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

    def _check_token_group(self, token: TokenGroup, user: User) -> None:
        assert token
        assert token.access_token and isinstance(token.access_token, str)
        assert token.expires_in == account_config.ACCESS_TOKEN_EXPIRE_MINUTES * 60
        assert isinstance(token, TokenGroup)
        assert isinstance(token.refresh_token, TokenBase)

        # Check access token
        access_token = security.decode_access_token(token.access_token)
        assert access_token.sub == user.id

        # Check refresh token
        assert isinstance(token.refresh_token.token, str) and len(token.refresh_token.token) == 48
        assert token.refresh_token.user_id == user.id

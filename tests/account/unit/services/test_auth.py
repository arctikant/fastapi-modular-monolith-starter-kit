from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, Mock, patch

import pytest
from faker import Faker
from freezegun import freeze_time
from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.account import security
from app.account.config import account_config
from app.account.dependencies.repositories import get_token_repository, get_user_repository
from app.account.emails.templates import EmailChange, PasswordReset, UserRegistration
from app.account.enums import TokenType
from app.account.events import UserCreated
from app.account.exceptions import ActionNotAllowed, InvalidInput
from app.account.models.token import Token
from app.account.models.user import User, UserStatus
from app.account.schemas.token import TokenBase, TokenGroup
from app.account.schemas.user import UserCreate
from app.account.services.auth import AuthService
from app.core.api import ErrorKey
from app.core.configs import app_config
from app.core.services.mail import EmailData
from tests.factories.user import UserFactory


class TestAuthService:
    # Fixtures

    @pytest.fixture
    def mock_mail_service(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def mock_event_service(self) -> Mock:
        return Mock()

    @pytest.fixture
    def auth_service(self, db: AsyncSession, mock_mail_service: AsyncMock, mock_event_service: Mock) -> AuthService:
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

        # Check negative cases
        with pytest.raises(InvalidInput, match='Invalid email or password') as exc:
            await auth_service.get_access_token(user.email, '1111111111')
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_CREDENTIALS.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.NOT_VERIFIED.value))
        await db.commit()

        with pytest.raises(InvalidInput, match='Invalid email or password') as exc:
            await auth_service.get_access_token(user.email, UserFactory.get_password())
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_CREDENTIALS.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        with pytest.raises(InvalidInput, match='Invalid email or password') as exc:
            await auth_service.get_access_token(user.email, UserFactory.get_password())
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_CREDENTIALS.value

    async def test_refresh_token(self, auth_service: AuthService, db: AsyncSession) -> None:
        user = await UserFactory.create()
        initial = await auth_service.get_access_token(user.email, UserFactory.get_password())
        refreshed = await auth_service.refresh_token(initial.refresh_token.token)

        # Check that refreshed token is valid
        self._check_token_group(token=refreshed, user=user)

        # Check first refresh token is not active anymore
        with pytest.raises(InvalidInput, match='Invalid refresh token') as exc:
            await auth_service.refresh_token(initial.refresh_token.token)
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_REFRESH_TOKEN.value

        # Check that refresh token can expire
        exp = datetime.now(UTC) + timedelta(days=account_config.REFRESH_TOKEN_EXPIRE_DAYS) + timedelta(minutes=1)
        with freeze_time(exp):
            with pytest.raises(InvalidInput, match='Invalid refresh token') as exc:
                await auth_service.refresh_token(refreshed.refresh_token.token)
            assert exc.value.error_key == ErrorKey.AUTH_INVALID_REFRESH_TOKEN.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        # Check that inactive user can't refresh token
        with pytest.raises(InvalidInput, match='Invalid refresh token') as exc:
            await auth_service.refresh_token(refreshed.refresh_token.token)
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_REFRESH_TOKEN.value

    async def test_register(
        self,
        auth_service: AuthService,
        db: AsyncSession,
        faker: Faker,
        mock_mail_service: AsyncMock,
        mock_event_service: Mock,
    ) -> None:
        user_data = UserCreate(
            username=faker.name(),
            email=faker.email(),
            password=faker.password(),
        )

        with patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', True):
            await auth_service.register(user_data)

        # Check email sending
        mock_mail_service.queue.assert_called_once()
        template_arg = mock_mail_service.queue.call_args.kwargs['template']
        email_data_arg = mock_mail_service.queue.call_args.kwargs['email_data']

        assert isinstance(template_arg, UserRegistration)
        assert isinstance(email_data_arg, EmailData)
        assert email_data_arg.subject == 'Successful registration'
        assert email_data_arg.recipient == user_data.email
        assert f'{app_config.API_V1_STR}/account/auth/verify-email?token=' in template_arg.link

        # Check event dispatching
        mock_event_service.dispatch.assert_called_once()
        event_arg = mock_event_service.dispatch.call_args[0][0]

        assert isinstance(event_arg, UserCreated)
        assert event_arg.email == user_data.email
        assert event_arg.username == user_data.username

        result = await db.execute(select(User).where(User.email == user_data.email))
        registered = result.scalars().first()

        assert registered
        assert registered.username == user_data.username
        assert registered.status_id == UserStatus.NOT_VERIFIED.value

        # Check negative cases
        with patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', False):
            with pytest.raises(
                ActionNotAllowed, match='User registration is not allowed on this server'
            ) as disabled_exc:
                await auth_service.register(user_data)
            assert disabled_exc.value.error_key == ErrorKey.AUTH_REGISTRATION_DISABLED.value

        with patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', True):
            with pytest.raises(InvalidInput, match="Can't register user with this credentials") as conflict_exc:
                await auth_service.register(user_data)
            assert conflict_exc.value.error_key == ErrorKey.AUTH_REGISTRATION_CONFLICT.value

    async def test_verify_email_for_registration(
        self,
        auth_service: AuthService,
        db: AsyncSession,
        faker: Faker,
        mock_mail_service: AsyncMock,
    ) -> None:
        user_data = UserCreate(
            username=faker.user_name(),
            email=faker.email(),
            password=faker.password(),
        )

        with patch('app.account.config.account_config.USER_REGISTRATION_ALLOWED', True):
            user = await auth_service.register(user_data)

        assert user.status_id == UserStatus.NOT_VERIFIED.value
        template_arg = mock_mail_service.queue.call_args.kwargs['template']
        token_str = template_arg.link.split('token=')[1]

        # Wrong full token sharing the 24-char prefix must fail verification
        with pytest.raises(InvalidInput, match='Invalid verification token') as exc:
            await auth_service.verify_email(token_str[:24] + '0' * 24)
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_VERIFICATION_TOKEN.value

        # Unknown token fails
        with pytest.raises(InvalidInput, match='Invalid verification token') as exc:
            await auth_service.verify_email('non_existent_token')
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_VERIFICATION_TOKEN.value

        # Expired token fails
        with freeze_time(datetime.now(UTC) + timedelta(hours=account_config.VERIFICATION_TOKEN_EXPIRE_HOURS + 1)):
            with pytest.raises(InvalidInput, match='Verification token expired') as exc:
                await auth_service.verify_email(token_str)
            assert exc.value.error_key == ErrorKey.AUTH_VERIFICATION_TOKEN_EXPIRED.value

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
        assert f'{app_config.API_V1_STR}/account/auth/verify-email?token=' in template_arg.link
        token_str = template_arg.link.split('token=')[1]

        await auth_service.verify_email(token_str)

        await db.refresh(user)
        assert user.email == 'new@example.com'
        assert user.pending_email is None

    async def test_resend_verification_email(
        self, auth_service: AuthService, db: AsyncSession, mock_mail_service: AsyncMock
    ) -> None:
        with pytest.raises(InvalidInput, match='User not found') as exc:
            await auth_service.resend_verification_email('missing@example.com')
        assert exc.value.error_key == ErrorKey.AUTH_USER_NOT_FOUND.value

        active_user = await UserFactory.create(status_id=UserStatus.ACTIVE.value)
        with pytest.raises(InvalidInput, match='User already verified') as exc:
            await auth_service.resend_verification_email(active_user.email)
        assert exc.value.error_key == ErrorKey.AUTH_USER_ALREADY_VERIFIED.value

        unverified = await UserFactory.create(status_id=UserStatus.NOT_VERIFIED.value)
        await auth_service.resend_verification_email(unverified.email)
        assert mock_mail_service.queue.call_count == 1

        # Immediate resend hits rate limit
        with pytest.raises(InvalidInput, match='Please wait') as exc:
            await auth_service.resend_verification_email(unverified.email)
        assert exc.value.error_key == ErrorKey.AUTH_VERIFICATION_RATE_LIMITED.value
        assert exc.value.error_params == {'minutes': account_config.VERIFICATION_TOKEN_RATE_MINUTES}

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

    async def test_reset_password(
        self, auth_service: AuthService, db: AsyncSession, mock_mail_service: AsyncMock
    ) -> None:
        user = await UserFactory.create()

        # Check restore_password action
        await auth_service.restore_password(user.email)

        # Check email sending
        mock_mail_service.queue.assert_called_once()
        template_arg = mock_mail_service.queue.call_args.kwargs['template']
        email_data_arg = mock_mail_service.queue.call_args.kwargs['email_data']

        assert isinstance(template_arg, PasswordReset)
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

        # Check negative cases
        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        with pytest.raises(InvalidInput, match="Can't restore account with this email") as exc:
            await auth_service.restore_password(user.email)
        assert exc.value.error_key == ErrorKey.AUTH_PASSWORD_RESTORE_UNAVAILABLE.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.ACTIVE.value))
        await auth_service._user_repo.delete(user.id)
        await db.commit()

        with pytest.raises(InvalidInput, match="Can't restore account with this email") as exc:
            await auth_service.restore_password(user.email)
        assert exc.value.error_key == ErrorKey.AUTH_PASSWORD_RESTORE_UNAVAILABLE.value

        # Test reset_password action
        await db.execute(update(User).where(User.id == user.id).values(deleted_at=None))
        await db.commit()

        # Wrong full token sharing prefix must fail
        with pytest.raises(InvalidInput, match='Invalid password reset token') as exc:
            await auth_service.reset_password(template_arg.token[:24] + '0' * 24, '11111111')
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_RESET_TOKEN.value

        await auth_service.reset_password(template_arg.token, '11111111')

        user_result = await db.execute(select(User).where(User.email == user.email))
        updated = user_result.scalars().first()

        assert updated
        assert security.verify_hash(data='11111111', hashed_data=updated.password_hash)

        # Check negative cases
        with pytest.raises(InvalidInput, match='Invalid password reset token') as exc:
            await auth_service.reset_password('wrong_reset_token', '11111111')
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_RESET_TOKEN.value

        # Check that reset token can expire
        await auth_service.restore_password(user.email)
        new_template_arg = mock_mail_service.queue.call_args.kwargs['template']

        with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.EMAIL_RESET_TOKEN_EXPIRE_MINUTES + 1)):
            with pytest.raises(InvalidInput, match='Password reset token expired') as exc:
                await auth_service.reset_password(new_template_arg.token, '11111111')
            assert exc.value.error_key == ErrorKey.AUTH_RESET_TOKEN_EXPIRED.value

        # Re-create a token for the inactive user test
        await auth_service.restore_password(user.email)
        new_token = mock_mail_service.queue.call_args.kwargs['template'].token

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        with pytest.raises(InvalidInput, match='Invalid password reset token') as exc:
            await auth_service.reset_password(new_token, '11111111')
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_RESET_TOKEN.value

    async def test_get_user_by_token(self, auth_service: AuthService, db: AsyncSession) -> None:
        user = await UserFactory.create()
        token_group = await auth_service.get_access_token(user.email, UserFactory.get_password())
        retrieved = await auth_service.get_user_by_access_token(token_group.access_token)

        assert retrieved
        assert isinstance(retrieved, User)
        assert retrieved.id == user.id

        # Check negative cases
        with pytest.raises(InvalidInput, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token('wrong_access_token')
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_ACCESS_TOKEN.value

        # Check that access token can expire
        with freeze_time(datetime.now(UTC) + timedelta(minutes=account_config.ACCESS_TOKEN_EXPIRE_MINUTES + 1)):
            with pytest.raises(InvalidInput, match='Invalid access token') as exc:
                await auth_service.get_user_by_access_token(token_group.access_token)
            assert exc.value.error_key == ErrorKey.AUTH_INVALID_ACCESS_TOKEN.value

        # Check inactive user
        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.INACTIVE.value))
        await db.commit()

        with pytest.raises(InvalidInput, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token(token_group.access_token)
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_ACCESS_TOKEN.value

        await db.execute(update(User).where(User.id == user.id).values(status_id=UserStatus.ACTIVE.value))
        await auth_service._user_repo.delete(user.id)
        await auth_service._user_repo.commit()

        with pytest.raises(InvalidInput, match='Invalid access token') as exc:
            await auth_service.get_user_by_access_token(token_group.access_token)
        assert exc.value.error_key == ErrorKey.AUTH_INVALID_ACCESS_TOKEN.value

    def _check_token_group(self, token: TokenGroup, user: User) -> None:
        assert token
        assert token.access_token and isinstance(token.access_token, str)
        assert isinstance(token, TokenGroup)
        assert isinstance(token.refresh_token, TokenBase)

        # Check access token
        access_token = security.decode_access_token(token.access_token)
        assert access_token.sub == user.id

        # Check refresh token
        assert isinstance(token.refresh_token.token, str) and len(token.refresh_token.token) == 48
        assert token.refresh_token.user_id == user.id

from datetime import UTC, datetime, timedelta

from jwt import InvalidTokenError

from app.account import security
from app.account.config import account_config
from app.account.emails.templates import EmailChange, PasswordReset, UserRegistration
from app.account.enums import TokenType, UserStatus
from app.account.events import UserCreated
from app.account.exceptions import ActionNotAllowed, InvalidInput
from app.account.models.token import Token
from app.account.models.user import User
from app.account.repositories.token import TokenRepository
from app.account.repositories.user import UserRepository
from app.account.schemas.token import TokenBase, TokenGroup
from app.account.schemas.user import UserCreate, UserUpdate
from app.core.api import ErrorKey
from app.core.configs import app_config
from app.core.db import DatabaseException
from app.core.services.events import EventsServiceInterface
from app.core.services.mail import EmailData, MailServiceInterface


class AuthService:
    def __init__(
        self,
        user_repo: UserRepository,
        token_repo: TokenRepository,
        mail: MailServiceInterface,
        events: EventsServiceInterface,
    ) -> None:
        self._mail = mail
        self._events = events
        self._user_repo = user_repo
        self._token_repo = token_repo

    async def get_access_token(self, email: str, password: str) -> TokenGroup:
        user = await self._user_repo.authenticate(email=email, password=password)
        if not user or not user.is_active():
            raise InvalidInput(
                'Invalid email or password',
                error_key=ErrorKey.AUTH_INVALID_CREDENTIALS,
                headers={'WWW-Authenticate': 'Bearer'},
            )

        access_token = security.generate_access_token(
            data={'sub': str(user.id)},
            expires_delta=timedelta(minutes=account_config.ACCESS_TOKEN_EXPIRE_MINUTES),
        )
        refresh_token_data = await self._upsert_refresh_token(user=user)

        return TokenGroup(access_token=access_token, refresh_token=refresh_token_data)

    async def refresh_token(self, token: str) -> TokenGroup:
        # IMPROVEMENTS:
        # Implement refresh token families to improve security
        # Store refresh_token in cookie with HttpOnly flag if you have your SPA on subdomain for better security
        token_instance = await self._token_repo.get_with_user(token, token_type=TokenType.REFRESH)

        if (
            not token_instance
            or not token_instance.user
            or not token_instance.user.is_active()
            or token_instance.is_expired()
            or not token_instance.verify(token)
        ):
            raise InvalidInput(
                'Invalid refresh token',
                error_key=ErrorKey.AUTH_INVALID_REFRESH_TOKEN,
                headers={'WWW-Authenticate': 'Bearer'},
            )

        user = token_instance.user
        access_token = security.generate_access_token(
            data={'sub': str(user.id)},
            expires_delta=timedelta(minutes=account_config.ACCESS_TOKEN_EXPIRE_MINUTES),
        )
        refresh_token_data = await self._upsert_refresh_token(token=token_instance, user=user)

        return TokenGroup(access_token=access_token, refresh_token=refresh_token_data)

    async def register(self, user_data: UserCreate) -> User:
        if not account_config.USER_REGISTRATION_ALLOWED:
            raise ActionNotAllowed(
                'User registration is not allowed on this server',
                error_key=ErrorKey.AUTH_REGISTRATION_DISABLED,
            )

        user = await self._user_repo.get_by_email(user_data.email)
        if user:
            raise InvalidInput(
                "Can't register user with this credentials",
                error_key=ErrorKey.AUTH_REGISTRATION_CONFLICT,
            )

        try:
            user = self._user_repo.create(user_data)
            await self._user_repo.commit()
        except DatabaseException:
            raise InvalidInput(
                "Can't register user with this credentials",
                error_key=ErrorKey.AUTH_REGISTRATION_CONFLICT,
            )

        await self._send_verification_email(user=user)

        # Dispatch event
        self._events.dispatch(UserCreated(**user.to_dict()))

        return user

    async def verify_email(self, token: str) -> None:
        token_instance = await self._token_repo.get_with_user(token, token_type=TokenType.VERIFICATION)

        if not token_instance or not token_instance.verify(token):
            raise InvalidInput('Invalid verification token', error_key=ErrorKey.AUTH_INVALID_VERIFICATION_TOKEN)

        if token_instance.is_expired():
            raise InvalidInput('Verification token expired', error_key=ErrorKey.AUTH_VERIFICATION_TOKEN_EXPIRED)

        user = await self._user_repo.get(token_instance.user_id)
        if not user:
            raise InvalidInput('User not found', error_key=ErrorKey.AUTH_USER_NOT_FOUND)

        if user.pending_email:
            existing_by_email = await self._user_repo.get_by_email(user.pending_email)
            if existing_by_email and existing_by_email.id != user.id:
                raise InvalidInput('Email is already in use', error_key=ErrorKey.AUTH_EMAIL_IN_USE)

            try:
                self._user_repo.update(
                    model=user,
                    data=UserUpdate(
                        email=user.pending_email,
                        pending_email=None,
                    ),
                )
                await self._token_repo.delete(model=token_instance)
                await self._user_repo.commit()
            except DatabaseException:
                raise InvalidInput('Email is already in use', error_key=ErrorKey.AUTH_EMAIL_IN_USE)
            return

        if user.status_id == UserStatus.ACTIVE.value:
            return

        self._user_repo.update(
            model=user,
            data=UserUpdate(
                status_id=UserStatus.ACTIVE,
            ),
        )
        await self._token_repo.delete(model=token_instance)
        await self._token_repo.commit()

    async def resend_verification_email(self, email: str) -> None:
        user = await self._user_repo.get_by_email(email)
        if not user:
            user = await self._user_repo.get_by_pending_email(email)
            if not user:
                raise InvalidInput('User not found', error_key=ErrorKey.AUTH_USER_NOT_FOUND)

        if user.pending_email and user.pending_email == email:
            await self._enforce_verification_resend_rate_limit(user_id=user.id)
            await self.send_email_change_verification(user=user, new_email=email)
            return

        if user.status_id == UserStatus.ACTIVE.value:
            raise InvalidInput('User already verified', error_key=ErrorKey.AUTH_USER_ALREADY_VERIFIED)

        await self._enforce_verification_resend_rate_limit(user_id=user.id)
        await self._send_verification_email(user=user)

    async def send_email_change_verification(self, user: User, new_email: str) -> None:
        token = security.generate_token()
        verification_token = TokenBase(
            token=token,
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(hours=account_config.VERIFICATION_TOKEN_EXPIRE_HOURS),
            type_id=TokenType.VERIFICATION,
        )

        await self._token_repo.upsert(data=verification_token)
        await self._token_repo.commit()

        link = f'{app_config.app_url}{app_config.API_V1_STR}/account/auth/verify-email?token={verification_token.token}'
        email_data = EmailData(subject='Confirm email change', recipient=new_email)
        template = EmailChange(username=user.username, project_name=app_config.PROJECT_NAME, link=link)
        await self._mail.queue(template=template, email_data=email_data)

    async def _send_verification_email(self, user: User) -> None:
        token = security.generate_token()
        verification_token = TokenBase(
            token=token,
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(hours=account_config.VERIFICATION_TOKEN_EXPIRE_HOURS),
            type_id=TokenType.VERIFICATION,
        )

        await self._token_repo.upsert(data=verification_token)
        await self._token_repo.commit()

        link = f'{app_config.app_url}{app_config.API_V1_STR}/account/auth/verify-email?token={verification_token.token}'
        email_data = EmailData(subject='Successful registration', recipient=user.email)
        template = UserRegistration(username=user.username, project_name=app_config.PROJECT_NAME, link=link)
        await self._mail.queue(template=template, email_data=email_data)

    async def _enforce_verification_resend_rate_limit(self, user_id: int) -> None:
        existing_token = await self._token_repo.first(
            filters={'user_id': user_id, 'type_id': TokenType.VERIFICATION.value}
        )
        if existing_token:
            resend_rate = account_config.VERIFICATION_TOKEN_RATE_MINUTES
            if existing_token.created_at > datetime.now(UTC) - timedelta(minutes=resend_rate):
                raise InvalidInput(
                    f'Please wait {resend_rate} minutes before requesting a new verification email',
                    error_key=ErrorKey.AUTH_VERIFICATION_RATE_LIMITED,
                    error_params={'minutes': resend_rate},
                )

            await self._token_repo.delete(model=existing_token)

    async def restore_password(self, email: str) -> None:
        user = await self._user_repo.get_by_email(email)

        if not user or not user.is_active():
            raise InvalidInput(
                "Can't restore account with this email",
                error_key=ErrorKey.AUTH_PASSWORD_RESTORE_UNAVAILABLE,
            )

        token = security.generate_token()
        reset_token = TokenBase(
            token=token,
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(minutes=account_config.EMAIL_RESET_TOKEN_EXPIRE_MINUTES),
            type_id=TokenType.PASSWORD_RESET,
        )
        await self._token_repo.upsert(data=reset_token)
        await self._token_repo.commit()

        email_data = EmailData(subject='Password restore', recipient=user.email)
        template = PasswordReset(
            username=user.username,
            link=f'{app_config.app_url}/reset-password?token={token}',
            token=token,
            valid_minutes=account_config.EMAIL_RESET_TOKEN_EXPIRE_MINUTES,
        )
        await self._mail.queue(template=template, email_data=email_data)

    async def reset_password(self, token: str, password: str) -> None:
        token_instance = await self._token_repo.get_with_user(token, token_type=TokenType.PASSWORD_RESET)

        if not token_instance or not token_instance.verify(token):
            raise InvalidInput('Invalid password reset token', error_key=ErrorKey.AUTH_INVALID_RESET_TOKEN)

        if token_instance.is_expired():
            raise InvalidInput('Password reset token expired', error_key=ErrorKey.AUTH_RESET_TOKEN_EXPIRED)

        user = token_instance.user
        if not user or not user.is_active():
            raise InvalidInput('Invalid password reset token', error_key=ErrorKey.AUTH_INVALID_RESET_TOKEN)

        self._user_repo.update(model=user, data=UserUpdate(password=password))
        await self._token_repo.delete(model=token_instance)
        await self._user_repo.commit()

    async def get_user_by_access_token(self, token: str) -> User:
        try:
            token_data = security.decode_access_token(token)
        except InvalidTokenError:
            raise InvalidInput('Invalid access token', error_key=ErrorKey.AUTH_INVALID_ACCESS_TOKEN)

        if token_data.sub is None:
            raise InvalidInput('Invalid access token', error_key=ErrorKey.AUTH_INVALID_ACCESS_TOKEN)

        user = await self._user_repo.get(token_data.sub)
        if not user or not user.is_active():
            raise InvalidInput('Invalid access token', error_key=ErrorKey.AUTH_INVALID_ACCESS_TOKEN)

        return user

    async def _upsert_refresh_token(self, user: User, token: Token | None = None) -> TokenBase:
        refresh_token = TokenBase(
            token=security.generate_token(),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=account_config.REFRESH_TOKEN_EXPIRE_DAYS),
            type_id=TokenType.REFRESH,
        )

        await self._token_repo.upsert(model=token, data=refresh_token)
        await self._token_repo.commit()

        return refresh_token

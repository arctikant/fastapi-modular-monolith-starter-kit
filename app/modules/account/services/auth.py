import math
from datetime import UTC, datetime, timedelta

from jwt import InvalidTokenError

from app.core.api import (
    ActionNotAllowed,
    ConflictException,
    InvalidInput,
    NotAuthorizedException,
    RateLimitExceededException,
)
from app.core.configs import app_config
from app.core.db import DatabaseIntegrityException
from app.core.services.events import EventsServiceInterface
from app.core.services.mail import EmailData, MailServiceInterface
from app.modules.account import security
from app.modules.account.config import account_config
from app.modules.account.emails.templates import EmailChange, PasswordReset, UserRegistration
from app.modules.account.enums import AccountErrorKey, TokenType, UserStatus
from app.modules.account.events import UserCreated
from app.modules.account.models.user import User
from app.modules.account.repositories.token import TokenRepository
from app.modules.account.repositories.user import UserRepository
from app.modules.account.schemas.token import TokenBase, TokenGroup
from app.modules.account.schemas.user import UserCreate, UserCreateRequest, UserUpdate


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
        user = await self._user_repo.get_by_email(email)
        if not user or not user.is_active() or not await security.verify_password(password, user.password_hash):
            raise NotAuthorizedException(
                'Invalid email or password',
                error_key=AccountErrorKey.INVALID_CREDENTIALS,
            )

        access_token_ttl = timedelta(minutes=account_config.ACCESS_TOKEN_EXPIRE_MINUTES)
        access_token = security.generate_access_token(
            data={'sub': str(user.id)},
            expires_delta=access_token_ttl,
        )
        refresh_token_data = await self._create_refresh_token(user=user)

        return TokenGroup(
            access_token=access_token,
            expires_in=int(access_token_ttl.total_seconds()),
            refresh_token=refresh_token_data,
        )

    async def refresh_token(self, token: str) -> TokenGroup:
        # IMPROVEMENTS:
        # Implement refresh token families to improve security
        # Store refresh_token in cookie with HttpOnly flag if you have your SPA on subdomain for better security
        token_instance = await self._token_repo.get_with_user(token, token_type=TokenType.REFRESH)

        if (
            not token_instance
            or not token_instance.user
            or token_instance.user.is_deleted()
            or not token_instance.user.is_active()
            or token_instance.is_expired()
            or not token_instance.verify(token)
        ):
            raise NotAuthorizedException(
                'Invalid refresh token',
                error_key=AccountErrorKey.INVALID_REFRESH_TOKEN,
            )

        user = token_instance.user
        access_token_ttl = timedelta(minutes=account_config.ACCESS_TOKEN_EXPIRE_MINUTES)
        access_token = security.generate_access_token(
            data={'sub': str(user.id)},
            expires_delta=access_token_ttl,
        )
        await self._token_repo.delete(model=token_instance, is_soft=False)
        refresh_token_data = await self._create_refresh_token(user=user)

        return TokenGroup(
            access_token=access_token,
            expires_in=int(access_token_ttl.total_seconds()),
            refresh_token=refresh_token_data,
        )

    async def logout(self, token: str) -> None:
        token_instance = await self._token_repo.get_by_token(token, token_type=TokenType.REFRESH)
        if token_instance and token_instance.verify(token):
            await self._token_repo.delete(model=token_instance, is_soft=False)
            await self._token_repo.commit()

    async def register(self, user_data: UserCreateRequest) -> User:
        if not account_config.USER_REGISTRATION_ALLOWED:
            raise ActionNotAllowed(
                'User registration is not allowed on this server',
                error_key=AccountErrorKey.REGISTRATION_DISABLED,
            )

        user = await self._user_repo.get_by_email(user_data.email)
        if user:
            raise ConflictException(
                "Can't register user with this credentials",
                error_key=AccountErrorKey.REGISTRATION_CONFLICT,
            )

        password_hash = await security.hash_password(user_data.password)

        try:
            user = self._user_repo.create(
                UserCreate(
                    username=user_data.username,
                    email=user_data.email,
                    password_hash=password_hash,
                )
            )
            await self._user_repo.commit()
        except DatabaseIntegrityException:
            raise ConflictException(
                "Can't register user with this credentials",
                error_key=AccountErrorKey.REGISTRATION_CONFLICT,
            )

        await self._send_verification_email(user=user)

        # Dispatch event
        await self._events.dispatch(UserCreated(id=user.id, email=user.email, username=user.username))

        return user

    async def verify_email(self, token: str) -> None:
        token_instance = await self._token_repo.get_with_user(token, token_type=TokenType.VERIFICATION)

        if not token_instance or not token_instance.verify(token):
            raise InvalidInput('Invalid verification token', error_key=AccountErrorKey.INVALID_VERIFICATION_TOKEN)

        if token_instance.is_expired():
            raise InvalidInput('Verification token expired', error_key=AccountErrorKey.VERIFICATION_TOKEN_EXPIRED)

        user = await self._user_repo.get(token_instance.user_id)
        if not user:
            raise InvalidInput('User not found', error_key=AccountErrorKey.USER_NOT_FOUND)

        if user.pending_email:
            existing_by_email = await self._user_repo.get_by_email(user.pending_email)
            if existing_by_email and existing_by_email.id != user.id:
                raise ConflictException('Email is already in use', error_key=AccountErrorKey.EMAIL_IN_USE)

            try:
                self._user_repo.update(
                    model=user,
                    data=UserUpdate(
                        email=user.pending_email,
                        pending_email=None,
                    ),
                )
                await self._token_repo.delete(model=token_instance, is_soft=False)
                await self._user_repo.commit()
            except DatabaseIntegrityException:
                raise ConflictException('Email is already in use', error_key=AccountErrorKey.EMAIL_IN_USE)
            return

        if user.status_id == UserStatus.ACTIVE.value:
            return

        self._user_repo.update(
            model=user,
            data=UserUpdate(
                status_id=UserStatus.ACTIVE,
            ),
        )
        await self._token_repo.delete(model=token_instance, is_soft=False)
        await self._token_repo.commit()

    async def resend_verification_email(self, email: str) -> None:
        user = await self._user_repo.get_by_email(email)
        if not user:
            user = await self._user_repo.get_by_pending_email(email)
            if not user:
                return

        if user.pending_email and user.pending_email == email:
            if await self._verification_retry_after_seconds(user_id=user.id) is not None:
                return
            await self.send_email_change_verification(user=user, new_email=email)
            return

        if user.status_id != UserStatus.NOT_VERIFIED.value:
            return

        if await self._verification_retry_after_seconds(user_id=user.id) is not None:
            return

        await self._send_verification_email(user=user)

    async def resend_pending_email_verification(self, user: User) -> None:
        if not user.pending_email:
            raise InvalidInput('No pending email verification', error_key=AccountErrorKey.NO_PENDING_EMAIL)

        retry_after = await self._verification_retry_after_seconds(user_id=user.id)
        if retry_after is not None:
            resend_rate = account_config.VERIFICATION_TOKEN_RATE_MINUTES
            raise RateLimitExceededException(
                f'Please wait {resend_rate} minutes before requesting a new verification email',
                error_key=AccountErrorKey.VERIFICATION_RATE_LIMITED,
                error_params={'minutes': resend_rate},
                retry_after_seconds=retry_after,
            )

        await self.send_email_change_verification(user=user, new_email=user.pending_email)

    async def send_email_change_verification(self, user: User, new_email: str) -> None:
        link = await self._issue_verification_link(user_id=user.id)
        email_data = EmailData(subject='Confirm email change', recipient=new_email)
        template = EmailChange(username=user.username, project_name=app_config.PROJECT_NAME, link=link)
        await self._mail.queue(template=template, email_data=email_data)

    async def _send_verification_email(self, user: User) -> None:
        link = await self._issue_verification_link(user_id=user.id)
        email_data = EmailData(subject='Successful registration', recipient=user.email)
        template = UserRegistration(username=user.username, project_name=app_config.PROJECT_NAME, link=link)
        await self._mail.queue(template=template, email_data=email_data)

    async def _issue_verification_link(self, user_id: int) -> str:
        verification_token = TokenBase(
            token=security.generate_token(),
            user_id=user_id,
            expires_at=datetime.now(UTC) + timedelta(hours=account_config.VERIFICATION_TOKEN_EXPIRE_HOURS),
            type_id=TokenType.VERIFICATION,
        )

        await self._token_repo.replace_for_user(data=verification_token)
        await self._token_repo.commit()

        return f'{app_config.FRONTEND_URL}/verify-email?token={verification_token.token}'

    async def _verification_retry_after_seconds(self, user_id: int) -> int | None:
        existing_token = await self._token_repo.first(
            filters={'user_id': user_id, 'type_id': TokenType.VERIFICATION.value}
        )
        if not existing_token:
            return None

        retry_at = existing_token.created_at + timedelta(minutes=account_config.VERIFICATION_TOKEN_RATE_MINUTES)
        remaining = math.ceil((retry_at - datetime.now(UTC)).total_seconds())
        return remaining if remaining > 0 else None

    async def restore_password(self, email: str) -> None:
        user = await self._user_repo.get_by_email(email)

        if not user or not user.is_active():
            return

        token = security.generate_token()
        reset_token = TokenBase(
            token=token,
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(minutes=account_config.EMAIL_RESET_TOKEN_EXPIRE_MINUTES),
            type_id=TokenType.PASSWORD_RESET,
        )
        await self._token_repo.replace_for_user(data=reset_token)
        await self._token_repo.commit()

        email_data = EmailData(subject='Password restore', recipient=user.email)
        template = PasswordReset(
            username=user.username,
            link=f'{app_config.FRONTEND_URL}/reset-password?token={token}',
            token=token,
            valid_minutes=account_config.EMAIL_RESET_TOKEN_EXPIRE_MINUTES,
        )
        await self._mail.queue(template=template, email_data=email_data)

    async def reset_password(self, token: str, password: str) -> None:
        token_instance = await self._token_repo.get_with_user(token, token_type=TokenType.PASSWORD_RESET)

        if not token_instance or not token_instance.verify(token):
            raise InvalidInput('Invalid password reset token', error_key=AccountErrorKey.INVALID_RESET_TOKEN)

        if token_instance.is_expired():
            raise InvalidInput('Password reset token expired', error_key=AccountErrorKey.RESET_TOKEN_EXPIRED)

        user = token_instance.user
        if not user or user.is_deleted() or not user.is_active():
            raise InvalidInput('Invalid password reset token', error_key=AccountErrorKey.INVALID_RESET_TOKEN)

        password_hash = await security.hash_password(password)
        self._user_repo.update(model=user, data=UserUpdate(password_hash=password_hash))
        await self._token_repo.delete(model=token_instance, is_soft=False)
        await self._token_repo.delete_by_user_id(user_id=user.id, token_type=TokenType.REFRESH)
        await self._user_repo.commit()

    async def get_user_by_access_token(self, token: str, *, require_active: bool = True) -> User:
        try:
            token_data = security.decode_access_token(token)
        except InvalidTokenError:
            raise NotAuthorizedException('Invalid access token', error_key=AccountErrorKey.INVALID_ACCESS_TOKEN)

        if token_data.sub is None:
            raise NotAuthorizedException('Invalid access token', error_key=AccountErrorKey.INVALID_ACCESS_TOKEN)

        user = await self._user_repo.get(token_data.sub)
        if not user or (require_active and not user.is_active()):
            raise NotAuthorizedException('Invalid access token', error_key=AccountErrorKey.INVALID_ACCESS_TOKEN)

        return user

    async def _create_refresh_token(self, user: User) -> TokenBase:
        refresh_token = TokenBase(
            token=security.generate_token(),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=account_config.REFRESH_TOKEN_EXPIRE_DAYS),
            type_id=TokenType.REFRESH,
        )

        self._token_repo.create_token(data=refresh_token)
        await self._token_repo.commit()

        return refresh_token

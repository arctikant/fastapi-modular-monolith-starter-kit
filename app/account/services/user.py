from typing import TYPE_CHECKING, Any, TypeVar

from pydantic import BaseModel as BaseSchema

from app.account.enums import AccountErrorKey, TokenType
from app.account.events import UserDeleted
from app.account.models.user import User
from app.account.repositories.token import TokenRepository
from app.account.repositories.user import UserRepository
from app.account.schemas.user import UserUpdate, UserUpdateRequest
from app.account.security import hash_password, verify_password
from app.core.api import InvalidInput
from app.core.db import DatabaseException, ListParams, PaginatedResult
from app.core.services.events import EventsServiceInterface

if TYPE_CHECKING:
    from app.account.services.auth import AuthService

T = TypeVar('T', bound=BaseSchema)


class UserService:
    def __init__(
        self,
        user_repo: UserRepository,
        token_repo: TokenRepository,
        events: EventsServiceInterface,
        auth_service: 'AuthService | None' = None,
    ) -> None:
        self._events = events
        self._user_repo = user_repo
        self._token_repo = token_repo
        self._auth_service = auth_service

    async def get_list(self, params: ListParams, schema: type[T] | None = None) -> PaginatedResult[T]:
        return await self._user_repo.get_paginated_list(params=params, schema=schema)

    async def get(self, user_id: int) -> User | None:
        return await self._user_repo.get(model_id=user_id)

    async def update(self, user: User, user_data: UserUpdateRequest) -> User:
        send_verification_email = False
        target_pending_email: str | None = None
        update_fields: dict[str, Any] = {}
        email_updated = False

        if user_data.cancel_pending_email:
            update_fields['pending_email'] = None
            await self._token_repo.delete_by_user_id(user.id, token_type=TokenType.VERIFICATION)

        if user_data.email:
            email_updated = True
            if user_data.email != user.email:
                existing_by_email = await self._user_repo.get_by_email(user_data.email)
                if existing_by_email and existing_by_email.id != user.id:
                    raise InvalidInput('Email is already in use', error_key=AccountErrorKey.EMAIL_IN_USE)

                existing_by_pending = await self._user_repo.get_by_pending_email(user_data.email)
                if existing_by_pending and existing_by_pending.id != user.id:
                    raise InvalidInput('Email is already in use', error_key=AccountErrorKey.EMAIL_IN_USE)

                target_pending_email = user_data.email
                update_fields['pending_email'] = user_data.email
                send_verification_email = True
            else:
                update_fields['pending_email'] = None
                await self._token_repo.delete_by_user_id(user.id, token_type=TokenType.VERIFICATION)

        if user_data.username:
            if user_data.username != user.username:
                existing_by_username = await self._user_repo.get_by_username(user_data.username)
                if existing_by_username and existing_by_username.id != user.id:
                    raise InvalidInput('Username is already in use', error_key=AccountErrorKey.USERNAME_IN_USE)
            update_fields['username'] = user_data.username

        if user_data.password:
            if not user_data.current_password or not await verify_password(
                password=user_data.current_password,
                hashed_password=user.password_hash,
            ):
                raise InvalidInput(
                    'Current password is incorrect', error_key=AccountErrorKey.INCORRECT_CURRENT_PASSWORD
                )

            update_fields['password_hash'] = await hash_password(user_data.password)
            await self._token_repo.delete_by_user_id(user.id, token_type=TokenType.REFRESH)

        try:
            result = self._user_repo.update(model=user, data=UserUpdate(**update_fields))
            await self._user_repo.commit()
        except DatabaseException:
            if user_data.username and not email_updated:
                raise InvalidInput('Username is already in use', error_key=AccountErrorKey.USERNAME_IN_USE)
            raise InvalidInput('Email is already in use', error_key=AccountErrorKey.EMAIL_IN_USE)

        if send_verification_email and target_pending_email and self._auth_service:
            await self._auth_service.send_email_change_verification(user=result, new_email=target_pending_email)

        return result

    async def resend_email_verification(self, user: User) -> None:
        if self._auth_service:
            await self._auth_service.resend_pending_email_verification(user)

    async def delete(self, user_id: int | None = None, user: User | None = None) -> None:
        user_id = user.id if user else user_id
        if user_id is None:
            raise InvalidInput('Either user_id or user must be provided')

        await self._token_repo.delete_by_user_id(user_id=user_id)
        await self._user_repo.delete(model_id=user_id, model=user)
        await self._user_repo.commit()

        self._events.dispatch(UserDeleted(id=user_id))

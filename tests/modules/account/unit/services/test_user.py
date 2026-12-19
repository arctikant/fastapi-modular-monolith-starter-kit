from unittest.mock import AsyncMock, MagicMock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.core.api import ConflictException, InvalidInput
from app.core.db import DatabaseException, ListParams, PaginatedResult, Pagination
from app.core.services.events import EventsServiceInterface
from app.modules.account.dependencies.repositories import get_token_repository, get_user_repository
from app.modules.account.enums import AccountErrorKey, TokenType
from app.modules.account.events import UserDeleted
from app.modules.account.models.token import Token
from app.modules.account.models.user import User
from app.modules.account.schemas.user import UserUpdateRequest
from app.modules.account.security import verify_password
from app.modules.account.services.auth import AuthService
from app.modules.account.services.user import UserService
from tests.factories.user import UserFactory
from tests.modules.account.factories.token import TokenFactory


class TestUserService:
    # Fixtures

    @pytest.fixture
    def mock_event_service(self) -> AsyncMock:
        return AsyncMock(spec=EventsServiceInterface)

    @pytest.fixture
    def user_service(self, db: AsyncSession, mock_event_service: AsyncMock) -> UserService:
        return UserService(
            user_repo=get_user_repository(db),
            token_repo=get_token_repository(db),
            events=mock_event_service,
        )

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        TokenFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_get_list(self, db: AsyncSession, user_service: UserService) -> None:
        await UserFactory.create_batch_async(3)
        retrieved: PaginatedResult[User] = await user_service.get_list(params=ListParams())  # type: ignore[call-arg]

        assert isinstance(retrieved, PaginatedResult)
        assert retrieved.pagination and isinstance(retrieved.pagination, Pagination)
        assert retrieved.items and len(retrieved.items) > 1

    async def test_get(self, db: AsyncSession, user_service: UserService) -> None:
        users = await UserFactory.create_batch_async(3)
        retrieved = await user_service.get(users[1].id)

        assert isinstance(retrieved, User)
        assert retrieved.id == users[1].id

    async def test_update(self, db: AsyncSession, user_service: UserService) -> None:
        users = await UserFactory.create_batch_async(2)
        await TokenFactory.create(user=users[0], type_id=TokenType.REFRESH)
        await TokenFactory.create(user=users[0], type_id=TokenType.REFRESH)
        new_username = 'new_username'
        user_data = UserUpdateRequest(username=new_username)

        await user_service.update(users[0], user_data)

        updated = await db.get(User, users[0].id)
        assert updated and updated.username == new_username

        # Check that cannot change email to existing one
        user_data = UserUpdateRequest(email=users[1].email)

        with pytest.raises(ConflictException, match='Email is already in use') as exc:
            await user_service.update(users[0], user_data)
        assert exc.value.error_key == AccountErrorKey.EMAIL_IN_USE.value

        # Check that cannot change username to existing one
        user_data = UserUpdateRequest(username=users[1].username)

        with pytest.raises(ConflictException, match='Username is already in use') as exc:
            await user_service.update(users[0], user_data)
        assert exc.value.error_key == AccountErrorKey.USERNAME_IN_USE.value

        # Check that cannot change password without current_password or with wrong current_password
        with pytest.raises(InvalidInput, match='Current password is incorrect') as exc:
            await user_service.update(users[0], UserUpdateRequest(password='newpassword123'))
        assert exc.value.error_key == AccountErrorKey.INCORRECT_CURRENT_PASSWORD.value

        with pytest.raises(InvalidInput, match='Current password is incorrect') as exc:
            await user_service.update(
                users[0],
                UserUpdateRequest(current_password='wrong_password', password='newpassword123'),
            )
        assert exc.value.error_key == AccountErrorKey.INCORRECT_CURRENT_PASSWORD.value

        # Check that can change password with valid current_password and revokes refresh tokens
        await user_service.update(
            users[0],
            UserUpdateRequest(
                current_password=UserFactory.get_password(),
                password='newpassword123',
            ),
        )
        updated = await db.get(User, users[0].id)
        assert updated and updated.password_hash
        assert await verify_password(password='newpassword123', hashed_password=updated.password_hash)

        remaining_refresh = await db.scalar(
            select(count())
            .select_from(Token)
            .where(Token.user_id == users[0].id, Token.type_id == TokenType.REFRESH.value)
        )
        assert remaining_refresh == 0

    async def test_update_propagates_non_integrity_database_exception(
        self, db: AsyncSession, user_service: UserService
    ) -> None:
        user = await UserFactory.create()
        user_service._user_repo.commit = AsyncMock(side_effect=DatabaseException('connection lost'))

        with pytest.raises(DatabaseException, match='connection lost'):
            await user_service.update(user, UserUpdateRequest(username='updated_name'))

    async def test_update_email_flow(self, db: AsyncSession, user_service: UserService) -> None:
        auth_service = MagicMock(spec=AuthService)
        auth_service.send_email_change_verification = AsyncMock()
        user_service._auth_service = auth_service

        user = await UserFactory.create(email='current@example.com')
        await UserFactory.create(email='other@example.com', pending_email='other_pending@example.com')

        # Cannot use existing email
        with pytest.raises(ConflictException, match='Email is already in use') as exc:
            await user_service.update(user, UserUpdateRequest(email='other@example.com'))
        assert exc.value.error_key == AccountErrorKey.EMAIL_IN_USE.value

        # Cannot use another user's pending email
        with pytest.raises(ConflictException, match='Email is already in use') as exc:
            await user_service.update(user, UserUpdateRequest(email='other_pending@example.com'))
        assert exc.value.error_key == AccountErrorKey.EMAIL_IN_USE.value

        # Valid new email sets pending_email without modifying primary email
        await user_service.update(user, UserUpdateRequest(email='new_valid@example.com'))
        updated = await db.get(User, user.id)
        assert updated and updated.email == 'current@example.com'
        assert updated.pending_email == 'new_valid@example.com'
        auth_service.send_email_change_verification.assert_awaited_once_with(
            user=updated, new_email='new_valid@example.com'
        )

        # Setting email back to current email clears pending_email
        await user_service.update(user, UserUpdateRequest(email='current@example.com'))
        reverted = await db.get(User, user.id)
        assert reverted and reverted.pending_email is None

        # Set pending email again and test cancel_pending_email
        await user_service.update(user, UserUpdateRequest(email='another_valid@example.com'))
        await TokenFactory.create(user=user, type_id=TokenType.VERIFICATION)
        await user_service.update(user, UserUpdateRequest(cancel_pending_email=True))
        cancelled = await db.get(User, user.id)
        assert cancelled and cancelled.pending_email is None
        remaining = await db.execute(
            select(count())
            .select_from(Token)
            .where(Token.user_id == user.id, Token.type_id == TokenType.VERIFICATION.value)
        )
        assert remaining.scalar_one() == 0

    async def test_resend_email_verification(self, user_service: UserService) -> None:
        auth_service = MagicMock(spec=AuthService)
        auth_service.resend_pending_email_verification = AsyncMock()
        user_service._auth_service = auth_service

        user = await UserFactory.create(email='user@example.com', pending_email='pending@example.com')

        await user_service.resend_email_verification(user)
        auth_service.resend_pending_email_verification.assert_awaited_once_with(user)

    async def test_delete(self, db: AsyncSession, user_service: UserService, mock_event_service: AsyncMock) -> None:
        token = await TokenFactory.create(user=await UserFactory.create())

        with pytest.raises(InvalidInput, match='Either user_id or user must be provided'):
            await user_service.delete()

        await user_service.delete(user_id=token.user_id)

        deleted_user = await db.get(User, token.user_id)
        deleted_token = await db.execute(select(count()).select_from(Token).where(Token.user_id == token.user_id))

        assert deleted_user and deleted_user.is_deleted()
        assert deleted_token.scalar_one() == 0

        token = await TokenFactory.create(user=await UserFactory.create())
        await user_service.delete(user=token.user)

        deleted_user = await db.get(User, token.user_id)
        deleted_token = await db.execute(select(count()).select_from(Token).where(Token.user_id == token.user_id))

        assert deleted_user and deleted_user.is_deleted()
        assert deleted_token.scalar_one() == 0
        assert mock_event_service.dispatch.await_count == 2
        assert isinstance(mock_event_service.dispatch.await_args[0][0], UserDeleted)

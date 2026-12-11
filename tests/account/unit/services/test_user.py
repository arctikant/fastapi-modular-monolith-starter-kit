from unittest.mock import AsyncMock, MagicMock, Mock

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.account.dependencies.repositories import get_token_repository, get_user_repository
from app.account.enums import TokenType
from app.account.events import UserDeleted
from app.account.exceptions import InvalidInput
from app.account.models.token import Token
from app.account.models.user import User
from app.account.schemas.user import UserUpdate
from app.account.security import verify_hash
from app.account.services.auth import AuthService
from app.account.services.user import UserService
from app.core.api import ErrorKey
from app.core.db import ListParams, PaginatedResult, Pagination
from tests.account.factories.token import TokenFactory
from tests.factories.user import UserFactory


class TestUserService:
    # Fixtures

    @pytest.fixture
    def mock_event_service(self) -> Mock:
        return Mock()

    @pytest.fixture
    def user_service(self, db: AsyncSession, mock_event_service: Mock) -> UserService:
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
        new_username = 'new_username'
        user_data = UserUpdate(username=new_username)

        await user_service.update(users[0], user_data)

        updated = await db.get(User, users[0].id)
        assert updated and updated.username == new_username

        # Check that cannot change email to existing one
        user_data = UserUpdate(email=users[1].email)

        with pytest.raises(InvalidInput, match='Email is already in use') as exc:
            await user_service.update(users[0], user_data)
        assert exc.value.error_key == ErrorKey.AUTH_EMAIL_IN_USE.value

        # Check that cannot change username to existing one
        user_data = UserUpdate(username=users[1].username)

        with pytest.raises(InvalidInput, match='Username is already in use') as exc:
            await user_service.update(users[0], user_data)
        assert exc.value.error_key == ErrorKey.AUTH_USERNAME_IN_USE.value

        # Check that cannot change password without current_password or with wrong current_password
        with pytest.raises(InvalidInput, match='Current password is incorrect') as exc:
            await user_service.update(users[0], UserUpdate(password='newpassword123'))
        assert exc.value.error_key == ErrorKey.AUTH_INCORRECT_CURRENT_PASSWORD.value

        with pytest.raises(InvalidInput, match='Current password is incorrect') as exc:
            await user_service.update(
                users[0],
                UserUpdate(current_password='wrong_password', password='newpassword123'),
            )
        assert exc.value.error_key == ErrorKey.AUTH_INCORRECT_CURRENT_PASSWORD.value

        # Check that can change password with valid current_password
        await user_service.update(
            users[0],
            UserUpdate(
                current_password=UserFactory.get_password(),
                password='newpassword123',
            ),
        )
        updated = await db.get(User, users[0].id)
        assert updated and updated.password_hash
        assert verify_hash(data='newpassword123', hashed_data=updated.password_hash)

    async def test_update_email_flow(self, db: AsyncSession, user_service: UserService) -> None:
        auth_service = MagicMock(spec=AuthService)
        auth_service.send_email_change_verification = AsyncMock()
        user_service._auth_service = auth_service

        user = await UserFactory.create(email='current@example.com')
        await UserFactory.create(email='other@example.com', pending_email='other_pending@example.com')

        # Cannot use existing email
        with pytest.raises(InvalidInput, match='Email is already in use') as exc:
            await user_service.update(user, UserUpdate(email='other@example.com'))
        assert exc.value.error_key == ErrorKey.AUTH_EMAIL_IN_USE.value

        # Cannot use another user's pending email
        with pytest.raises(InvalidInput, match='Email is already in use') as exc:
            await user_service.update(user, UserUpdate(email='other_pending@example.com'))
        assert exc.value.error_key == ErrorKey.AUTH_EMAIL_IN_USE.value

        # Valid new email sets pending_email without modifying primary email
        await user_service.update(user, UserUpdate(email='new_valid@example.com'))
        updated = await db.get(User, user.id)
        assert updated and updated.email == 'current@example.com'
        assert updated.pending_email == 'new_valid@example.com'
        auth_service.send_email_change_verification.assert_awaited_once_with(
            user=updated, new_email='new_valid@example.com'
        )

        # Setting email back to current email clears pending_email
        await user_service.update(user, UserUpdate(email='current@example.com'))
        reverted = await db.get(User, user.id)
        assert reverted and reverted.pending_email is None

        # Set pending email again and test cancel_pending_email
        await user_service.update(user, UserUpdate(email='another_valid@example.com'))
        await TokenFactory.create(user=user, type_id=TokenType.VERIFICATION)
        await user_service.update(user, UserUpdate(cancel_pending_email=True))
        cancelled = await db.get(User, user.id)
        assert cancelled and cancelled.pending_email is None
        remaining = await db.execute(
            select(count())
            .select_from(Token)
            .where(Token.user_id == user.id, Token.type_id == TokenType.VERIFICATION.value)
        )
        assert remaining.scalar_one() == 0

    async def test_resend_email_verification(self, db: AsyncSession, user_service: UserService) -> None:
        auth_service = MagicMock(spec=AuthService)
        auth_service.resend_verification_email = AsyncMock()
        user_service._auth_service = auth_service

        user = await UserFactory.create(email='user@example.com', pending_email=None)

        with pytest.raises(InvalidInput, match='No pending email verification') as exc:
            await user_service.resend_email_verification(user)
        assert exc.value.error_key == ErrorKey.AUTH_NO_PENDING_EMAIL.value

        user.pending_email = 'pending@example.com'
        await db.commit()

        await user_service.resend_email_verification(user)
        auth_service.resend_verification_email.assert_awaited_once_with('pending@example.com')

    async def test_delete(self, db: AsyncSession, user_service: UserService, mock_event_service: Mock) -> None:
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
        assert mock_event_service.dispatch.call_count == 2
        assert isinstance(mock_event_service.dispatch.call_args[0][0], UserDeleted)

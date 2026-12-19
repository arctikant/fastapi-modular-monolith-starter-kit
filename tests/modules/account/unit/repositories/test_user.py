import pytest
from faker import Faker
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.core.db import DatabaseIntegrityException
from app.modules.account.models.user import User, UserStatus
from app.modules.account.repositories.user import UserRepository
from app.modules.account.schemas.user import UserCreate, UserUpdate
from app.modules.account.security import hash_password
from tests.factories.user import UserFactory


class TestUserRepository:
    # Fixtures

    @pytest.fixture
    def repo(self, db: AsyncSession) -> UserRepository:
        return UserRepository(db=db, model=User)

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_get_by_email(self, db: AsyncSession, repo: UserRepository) -> None:
        user = await UserFactory.create()

        retrieved = await repo.get_by_email(user.email)

        assert retrieved
        assert retrieved.id == user.id
        assert retrieved.email == user.email

    async def test_get_by_pending_email(self, db: AsyncSession, repo: UserRepository) -> None:
        user = await UserFactory.create(pending_email='pending@example.com')

        retrieved = await repo.get_by_pending_email('pending@example.com')

        assert retrieved
        assert retrieved.id == user.id
        assert retrieved.pending_email == 'pending@example.com'

    async def test_get_by_username(self, db: AsyncSession, repo: UserRepository) -> None:
        user = await UserFactory.create()

        retrieved = await repo.get_by_username(user.username)

        assert retrieved
        assert retrieved.id == user.id
        assert retrieved.username == user.username

    async def test_create(self, db: AsyncSession, faker: Faker, repo: UserRepository) -> None:
        # Can create
        password_hash = await hash_password(faker.password())
        user_data = UserCreate(
            email=faker.email(),
            username=faker.user_name(),
            password_hash=password_hash,
        )
        repo.create(user_data)
        await repo.commit()

        result = await db.execute(select(User).where(User.email == user_data.email))
        created = result.scalars().first()

        assert created
        assert created.email == user_data.email
        assert created.username == user_data.username
        assert created.password_hash == password_hash

        # Can't create duplicate
        with pytest.raises(DatabaseIntegrityException, match='Database integrity error occurred') as exc_info:
            repo.create(user_data)
            await repo.commit()
        assert isinstance(exc_info.value.__cause__, IntegrityError)

        result = await db.execute(select(count()).select_from(User).where(User.email == user_data.email))
        assert result.scalar_one() == 1

    async def test_update(self, db: AsyncSession, faker: Faker, repo: UserRepository) -> None:
        user = await UserFactory.create(pending_email='pending@example.com')
        new_password_hash = await hash_password(faker.password())

        user_data = UserUpdate(
            email=faker.email(),
            pending_email=None,
            username=faker.user_name(),
            password_hash=new_password_hash,
            status_id=UserStatus.INACTIVE,
        )
        repo.update(model=user, data=user_data)
        await repo.commit()

        updated = await db.get(User, user.id)

        assert updated
        assert updated.id == user.id
        assert updated.email == user.email
        assert updated.pending_email is None
        assert updated.username == user.username
        assert updated.status_id == UserStatus.INACTIVE.value
        assert updated.password_hash == new_password_hash

    async def test_soft_delete_allows_reusing_email_and_username(self, db: AsyncSession, repo: UserRepository) -> None:
        original = await UserFactory.create(email='reuse@example.com', username='reusable_user')

        await repo.delete(model=original)
        await repo.commit()
        await db.refresh(original)

        assert original.deleted_at is not None
        assert original.deleted_at.tzinfo is not None

        replacement = repo.create(
            UserCreate(
                email='reuse@example.com',
                username='reusable_user',
                password_hash=await hash_password('1234567890'),
            )
        )
        await repo.commit()

        assert replacement.id != original.id
        assert await repo.get_by_email('reuse@example.com') == replacement
        assert await repo.get_by_username('reusable_user') == replacement

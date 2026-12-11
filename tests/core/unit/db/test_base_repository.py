from unittest.mock import patch

import pytest
from faker import Faker
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.account import UserDTO
from app.account.models.user import User
from app.account.schemas.user import UserCreate, UserUpdate
from app.core.db import (
    BaseRepository,
    FilterParam,
    ListParams,
    PaginatedResult,
    Pagination,
    SortOrder,
    SortParam,
)
from tests.account.factories.token import TokenFactory
from tests.factories.user import UserFactory


class StubRepository(BaseRepository[User, UserCreate, UserUpdate]):
    search_fields = ('username', 'email')


class TestBaseRepository:
    # Fixtures

    @pytest.fixture
    def repo(self, db: AsyncSession) -> StubRepository:
        return StubRepository(db=db, model=User)

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        TokenFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_get(self, db: AsyncSession, repo: StubRepository) -> None:
        user = await UserFactory.create()

        retrieved = await repo.get(user.id)

        assert retrieved
        assert isinstance(retrieved, User)
        assert retrieved.id == user.id

        # Check soft delete
        await repo.delete(user.id)
        await repo.commit()

        retrieved = await repo.get(user.id)
        assert not retrieved

        retrieved = await repo.get(model_id=user.id, with_deleted=True)
        assert retrieved

    async def test_first_exists_count_and_get_list(self, db: AsyncSession, repo: StubRepository) -> None:
        users = await UserFactory.create_batch_async(3)

        assert await repo.count() == 3
        assert await repo.count(filters={'id': users[0].id}) == 1
        assert await repo.exists(filters={'id': users[0].id}) is True
        assert await repo.exists(filters={'id': 999999}) is False

        first_user = await repo.first(filters={'id': users[1].id})
        assert first_user and first_user.id == users[1].id
        assert await repo.first(filters={'id': 999999}) is None

        all_users = await repo.get_list()
        assert len(all_users) == 3

        await repo.delete(users[0].id)
        await repo.commit()

        assert await repo.count() == 2
        assert await repo.count(with_deleted=True) == 3
        assert len(await repo.get_list()) == 2
        assert len(await repo.get_list(with_deleted=True)) == 3

    async def test_get_paginated_list(self, db: AsyncSession, repo: StubRepository) -> None:
        # Seed users
        users = await UserFactory.create_batch_async(3)

        # Check general structure
        params = ListParams(page=1, per_page=2)  # type: ignore[call-arg]
        retrieved = await repo.get_paginated_list(params)

        assert retrieved and isinstance(retrieved, PaginatedResult)
        assert retrieved.items and isinstance(retrieved.items, list)
        assert retrieved.pagination and isinstance(retrieved.pagination, Pagination)
        assert len(retrieved.items) == 2
        assert retrieved.pagination.total == 3
        assert retrieved.pagination.page == 1
        assert retrieved.pagination.per_page == 2
        assert isinstance(retrieved.items[0], User)

        # Check schema conversion
        retrieved = await repo.get_paginated_list(params=params, schema=UserDTO)
        assert isinstance(retrieved.items[0], UserDTO)

        # Check sorting
        params = ListParams(sort=[SortParam(field='id', order=SortOrder.asc)])  # type: ignore[call-arg]
        retrieved = await repo.get_paginated_list(params)

        assert retrieved.items[0].id < retrieved.items[1].id

        params = ListParams(sort=[SortParam(field='id', order=SortOrder.desc)])  # type: ignore[call-arg]
        retrieved = await repo.get_paginated_list(params)

        assert retrieved.items[0].id > retrieved.items[1].id

        # Check pagination
        params = ListParams(sort=[SortParam(field='id', order=SortOrder.asc)], page=1, per_page=1)  # type: ignore[call-arg]
        first = await repo.get_paginated_list(params)

        params.page = 2
        second = await repo.get_paginated_list(params)

        assert first.pagination.page == 1
        assert second.pagination.page == 2
        assert first.items[0].id < second.items[0].id

        # Check filter
        params = ListParams(filters=[FilterParam(field='id', value=users[0].id)])  # type: ignore[call-arg]
        retrieved = await repo.get_paginated_list(params)

        assert len(retrieved.items) == 1
        assert retrieved.pagination.total == 1
        assert retrieved.items[0].id == users[0].id

        params = ListParams(
            filters=[FilterParam(field='id', value=[users[0].id, users[1].id])],
            sort=[SortParam(field='id', order=SortOrder.asc)],
        )  # type: ignore[call-arg]
        retrieved = await repo.get_paginated_list(params)

        assert len(retrieved.items) == 2
        assert retrieved.pagination.total == 2
        assert retrieved.items[0].id == users[0].id
        assert retrieved.items[1].id == users[1].id

        # Check soft delete
        await repo.delete(users[0].id)
        await repo.commit()

        params = ListParams(page=1, per_page=10)  # type: ignore[call-arg]
        retrieved = await repo.get_paginated_list(params)

        assert len(retrieved.items) == 2
        assert retrieved.pagination.total == 2

        retrieved = await repo.get_paginated_list(params=params, with_deleted=True)

        assert len(retrieved.items) == 3
        assert retrieved.pagination.total == 3

    async def test_get_paginated_list_search(self, db: AsyncSession, repo: StubRepository) -> None:
        user1 = await UserFactory.create(username='alice_walker', email='alice@example.com')
        user2 = await UserFactory.create(username='bob_builder', email='bob@construct.com')
        user3 = await UserFactory.create(username='charlie_100%_safe', email='special@domain.com')

        # Substring search on username
        params = ListParams(search='alice')  # type: ignore[call-arg]
        res = await repo.get_paginated_list(params)
        assert res.pagination.total == 1
        assert res.items[0].id == user1.id

        # Case-insensitive search on email
        params = ListParams(search='CONSTRUCT')  # type: ignore[call-arg]
        res = await repo.get_paginated_list(params)
        assert res.pagination.total == 1
        assert res.items[0].id == user2.id

        # Wildcard % escaping
        params = ListParams(search='100%')  # type: ignore[call-arg]
        res = await repo.get_paginated_list(params)
        assert res.pagination.total == 1
        assert res.items[0].id == user3.id

        # No match
        params = ListParams(search='nonexistent_term')  # type: ignore[call-arg]
        res = await repo.get_paginated_list(params)
        assert res.pagination.total == 0
        assert len(res.items) == 0

    async def test_create(self, db: AsyncSession, repo: StubRepository, faker: Faker) -> None:
        # Can create
        user_data = UserCreate(
            email=faker.email(),
            username=faker.user_name(),
            password_hash=faker.password(),
        )
        repo.create(user_data)
        await repo.commit()

        result = await db.execute(select(User).where(User.email == user_data.email))
        created = result.scalars().first()

        assert created
        assert isinstance(created, User)

    async def test_update(self, db: AsyncSession, repo: StubRepository, faker: Faker) -> None:
        user = await UserFactory.create()

        user_data = UserUpdate(email=faker.email())
        repo.update(model=user, data=user_data)
        await repo.commit()

        updated = await db.get(User, user.id)

        assert updated
        assert updated.id == user.id
        assert updated.email == user.email

    async def test_delete(self, db: AsyncSession, repo: StubRepository) -> None:
        user = await UserFactory.create()

        await repo.delete(user.id)
        await repo.commit()

        # Check that user was soft deleted
        result = await db.execute(
            select(count()).select_from(User).where(User.id == user.id).where(User.deleted_at.isnot(None))
        )
        assert result.scalar_one() == 1

        await repo.delete(model_id=user.id, is_soft=False)
        await repo.commit()

        # Check that user deleted from DB completely
        result = await db.execute(select(count()).select_from(User).where(User.id == user.id))
        assert result.scalar_one() == 0

    async def test_delete_all(self, db: AsyncSession, repo: StubRepository) -> None:
        users = await UserFactory.create_batch_async(3)
        ids = [user.id for user in users]

        result = await db.execute(select(count()).select_from(User).where(User.id.in_(ids)))
        assert result.scalar_one() == 3

        await repo.delete_all(ids)

        result = await db.execute(select(count()).select_from(User).where(User.id.in_(ids)))
        assert result.scalar_one() == 0

    async def test_commit(self, db: AsyncSession, repo: StubRepository, faker: Faker) -> None:
        user_data = UserCreate(
            email=faker.email(),
            username=faker.user_name(),
            password_hash=faker.password(),
        )
        repo.create(user_data)

        result = await db.execute(select(count()).select_from(User).where(User.email == user_data.email))
        assert result.scalar_one() == 0

        await repo.commit()

        result = await db.execute(select(User).where(User.email == user_data.email))
        created = result.scalars().first()

        assert created
        assert isinstance(created, User)

    async def test_filter_none_uses_is_null(self, db: AsyncSession, repo: StubRepository) -> None:
        user_without_pending = await UserFactory.create(pending_email=None)
        await UserFactory.create(pending_email='pending@example.com')

        matched = await repo.get_list(filters={'pending_email': None})
        assert [user.id for user in matched] == [user_without_pending.id]
        assert await repo.count(filters={'pending_email': None}) == 1
        first_match = await repo.first(filters={'pending_email': None})
        assert first_match and first_match.id == user_without_pending.id

    async def test_first_limits_query_and_supports_joined_relations(
        self, db: AsyncSession, repo: StubRepository
    ) -> None:
        user1 = await UserFactory.create()
        await UserFactory.create()
        await TokenFactory.create_batch_async(2, user=user1)

        with patch.object(db, 'execute', wraps=db.execute) as execute_spy:
            first_user = await repo.first()
            assert first_user is not None
            stmt = execute_spy.call_args.args[0]
            assert 'LIMIT' in str(stmt)

        joined_user = await repo.first(filters={'id': user1.id}, relations={'joined': ['tokens']})
        assert joined_user is not None
        assert joined_user.id == user1.id
        assert len(joined_user.tokens) == 2

    async def test_get_paginated_list_with_joined_one_to_many_relations(
        self, db: AsyncSession, repo: StubRepository
    ) -> None:
        user1 = await UserFactory.create()
        user2 = await UserFactory.create()
        await TokenFactory.create_batch_async(3, user=user1)
        await TokenFactory.create_batch_async(2, user=user2)

        params_page_1 = ListParams(  # type: ignore[call-arg]
            sort=[SortParam(field='id', order=SortOrder.asc)],
            page=1,
            per_page=1,
        )
        page_1 = await repo.get_paginated_list(params=params_page_1, relations={'joined': ['tokens']})

        assert page_1.pagination.total == 2
        assert len(page_1.items) == 1
        assert page_1.items[0].id == user1.id
        assert len(page_1.items[0].tokens) == 3

        params_page_2 = ListParams(  # type: ignore[call-arg]
            sort=[SortParam(field='id', order=SortOrder.asc)],
            page=2,
            per_page=1,
        )
        page_2 = await repo.get_paginated_list(params=params_page_2, relations={'joined': ['tokens']})

        assert page_2.pagination.total == 2
        assert len(page_2.items) == 1
        assert page_2.items[0].id == user2.id
        assert len(page_2.items[0].tokens) == 2

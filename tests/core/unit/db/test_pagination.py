from unittest.mock import patch

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload

from app.core.db import ListParams, paginate
from app.modules.account import UserDTO
from app.modules.account.enums import UserStatus
from app.modules.account.models.user import User
from tests.factories.user import UserFactory
from tests.modules.account.factories.token import TokenFactory


class TestPaginate:
    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        TokenFactory._meta.sqlalchemy_session = db

    async def test_paginate_short_circuits_when_total_is_zero(self, db: AsyncSession) -> None:
        query = User.select_not_deleted().where(User.status_id == UserStatus.INACTIVE.value)
        params = ListParams(page=1, per_page=10)  # type: ignore[call-arg]

        with (
            patch.object(db, 'scalar', wraps=db.scalar) as scalar_spy,
            patch.object(db, 'execute', wraps=db.execute) as execute_spy,
        ):
            result = await paginate(db, query, params, order_by=[User.id.asc()])

        assert result.items == []
        assert result.pagination.total == 0
        assert result.pagination.page == 1
        assert result.pagination.per_page == 10
        assert scalar_spy.call_count == 1
        assert execute_spy.call_count == 0

    async def test_paginate_custom_query_with_options_and_schema(self, db: AsyncSession) -> None:
        active1 = await UserFactory.create(status_id=UserStatus.ACTIVE.value)
        active2 = await UserFactory.create(status_id=UserStatus.ACTIVE.value)
        await UserFactory.create(status_id=UserStatus.INACTIVE.value)
        await TokenFactory.create_batch_async(2, user=active1)
        await TokenFactory.create_batch_async(3, user=active2)

        query = User.select_not_deleted().where(User.status_id == UserStatus.ACTIVE.value)
        params = ListParams(page=1, per_page=2)  # type: ignore[call-arg]

        orm_result = await paginate(
            db,
            query,
            params,
            order_by=[User.id.asc()],
            options=[selectinload(User.tokens)],
        )
        assert orm_result.pagination.total == 2
        assert [u.id for u in orm_result.items] == [active1.id, active2.id]
        assert len(orm_result.items[0].tokens) == 2
        assert len(orm_result.items[1].tokens) == 3

        dto_result = (
            await paginate(
                db,
                query,
                ListParams(page=2, per_page=1),  # type: ignore[call-arg]
                order_by=[User.id.asc()],
            )
        ).to_schema(UserDTO)
        assert dto_result.pagination.total == 2
        assert len(dto_result.items) == 1
        assert isinstance(dto_result.items[0], UserDTO)
        assert dto_result.items[0].id == active2.id

    async def test_paginate_unique_deduplicates_joinedload_rows(self, db: AsyncSession) -> None:
        user1 = await UserFactory.create()
        user2 = await UserFactory.create()
        await TokenFactory.create_batch_async(3, user=user1)
        await TokenFactory.create_batch_async(2, user=user2)

        query = User.select_not_deleted()
        result = await paginate(
            db,
            query,
            ListParams(page=1, per_page=10),  # type: ignore[call-arg]
            order_by=[User.id.asc()],
            options=[joinedload(User.tokens)],
            unique=True,
        )

        assert result.pagination.total == 2
        assert [u.id for u in result.items] == [user1.id, user2.id]
        assert len(result.items[0].tokens) == 3
        assert len(result.items[1].tokens) == 2

        # Verify scalar select also works when filtered
        single = (
            await paginate(
                db,
                select(User).where(User.id == user1.id),
                ListParams(page=1, per_page=10),  # type: ignore[call-arg]
            )
        ).to_schema(UserDTO)
        assert single.pagination.total == 1
        assert single.items[0].id == user1.id

from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.account.enums import TokenType
from app.account.models.token import Token
from app.account.models.user import User
from app.account.repositories.token import TokenRepository
from app.account.schemas.token import TokenBase
from app.account.security import generate_token, verify_hash
from tests.account.factories.token import TokenFactory
from tests.factories.user import UserFactory


class TestTokenRepository:
    # Fixtures

    @pytest.fixture
    def repo(self, db: AsyncSession) -> TokenRepository:
        return TokenRepository(db=db, model=Token)

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        TokenFactory._meta.sqlalchemy_session = db

    # Tests

    async def test_upsert(self, db: AsyncSession, repo: TokenRepository) -> None:
        user = await UserFactory.create()

        # Can insert
        insert_data = TokenBase(
            token=generate_token(24),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            type_id=TokenType.REFRESH,
        )
        await repo.upsert(insert_data)
        await repo.commit()

        inserted = await db.get(Token, insert_data.token[:24])

        assert inserted
        assert inserted.user_id == user.id
        assert inserted.expires_at == insert_data.expires_at
        assert inserted.token == insert_data.token[:24]
        assert verify_hash(data=insert_data.token, hashed_data=inserted.hash)

        # Can update
        update_data = TokenBase(
            token=generate_token(24),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=3),
            type_id=TokenType.REFRESH,
        )
        await repo.upsert(data=update_data, model=inserted)
        await repo.commit()

        result = await db.execute(select(Token).where(Token.user_id == user.id))
        updated = result.scalars().all()

        assert len(updated) == 1
        assert updated[0]
        assert updated[0].user_id == user.id
        assert updated[0].expires_at == update_data.expires_at
        assert updated[0].token == update_data.token[:24]
        assert verify_hash(data=update_data.token, hashed_data=updated[0].hash)

    async def test_get_with_user(self, db: AsyncSession, repo: TokenRepository) -> None:
        token = await TokenFactory.create(user=await UserFactory.create())

        retrieved = await repo.get_with_user(token.token, TokenType.REFRESH)

        assert retrieved
        assert isinstance(retrieved.user, User)
        assert retrieved.user.id == token.user_id

        wrong_type = await repo.get_with_user(token.token, TokenType.VERIFICATION)
        assert wrong_type is None

    async def test_delete_by_user_id(self, db: AsyncSession, repo: TokenRepository) -> None:
        user = await UserFactory.create()
        await TokenFactory.create(user=user, type_id=TokenType.REFRESH)
        await TokenFactory.create(user=user, type_id=TokenType.VERIFICATION)

        result = await db.execute(select(count()).select_from(Token).where(Token.user_id == user.id))
        assert result.scalar_one() == 2

        await repo.delete_by_user_id(user.id, token_type=TokenType.VERIFICATION)

        result = await db.execute(select(count()).select_from(Token).where(Token.user_id == user.id))
        assert result.scalar_one() == 1

        await repo.delete_by_user_id(user.id)

        result = await db.execute(select(count()).select_from(Token).where(Token.user_id == user.id))
        assert result.scalar_one() == 0

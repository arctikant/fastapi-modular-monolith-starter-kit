from datetime import UTC, datetime, timedelta

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.functions import count

from app.modules.account.enums import TokenType
from app.modules.account.models.token import Token
from app.modules.account.models.user import User
from app.modules.account.repositories.token import TokenRepository
from app.modules.account.schemas.token import TokenBase
from app.modules.account.security import generate_token, verify_token_hash
from tests.factories.user import UserFactory
from tests.modules.account.factories.token import TokenFactory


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

    async def test_create_token_supports_multiple_refresh_tokens(self, db: AsyncSession, repo: TokenRepository) -> None:
        user = await UserFactory.create()

        first_data = TokenBase(
            token=generate_token(24),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=1),
            type_id=TokenType.REFRESH,
        )
        second_data = TokenBase(
            token=generate_token(24),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(days=2),
            type_id=TokenType.REFRESH,
        )
        repo.create_token(first_data)
        repo.create_token(second_data)
        await repo.commit()

        result = await db.execute(
            select(Token).where(Token.user_id == user.id, Token.type_id == TokenType.REFRESH.value)
        )
        tokens = result.scalars().all()

        assert len(tokens) == 2
        stored_by_prefix = {t.token: t for t in tokens}
        assert first_data.token[:24] in stored_by_prefix
        assert second_data.token[:24] in stored_by_prefix
        assert verify_token_hash(first_data.token, stored_by_prefix[first_data.token[:24]].hash)
        assert verify_token_hash(second_data.token, stored_by_prefix[second_data.token[:24]].hash)

    async def test_replace_for_user(self, db: AsyncSession, repo: TokenRepository) -> None:
        user = await UserFactory.create()
        await TokenFactory.create(user=user, type_id=TokenType.REFRESH)

        first_verification = TokenBase(
            token=generate_token(24),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(hours=1),
            type_id=TokenType.VERIFICATION,
        )
        await repo.replace_for_user(first_verification)
        await repo.commit()

        second_verification = TokenBase(
            token=generate_token(24),
            user_id=user.id,
            expires_at=datetime.now(UTC) + timedelta(hours=2),
            type_id=TokenType.VERIFICATION,
        )
        await repo.replace_for_user(second_verification)
        await repo.commit()

        verification_rows = (
            (
                await db.execute(
                    select(Token).where(Token.user_id == user.id, Token.type_id == TokenType.VERIFICATION.value)
                )
            )
            .scalars()
            .all()
        )
        assert len(verification_rows) == 1
        assert verification_rows[0].token == second_verification.token[:24]
        assert verify_token_hash(second_verification.token, verification_rows[0].hash)

        refresh_count = await db.scalar(
            select(count()).select_from(Token).where(Token.user_id == user.id, Token.type_id == TokenType.REFRESH.value)
        )
        assert refresh_count == 1

    async def test_get_by_token(self, db: AsyncSession, repo: TokenRepository) -> None:
        token = await TokenFactory.create(user=await UserFactory.create(), type_id=TokenType.REFRESH)

        retrieved = await repo.get_by_token(token.token, TokenType.REFRESH)
        assert retrieved and retrieved.id == token.id

        wrong_type = await repo.get_by_token(token.token, TokenType.VERIFICATION)
        assert wrong_type is None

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

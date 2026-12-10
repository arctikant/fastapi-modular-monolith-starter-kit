from sqlalchemy import delete, select
from sqlalchemy.orm import selectinload

from app.account.enums import TokenType
from app.account.models.token import Token
from app.account.schemas.token import (
    TokenBase,
    TokenCreate,
    TokenUpdate,
)
from app.account.security import generate_hash
from app.core.db import BaseRepository


class TokenRepository(BaseRepository[Token, TokenCreate, TokenUpdate]):
    async def upsert(self, data: TokenBase, model: Token | None = None) -> Token:
        if not model:
            result = await self._db.execute(
                select(Token).where(
                    Token.user_id == data.user_id,
                    Token.type_id == data.type_id,
                )
            )
            model = result.scalars().first()

        if model:
            return self.update(
                model=model,
                data=TokenUpdate(
                    token=self._get_prefix(data.token),
                    hash=generate_hash(data.token),
                    expires_at=data.expires_at,
                    type_id=data.type_id,
                ),
            )
        else:
            return self.create(
                data=TokenCreate(
                    token=self._get_prefix(data.token),
                    hash=generate_hash(data.token),
                    expires_at=data.expires_at,
                    user_id=data.user_id,
                    type_id=data.type_id,
                ),
            )

    async def get_with_user(self, token: str, token_type: TokenType) -> Token | None:
        result = await self._db.execute(
            select(Token)
            .options(selectinload(Token.user))
            .where(
                Token.token == self._get_prefix(token),
                Token.type_id == token_type.value,
            )
        )
        return result.unique().scalar_one_or_none()

    async def delete_by_user_id(self, user_id: int, token_type: TokenType | None = None) -> None:
        stmt = delete(Token).where(Token.user_id == user_id)

        if token_type:
            stmt = stmt.where(Token.type_id == token_type.value)

        await self._db.execute(stmt)

    def _get_prefix(self, token: str) -> str:
        return token[:24]

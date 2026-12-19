from app.core.db import BaseRepository
from app.modules.account.models.user import User
from app.modules.account.schemas.user import UserCreate, UserUpdate


class UserRepository(BaseRepository[User, UserCreate, UserUpdate]):
    async def get_by_email(self, email: str) -> User | None:
        result = await self._db.execute(User.select_not_deleted().where(User.email == email))
        return result.scalars().first()

    async def get_by_pending_email(self, pending_email: str) -> User | None:
        result = await self._db.execute(User.select_not_deleted().where(User.pending_email == pending_email))
        return result.scalars().first()

    async def get_by_username(self, username: str) -> User | None:
        result = await self._db.execute(User.select_not_deleted().where(User.username == username))
        return result.scalars().first()

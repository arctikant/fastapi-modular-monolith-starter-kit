from app.account.models.user import User
from app.account.schemas.user import UserCreate, UserUpdate
from app.account.security import generate_hash, verify_hash
from app.core.db import BaseRepository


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

    def create(self, data: UserCreate) -> User:
        modified = data.model_copy()

        modified.password_hash = generate_hash(data.password)
        modified.password = None

        return super().create(modified)

    def update(self, model: User, data: UserUpdate) -> User:
        modified = data.model_copy()
        modified.current_password = None

        if modified.password:
            modified.password_hash = generate_hash(modified.password)
            modified.password = None

        user = super().update(model=model, data=modified)
        if 'pending_email' in data.model_fields_set:
            user.pending_email = data.pending_email
        return user

    async def authenticate(self, email: str, password: str) -> User | None:
        user = await self.get_by_email(email)
        if not user:
            return None

        if not verify_hash(data=password, hashed_data=user.password_hash):
            return None

        return user

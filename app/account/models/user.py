from sqlalchemy import SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.account.enums import UserStatus
from app.core.db import BaseModel, SoftDeleteMixin

__all__ = ['User', 'UserStatus']


class User(BaseModel, SoftDeleteMixin):
    __tablename__ = 'account_users'

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64), index=True, unique=True)
    email: Mapped[str] = mapped_column(String(120), index=True, unique=True)
    pending_email: Mapped[str | None] = mapped_column(String(120), index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(256))
    status_id: Mapped[int] = mapped_column(SmallInteger, index=True, default=UserStatus.NOT_VERIFIED.value)

    tokens: Mapped[list['Token']] = relationship(back_populates='user')  # type: ignore # noqa: F821

    def is_active(self) -> bool:
        return self.status_id == UserStatus.ACTIVE.value

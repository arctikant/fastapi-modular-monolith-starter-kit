from sqlalchemy import Index, SmallInteger, String, text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import BaseModel, SoftDeleteMixin
from app.modules.account.enums import UserStatus

__all__ = ['User', 'UserStatus']


class User(BaseModel, SoftDeleteMixin):
    __tablename__ = 'account_users'
    __table_args__ = (
        Index('uq_account_users_email_active', 'email', unique=True, postgresql_where=text('deleted_at IS NULL')),
        Index('uq_account_users_username_active', 'username', unique=True, postgresql_where=text('deleted_at IS NULL')),
    )

    id: Mapped[int] = mapped_column(primary_key=True)
    username: Mapped[str] = mapped_column(String(64))
    email: Mapped[str] = mapped_column(String(120))
    pending_email: Mapped[str | None] = mapped_column(String(120), index=True, nullable=True)
    password_hash: Mapped[str | None] = mapped_column(String(256))
    status_id: Mapped[int] = mapped_column(SmallInteger, index=True, default=UserStatus.NOT_VERIFIED.value)

    tokens: Mapped[list['Token']] = relationship(back_populates='user')  # type: ignore # noqa: F821

    def is_active(self) -> bool:
        return self.status_id == UserStatus.ACTIVE.value

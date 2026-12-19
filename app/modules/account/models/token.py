from datetime import UTC, datetime

from sqlalchemy import BigInteger, DateTime, ForeignKey, SmallInteger, String
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import BaseModel
from app.modules.account.security import verify_token_hash


class Token(BaseModel):
    __tablename__ = 'account_tokens'

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    token: Mapped[str] = mapped_column(String(24), unique=True, index=True, nullable=False)
    hash: Mapped[str] = mapped_column(String(255))
    user_id: Mapped[int] = mapped_column(ForeignKey('account_users.id'), index=True)
    type_id: Mapped[int] = mapped_column(SmallInteger, index=True)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), index=True)

    user: Mapped['User'] = relationship(back_populates='tokens')  # type: ignore # noqa: F821

    def is_expired(self) -> bool:
        return self.expires_at < datetime.now(UTC)

    def verify(self, token: str) -> bool:
        return verify_token_hash(token, self.hash)

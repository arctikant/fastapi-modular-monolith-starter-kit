from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, ForeignKey, Index, SmallInteger
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.db import BaseModel
from app.core.jobs.enums import JobStatus


class Job(BaseModel):
    __tablename__ = 'core_jobs'
    __table_args__ = (Index('ix_core_jobs_user_type_status', 'user_id', 'type_id', 'status_id'),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    external_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        unique=True,
        index=True,
        nullable=False,
        default=uuid4,
    )
    user_id: Mapped[int] = mapped_column(ForeignKey('account_users.id'), index=True, nullable=False)
    type_id: Mapped[int] = mapped_column(SmallInteger, index=True, nullable=False)
    status_id: Mapped[int] = mapped_column(
        SmallInteger,
        index=True,
        nullable=False,
        default=JobStatus.PENDING.value,
        server_default='1',
    )
    meta: Mapped[dict[str, Any]] = mapped_column(
        JSONB,
        nullable=False,
        default=dict,
        server_default='{}',
    )
    started_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    finished_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped['User'] = relationship()  # type: ignore # noqa: F821

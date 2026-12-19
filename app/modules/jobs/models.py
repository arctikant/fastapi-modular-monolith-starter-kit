from datetime import datetime
from typing import Any
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, Index, SmallInteger
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import BaseModel
from app.modules.jobs.enums import JobStatus


class Job(BaseModel):
    __tablename__ = 'jobs_tasks'
    __table_args__ = (Index('ix_jobs_tasks_user_type_status', 'user_id', 'type_id', 'status_id'),)

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    external_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        unique=True,
        index=True,
        nullable=False,
        default=uuid4,
    )
    user_id: Mapped[int] = mapped_column(index=True, nullable=False)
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

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, DateTime, Index, SmallInteger, String
from sqlalchemy.dialects.postgresql import UUID as PG_UUID
from sqlalchemy.orm import Mapped, mapped_column

from app.core.db import BaseModel
from app.modules.files.enums import FileStatus


class StorageFile(BaseModel):
    __tablename__ = 'files_storage_files'
    __table_args__ = (
        Index('ix_files_storage_files_user_type_status', 'user_id', 'type_id', 'status_id'),
        Index('ix_files_storage_files_cleanup', 'status_id', 'expires_at', 'created_at'),
    )

    id: Mapped[int] = mapped_column(BigInteger, primary_key=True, autoincrement=True)
    external_id: Mapped[UUID] = mapped_column(
        PG_UUID(as_uuid=True),
        unique=True,
        index=True,
        nullable=False,
        default=uuid4,
    )
    user_id: Mapped[int] = mapped_column(index=True, nullable=False)
    bucket: Mapped[str] = mapped_column(String(63), nullable=False)
    path: Mapped[str] = mapped_column(String(512), nullable=False)
    original_name: Mapped[str] = mapped_column(String(255), nullable=False)
    content_type: Mapped[str] = mapped_column(String(127), nullable=False)
    size_bytes: Mapped[int] = mapped_column(BigInteger, nullable=False)
    type_id: Mapped[int] = mapped_column(SmallInteger, index=True, nullable=False)
    status_id: Mapped[int] = mapped_column(
        SmallInteger,
        index=True,
        nullable=False,
        default=FileStatus.INIT.value,
        server_default='1',
    )
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), index=True, nullable=True)

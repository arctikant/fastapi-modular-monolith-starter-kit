from collections.abc import Sequence
from datetime import datetime
from typing import Any, cast
from uuid import UUID

from sqlalchemy import and_, delete, or_, select
from sqlalchemy.engine import CursorResult
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import BaseRepository
from app.modules.files.enums import FileStatus
from app.modules.files.models import StorageFile
from app.modules.files.schemas import StorageFileCreate, StorageFileUpdate


class FileRepository(BaseRepository[StorageFile, StorageFileCreate, StorageFileUpdate]):
    def __init__(self, db: AsyncSession, model: type[StorageFile] = StorageFile):
        super().__init__(db=db, model=model)

    async def get_by_external_id(self, external_id: UUID, user_id: int | None = None) -> StorageFile | None:
        query = select(self._model).where(self._model.external_id == external_id)
        if user_id is not None:
            query = query.where(self._model.user_id == user_id)
        result = await self._db.execute(query)
        return result.scalars().first()

    async def get_expired_or_stale_init(
        self,
        now: datetime,
        stale_init_before: datetime,
        limit: int = 500,
        after_id: int = 0,
    ) -> list[StorageFile]:
        query = (
            select(self._model)
            .where(
                self._model.id > after_id,
                or_(
                    and_(self._model.expires_at.is_not(None), self._model.expires_at <= now),
                    and_(
                        self._model.status_id == FileStatus.INIT.value,
                        self._model.created_at <= stale_init_before,
                    ),
                ),
            )
            .order_by(self._model.id.asc())
            .limit(limit)
        )
        result = await self._db.execute(query)
        return list(result.scalars().all())

    async def delete_by_ids(self, ids: Sequence[int]) -> int:
        if not ids:
            return 0
        result = cast(
            CursorResult[Any], await self._db.execute(delete(self._model).where(self._model.id.in_(list(ids))))
        )
        return int(result.rowcount or 0)

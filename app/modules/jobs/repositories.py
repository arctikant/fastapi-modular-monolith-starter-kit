from collections.abc import Sequence
from datetime import datetime
from typing import Any
from uuid import UUID

from sqlalchemy import cast, func, select, update
from sqlalchemy.dialects.postgresql import JSONB
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import BaseRepository
from app.modules.jobs.enums import JobStatus
from app.modules.jobs.models import Job
from app.modules.jobs.schemas import JobCreate, JobUpdate


class JobRepository(BaseRepository[Job, JobCreate, JobUpdate]):
    def __init__(self, db: AsyncSession, model: type[Job] = Job):
        super().__init__(db=db, model=model)

    async def get_by_external_id(self, external_id: UUID, user_id: int | None = None) -> Job | None:
        query = select(self._model).where(self._model.external_id == external_id)
        if user_id is not None:
            query = query.where(self._model.user_id == user_id)
        result = await self._db.execute(query)
        return result.scalars().first()

    async def get_active_for_user(
        self,
        user_id: int,
        type_id: int | Sequence[int],
        meta_filters: dict[str, Any] | None = None,
    ) -> Job | None:
        if isinstance(type_id, Sequence):
            type_vals = [int(t) for t in type_id]
            if not type_vals:
                return None
            type_condition = self._model.type_id.in_(type_vals)
        else:
            type_condition = self._model.type_id == int(type_id)

        query = select(self._model).where(
            self._model.user_id == user_id,
            type_condition,
            self._model.status_id.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]),
        )
        if meta_filters:
            query = query.where(self._model.meta.contains(meta_filters))
        query = query.order_by(self._model.id.desc())
        result = await self._db.execute(query)
        return result.scalars().first()

    async def count_active_for_user(self, user_id: int, type_id: int) -> int:
        query = select(func.count(self._model.id)).where(
            self._model.user_id == user_id,
            self._model.type_id == int(type_id),
            self._model.status_id.in_([JobStatus.PENDING.value, JobStatus.RUNNING.value]),
        )
        result = await self._db.execute(query)
        return int(result.scalar_one() or 0)

    async def patch_job(
        self,
        job_id: int,
        status_id: JobStatus | int | None = None,
        meta_patch: dict[str, Any] | None = None,
        started_at: datetime | None = None,
        finished_at: datetime | None = None,
    ) -> Job | None:
        values_to_update: dict[str, Any] = {'updated_at': func.now()}
        if status_id is not None:
            values_to_update['status_id'] = status_id.value if isinstance(status_id, JobStatus) else int(status_id)
        if started_at is not None:
            values_to_update['started_at'] = started_at
        if finished_at is not None:
            values_to_update['finished_at'] = finished_at
        if meta_patch is not None:
            values_to_update['meta'] = self._model.meta.op('||')(cast(meta_patch, JSONB))

        stmt = (
            update(self._model)
            .where(self._model.id == job_id)
            .values(**values_to_update)
            .returning(self._model)
            .execution_options(populate_existing=True)
        )
        result = await self._db.execute(stmt)
        return result.scalars().first()

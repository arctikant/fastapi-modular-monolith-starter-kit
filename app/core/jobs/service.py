from collections.abc import Sequence
from datetime import UTC, datetime
from enum import StrEnum
from typing import Any
from uuid import UUID

from app.core.api import ErrorKey, JobErrorKey, NotFoundException
from app.core.jobs.enums import JobStatus
from app.core.jobs.models import Job
from app.core.jobs.repository import JobRepository
from app.core.jobs.schemas import JobCreate
from app.core.services.queue.base_service import QueueServiceInterface
from app.core.services.queue.base_task import BaseTask


class JobService:
    def __init__(
        self,
        job_repo: JobRepository,
        queue_service: QueueServiceInterface | None = None,
    ) -> None:
        self._job_repo = job_repo
        self._queue_service = queue_service

    async def create_job(
        self,
        user_id: int,
        type_id: int,
        meta: dict[str, Any] | None = None,
    ) -> Job:
        job = self._job_repo.create(
            JobCreate(
                user_id=user_id,
                type_id=type_id,
                status_id=JobStatus.PENDING,
                meta=meta or {},
            )
        )
        await self._job_repo.commit()
        await self._job_repo.refresh(job)
        return job

    async def start_job(
        self,
        user_id: int,
        type_id: int,
        task: type[BaseTask],
        meta: dict[str, Any] | None = None,
        task_data: dict[str, Any] | None = None,
    ) -> Job:
        """Create a PENDING job and enqueue its background task, marking FAILED on enqueue errors."""
        if self._queue_service is None:
            raise RuntimeError('Queue service is required to start background jobs.')

        job = await self.create_job(
            user_id=user_id,
            type_id=type_id,
            meta=meta,
        )
        try:
            await self._queue_service.push(
                task=task,
                data={**(task_data or {}), 'job_id': job.id},
            )
        except Exception:
            await self.mark_failed(
                job.id,
                error='Failed to enqueue background task.',
                error_key=JobErrorKey.ENQUEUE_FAILED,
            )
            raise

        return job

    async def get(self, job_id: int) -> Job | None:
        return await self._job_repo.get(job_id)

    async def get_by_external_id(self, external_id: UUID, user_id: int) -> Job:
        job = await self._job_repo.get_by_external_id(external_id=external_id, user_id=user_id)
        if not job:
            raise NotFoundException('Job not found', error_key=ErrorKey.JOB_NOT_FOUND)
        return job

    async def get_active_for_user(
        self,
        user_id: int,
        type_id: int | Sequence[int],
        meta_filters: dict[str, Any] | None = None,
    ) -> Job | None:
        return await self._job_repo.get_active_for_user(
            user_id=user_id,
            type_id=type_id,
            meta_filters=meta_filters,
        )

    async def count_active_for_user(self, user_id: int, type_id: int) -> int:
        return await self._job_repo.count_active_for_user(user_id=user_id, type_id=type_id)

    async def mark_running(
        self,
        job_id: int,
        meta_patch: dict[str, Any] | None = None,
    ) -> Job | None:
        job = await self._job_repo.patch_job(
            job_id=job_id,
            status_id=JobStatus.RUNNING,
            started_at=datetime.now(UTC),
            meta_patch=meta_patch,
        )
        await self._job_repo.commit()
        return job

    async def update_progress(
        self,
        job_id: int,
        meta_patch: dict[str, Any],
    ) -> Job | None:
        job = await self._job_repo.patch_job(
            job_id=job_id,
            meta_patch=meta_patch,
        )
        await self._job_repo.commit()
        return job

    async def mark_completed(
        self,
        job_id: int,
        meta_patch: dict[str, Any] | None = None,
    ) -> Job | None:
        job = await self._job_repo.patch_job(
            job_id=job_id,
            status_id=JobStatus.COMPLETED,
            finished_at=datetime.now(UTC),
            meta_patch=meta_patch,
        )
        await self._job_repo.commit()
        return job

    async def mark_failed(
        self,
        job_id: int,
        error: str,
        meta_patch: dict[str, Any] | None = None,
        *,
        error_key: JobErrorKey | StrEnum | str | None = None,
        error_params: dict[str, str | int] | None = None,
    ) -> Job | None:
        patch: dict[str, Any] = {'error': error}
        if error_key is not None:
            patch['error_key'] = error_key.value if isinstance(error_key, StrEnum) else error_key
        if error_params is not None:
            patch['error_params'] = error_params
        if meta_patch:
            patch.update(meta_patch)
        job = await self._job_repo.patch_job(
            job_id=job_id,
            status_id=JobStatus.FAILED,
            finished_at=datetime.now(UTC),
            meta_patch=patch,
        )
        await self._job_repo.commit()
        return job

    async def mark_cancelled(
        self,
        job_id: int,
        meta_patch: dict[str, Any] | None = None,
    ) -> Job | None:
        job = await self._job_repo.patch_job(
            job_id=job_id,
            status_id=JobStatus.CANCELLED,
            finished_at=datetime.now(UTC),
            meta_patch=meta_patch,
        )
        await self._job_repo.commit()
        return job

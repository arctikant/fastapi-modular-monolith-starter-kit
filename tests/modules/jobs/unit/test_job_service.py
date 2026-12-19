from enum import IntEnum, StrEnum
from unittest.mock import AsyncMock
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api import NotFoundException
from app.modules.jobs.deps import build_job_service
from app.modules.jobs.enums import JobErrorKey, JobStatus
from app.modules.jobs.models import Job
from app.modules.jobs.repositories import JobRepository
from app.modules.jobs.services import JobService
from tests.factories.job import JobFactory
from tests.factories.user import UserFactory


class SampleJobType(IntEnum):
    EXPORT = 1
    IMPORT = 2


class CustomJobErrorKey(StrEnum):
    TIMEOUT = 'timeout'


class TestJobService:
    @pytest.fixture
    def service(self, db: AsyncSession) -> JobService:
        repo = JobRepository(db=db, model=Job)
        return JobService(job_repo=repo)

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        JobFactory._meta.sqlalchemy_session = db

    async def test_create_and_lifecycle_transitions(self, service: JobService) -> None:
        user = await UserFactory.create()

        # Create
        job = await service.create_job(
            user_id=user.id,
            type_id=SampleJobType.EXPORT,
            meta={'resource_id': 99, 'total': 10},
        )
        assert job.id is not None
        assert job.external_id is not None
        assert job.status_id == JobStatus.PENDING.value
        assert job.started_at is None
        assert job.finished_at is None
        assert job.meta['total'] == 10

        # Mark Running
        running = await service.mark_running(job.id, meta_patch={'processed': 0})
        assert running is not None
        assert running.status_id == JobStatus.RUNNING.value
        assert running.started_at is not None
        assert running.meta['processed'] == 0

        # Update Progress
        progress = await service.update_progress(job.id, meta_patch={'processed': 5, 'succeeded': 5})
        assert progress is not None
        assert progress.status_id == JobStatus.RUNNING.value
        assert progress.meta['processed'] == 5
        assert progress.meta['succeeded'] == 5
        assert progress.meta['resource_id'] == 99

        # Mark Completed
        completed = await service.mark_completed(job.id, meta_patch={'processed': 10, 'succeeded': 10})
        assert completed is not None
        assert completed.status_id == JobStatus.COMPLETED.value
        assert completed.finished_at is not None
        assert completed.meta['processed'] == 10

    async def test_mark_failed(self, service: JobService) -> None:
        user = await UserFactory.create()
        job = await service.create_job(
            user_id=user.id,
            type_id=SampleJobType.EXPORT,
            meta={'resource_id': 1},
        )

        failed = await service.mark_failed(job.id, error='Fatal network error')
        assert failed is not None
        assert failed.status_id == JobStatus.FAILED.value
        assert failed.finished_at is not None
        assert failed.meta['error'] == 'Fatal network error'

        failed_with_enum = await service.mark_failed(
            job.id,
            error='Enqueue failed',
            error_key=JobErrorKey.ENQUEUE_FAILED,
            error_params={'retry_count': 3},
        )
        assert failed_with_enum is not None
        assert JobErrorKey.ENQUEUE_FAILED.value == 'job.enqueue_failed'
        assert failed_with_enum.meta['error_key'] == JobErrorKey.ENQUEUE_FAILED.value
        assert failed_with_enum.meta['error_params'] == {'retry_count': 3}

        failed_with_custom_enum = await service.mark_failed(
            job.id,
            error='Timed out',
            error_key=CustomJobErrorKey.TIMEOUT,
        )
        assert failed_with_custom_enum is not None
        assert failed_with_custom_enum.meta['error_key'] == 'timeout'

        failed_with_str = await service.mark_failed(
            job.id,
            error='Custom failure',
            error_key='custom_error',
        )
        assert failed_with_str is not None
        assert failed_with_str.meta['error_key'] == 'custom_error'

    async def test_mark_cancelled(self, service: JobService) -> None:
        user = await UserFactory.create()
        job = await service.create_job(
            user_id=user.id,
            type_id=SampleJobType.EXPORT,
        )

        cancelled = await service.mark_cancelled(job.id)
        assert cancelled is not None
        assert cancelled.status_id == JobStatus.CANCELLED.value
        assert cancelled.finished_at is not None

    async def test_get_by_external_id(self, service: JobService) -> None:
        user = await UserFactory.create()
        job = await service.create_job(user_id=user.id, type_id=SampleJobType.EXPORT)

        # Success
        found = await service.get_by_external_id(job.external_id, user.id)
        assert found.id == job.id

        # Other user raises 404
        other_user = await UserFactory.create()
        with pytest.raises(NotFoundException) as exc_info:
            await service.get_by_external_id(job.external_id, other_user.id)
        assert exc_info.value.status_code == 404
        assert exc_info.value.error_key == JobErrorKey.NOT_FOUND.value

        # Non-existent external_id raises 404
        with pytest.raises(NotFoundException) as exc_info:
            await service.get_by_external_id(uuid4(), user.id)
        assert exc_info.value.status_code == 404
        assert exc_info.value.error_key == JobErrorKey.NOT_FOUND.value

    async def test_build_job_service_factory(self, db: AsyncSession) -> None:
        service = build_job_service(db)
        user = await UserFactory.create()
        job = await service.create_job(user_id=user.id, type_id=SampleJobType.EXPORT)
        assert job.id is not None

    async def test_get_active_for_user_sequence_and_count(self, service: JobService) -> None:
        user = await UserFactory.create()
        job = await service.create_job(
            user_id=user.id,
            type_id=SampleJobType.IMPORT,
            meta={'resource_id': 42},
        )

        active = await service.get_active_for_user(
            user.id,
            [SampleJobType.EXPORT, SampleJobType.IMPORT],
            meta_filters={'resource_id': 42},
        )
        assert active is not None
        assert active.id == job.id
        assert await service.count_active_for_user(user.id, SampleJobType.IMPORT) == 1

    async def test_start_job_creates_and_enqueues_task(self, db: AsyncSession, service: JobService) -> None:
        enqueue = AsyncMock()
        user = await UserFactory.create()

        job = await service.start_job(
            user_id=user.id,
            type_id=SampleJobType.IMPORT,
            enqueue=enqueue,
            meta={'resource_id': 7},
        )

        assert job.status_id == JobStatus.PENDING.value
        assert job.meta == {'resource_id': 7}
        enqueue.assert_awaited_once_with(job.id)

    async def test_start_job_marks_failed_when_enqueue_fails(self, db: AsyncSession, service: JobService) -> None:
        enqueue = AsyncMock(side_effect=RuntimeError('Redis unavailable'))
        user = await UserFactory.create()

        with pytest.raises(RuntimeError, match='Redis unavailable'):
            await service.start_job(
                user_id=user.id,
                type_id=SampleJobType.EXPORT,
                enqueue=enqueue,
                meta={'resource_id': 9},
            )

        persisted = await db.scalar(select(Job).where(Job.user_id == user.id))
        assert persisted is not None
        assert persisted.status_id == JobStatus.FAILED.value
        assert persisted.finished_at is not None
        assert persisted.meta.get('error') == 'Failed to enqueue background task.'
        assert persisted.meta.get('error_key') == JobErrorKey.ENQUEUE_FAILED.value

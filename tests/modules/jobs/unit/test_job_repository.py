from enum import IntEnum

import pytest
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.jobs.enums import JobStatus
from app.modules.jobs.models import Job
from app.modules.jobs.repositories import JobRepository
from app.modules.jobs.schemas import JobCreate
from tests.factories.job import JobFactory
from tests.factories.user import UserFactory


class SampleJobType(IntEnum):
    EXPORT = 1
    IMPORT = 2


class TestJobRepository:
    @pytest.fixture
    def repo(self, db: AsyncSession) -> JobRepository:
        return JobRepository(db=db, model=Job)

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        JobFactory._meta.sqlalchemy_session = db

    async def test_create_and_get_by_external_id(self, repo: JobRepository) -> None:
        user = await UserFactory.create()
        created = repo.create(
            JobCreate(
                user_id=user.id,
                type_id=SampleJobType.EXPORT,
                status_id=JobStatus.PENDING,
                meta={'resource_id': 42},
            )
        )
        await repo.commit()
        await repo.refresh(created)

        # Get by external_id without user_id
        fetched = await repo.get_by_external_id(created.external_id)
        assert fetched is not None
        assert fetched.id == created.id
        assert fetched.user_id == user.id
        assert fetched.meta == {'resource_id': 42}

        # Get by external_id with correct user_id
        fetched_with_user = await repo.get_by_external_id(created.external_id, user_id=user.id)
        assert fetched_with_user is not None
        assert fetched_with_user.id == created.id

        # Get by external_id with wrong user_id
        other_user = await UserFactory.create()
        fetched_wrong_user = await repo.get_by_external_id(created.external_id, user_id=other_user.id)
        assert fetched_wrong_user is None

    async def test_get_active_for_user(self, repo: JobRepository) -> None:
        user = await UserFactory.create()

        # No active jobs initially
        active = await repo.get_active_for_user(user.id, SampleJobType.EXPORT)
        assert active is None

        # Create a COMPLETED job
        await JobFactory.create(
            user_id=user.id,
            type_id=SampleJobType.EXPORT.value,
            status_id=JobStatus.COMPLETED.value,
            meta={'resource_id': 1},
        )
        active = await repo.get_active_for_user(user.id, SampleJobType.EXPORT)
        assert active is None

        # Create a RUNNING job for resource 1
        job1 = await JobFactory.create(
            user_id=user.id,
            type_id=SampleJobType.EXPORT.value,
            status_id=JobStatus.RUNNING.value,
            meta={'resource_id': 1},
        )

        active = await repo.get_active_for_user(user.id, SampleJobType.EXPORT)
        assert active is not None
        assert active.id == job1.id

        # Filter by meta_filters
        active_resource1 = await repo.get_active_for_user(
            user.id,
            SampleJobType.EXPORT,
            meta_filters={'resource_id': 1},
        )
        assert active_resource1 is not None
        assert active_resource1.id == job1.id

        active_resource2 = await repo.get_active_for_user(
            user.id,
            SampleJobType.EXPORT,
            meta_filters={'resource_id': 2},
        )
        assert active_resource2 is None

    async def test_patch_job_merges_meta_atomically(self, repo: JobRepository) -> None:
        user = await UserFactory.create()
        job = await JobFactory.create(
            user_id=user.id,
            type_id=SampleJobType.EXPORT.value,
            status_id=JobStatus.PENDING.value,
            meta={'resource_id': 10, 'total': 20, 'processed': 0},
        )

        # Patch status and partial meta
        patched = await repo.patch_job(
            job_id=job.id,
            status_id=JobStatus.RUNNING,
            meta_patch={'processed': 5, 'succeeded': 4},
        )
        await repo.commit()

        assert patched is not None
        assert patched.status_id == JobStatus.RUNNING.value
        # resource_id and total preserved, processed updated, succeeded added
        assert patched.meta == {
            'resource_id': 10,
            'total': 20,
            'processed': 5,
            'succeeded': 4,
        }

        # Second patch adding another key
        patched2 = await repo.patch_job(
            job_id=job.id,
            meta_patch={'processed': 10, 'failed': 1},
        )
        await repo.commit()

        assert patched2 is not None
        assert patched2.meta == {
            'resource_id': 10,
            'total': 20,
            'processed': 10,
            'succeeded': 4,
            'failed': 1,
        }

    async def test_get_active_for_user_supports_multiple_types_and_count(self, repo: JobRepository) -> None:
        user = await UserFactory.create()
        import_job = await JobFactory.create(
            user_id=user.id,
            type_id=SampleJobType.IMPORT.value,
            status_id=JobStatus.PENDING.value,
            meta={'resource_id': 7},
        )
        await JobFactory.create(
            user_id=user.id,
            type_id=SampleJobType.IMPORT.value,
            status_id=JobStatus.RUNNING.value,
            meta={'resource_id': 8},
        )
        await JobFactory.create(
            user_id=user.id,
            type_id=SampleJobType.IMPORT.value,
            status_id=JobStatus.COMPLETED.value,
            meta={'resource_id': 9},
        )

        found = await repo.get_active_for_user(
            user.id,
            [SampleJobType.EXPORT, SampleJobType.IMPORT],
            meta_filters={'resource_id': 7},
        )
        assert found is not None
        assert found.id == import_job.id
        assert await repo.get_active_for_user(user.id, []) is None
        assert await repo.count_active_for_user(user.id, SampleJobType.IMPORT) == 2
        assert await repo.count_active_for_user(user.id, SampleJobType.EXPORT) == 0

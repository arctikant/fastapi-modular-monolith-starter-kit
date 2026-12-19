from datetime import UTC, datetime, timedelta
from uuid import uuid4

import pytest
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.modules.files.enums import FileStatus
from app.modules.files.models import StorageFile
from app.modules.files.repositories import FileRepository
from app.modules.files.schemas import StorageFileCreate
from tests.factories.file import StorageFileFactory
from tests.factories.user import UserFactory


class TestFileRepository:
    @pytest.fixture
    def repo(self, db: AsyncSession) -> FileRepository:
        return FileRepository(db=db, model=StorageFile)

    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        StorageFileFactory._meta.sqlalchemy_session = db

    async def test_create_and_get_by_external_id(self, repo: FileRepository) -> None:
        user = await UserFactory.create()
        other_user = await UserFactory.create()

        created = repo.create(
            StorageFileCreate(
                user_id=user.id,
                bucket='temp-upload',
                path=f'uploads/{user.id}/doc.pdf',
                original_name='doc.pdf',
                content_type='application/pdf',
                size_bytes=2048,
                type_id=1,
                status_id=FileStatus.INIT,
            )
        )
        await repo.commit()
        await repo.refresh(created)

        fetched = await repo.get_by_external_id(created.external_id)
        assert fetched is not None
        assert fetched.id == created.id
        assert fetched.user_id == user.id

        fetched_owner = await repo.get_by_external_id(created.external_id, user_id=user.id)
        assert fetched_owner is not None
        assert fetched_owner.id == created.id

        assert await repo.get_by_external_id(created.external_id, user_id=other_user.id) is None
        assert await repo.get_by_external_id(uuid4()) is None

    async def test_get_expired_or_stale_init_and_keyset_pagination(self, repo: FileRepository) -> None:
        user = await UserFactory.create()
        now = datetime(2026, 12, 11, 12, 0, 0, tzinfo=UTC)
        stale_init_before = now - timedelta(hours=24)

        expired_success = await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.SUCCESS.value,
            expires_at=now - timedelta(minutes=1),
            created_at=now - timedelta(hours=2),
        )
        stale_init = await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.INIT.value,
            expires_at=None,
            created_at=now - timedelta(hours=25),
        )
        expired_init = await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.INIT.value,
            expires_at=now,
            created_at=now - timedelta(hours=1),
        )
        # Should NOT be returned
        await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.INIT.value,
            expires_at=now + timedelta(hours=12),
            created_at=now - timedelta(hours=1),
        )
        await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.SUCCESS.value,
            expires_at=None,
            created_at=now - timedelta(days=30),
        )

        page1 = await repo.get_expired_or_stale_init(
            now=now,
            stale_init_before=stale_init_before,
            limit=2,
            after_id=0,
        )
        assert [f.id for f in page1] == [expired_success.id, stale_init.id]

        page2 = await repo.get_expired_or_stale_init(
            now=now,
            stale_init_before=stale_init_before,
            limit=2,
            after_id=page1[-1].id,
        )
        assert [f.id for f in page2] == [expired_init.id]

    async def test_delete_by_ids(self, db: AsyncSession, repo: FileRepository) -> None:
        user = await UserFactory.create()
        f1 = await StorageFileFactory.create(user_id=user.id)
        f2 = await StorageFileFactory.create(user_id=user.id)
        f3 = await StorageFileFactory.create(user_id=user.id)

        assert await repo.delete_by_ids([]) == 0

        deleted = await repo.delete_by_ids([f1.id, f2.id])
        await repo.commit()
        assert deleted == 2

        remaining_ids = list((await db.scalars(select(StorageFile.id))).all())
        assert remaining_ids == [f3.id]

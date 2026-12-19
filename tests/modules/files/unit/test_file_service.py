from collections.abc import Generator
from datetime import UTC, datetime, timedelta
from enum import IntEnum
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import uuid4

import pytest
from fastapi import status as http_status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api import ErrorKey, GeneralException, InvalidInput, NotFoundException
from app.core.services.storage import (
    PresignedDownloadURL,
    PresignedUploadURL,
    StorageObjectMeta,
    StorageServiceInterface,
)
from app.modules.account import UserDTO
from app.modules.files.deps import build_file_service
from app.modules.files.enums import FileErrorKey, FileStatus
from app.modules.files.models import StorageFile
from app.modules.files.policies import UploadPolicy, register_upload_policy, unregister_upload_policy
from app.modules.files.repositories import FileRepository
from app.modules.files.schemas import PresignedUploadRequest
from app.modules.files.services import FileService
from app.modules.files.tasks import cleanup_expired_files
from tests.factories.file import StorageFileFactory
from tests.factories.user import UserFactory


class SampleFileType(IntEnum):
    DOCUMENT = 101
    AVATAR = 102
    SMALL_THUMBNAIL = 103
    TINY_TOKEN = 104


class TestFileService:
    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        StorageFileFactory._meta.sqlalchemy_session = db

    @pytest.fixture
    def register_policies(self) -> Generator[None, None, None]:
        register_upload_policy(
            UploadPolicy(
                upload_type='sample_document',
                file_type=SampleFileType.DOCUMENT,
                bucket_attr='S3_TEMP_BUCKET',
                key_prefix='documents',
                allowed_extensions=frozenset({'.txt', '.pdf', '.docx'}),
                allowed_content_types=frozenset(
                    {
                        'text/plain',
                        'application/pdf',
                        'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                    }
                ),
                extension_content_types={
                    '.txt': 'text/plain',
                    '.pdf': 'application/pdf',
                    '.docx': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document',
                },
                max_size_bytes=5 * 1024 * 1024,
                ttl=timedelta(hours=24),
                url_expires_in_seconds=300,
            )
        )
        register_upload_policy(
            UploadPolicy(
                upload_type='sample_avatar',
                file_type=SampleFileType.AVATAR,
                bucket_attr='S3_MAIN_BUCKET',
                key_prefix='avatars',
                allowed_extensions=frozenset({'.png'}),
                allowed_content_types=frozenset({'image/png'}),
                extension_content_types={'.png': 'image/png'},
                max_size_bytes=512 * 1024,
                ttl=None,
                url_expires_in_seconds=300,
            )
        )
        register_upload_policy(
            UploadPolicy(
                upload_type='sample_tiny',
                file_type=SampleFileType.TINY_TOKEN,
                bucket_attr='S3_TEMP_BUCKET',
                key_prefix='tiny',
                allowed_extensions=frozenset({'.txt'}),
                allowed_content_types=frozenset({'text/plain'}),
                extension_content_types={'.txt': 'text/plain'},
                max_size_bytes=512,
                ttl=timedelta(hours=1),
            )
        )
        try:
            yield
        finally:
            unregister_upload_policy('sample_document')
            unregister_upload_policy('sample_avatar')
            unregister_upload_policy('sample_tiny')

    @pytest.fixture
    def mock_storage(self) -> MagicMock:
        storage = MagicMock(spec=StorageServiceInterface)
        storage.generate_presigned_put_url = AsyncMock(
            return_value=PresignedUploadURL(
                upload_url='http://localhost:9000/temp-upload/documents/test.pdf?sig=1',
                expires_in=300,
                headers={'Content-Type': 'application/pdf'},
            )
        )
        storage.generate_presigned_get_url = AsyncMock(
            return_value=PresignedDownloadURL(
                download_url='http://localhost:9000/temp-upload/documents/test.pdf?sig=2',
                expires_in=300,
            )
        )
        storage.head_object = AsyncMock(
            return_value=StorageObjectMeta(content_length=1234, content_type='application/pdf')
        )
        storage.get_object_bytes = AsyncMock(return_value=b'hello document bytes')
        storage.delete_object = AsyncMock(return_value=None)
        return storage

    @pytest.fixture
    def file_service(self, db: AsyncSession, mock_storage: MagicMock) -> FileService:
        return FileService(
            file_repo=FileRepository(db=db, model=StorageFile),
            storage_service=mock_storage,
        )

    async def test_create_presigned_upload_success_and_octet_stream_normalization(
        self,
        db: AsyncSession,
        register_policies: None,
        file_service: FileService,
        mock_storage: MagicMock,
    ) -> None:
        user = UserDTO.model_validate(await UserFactory.create())

        resp = await file_service.create_presigned_upload(
            user=user,
            request=PresignedUploadRequest(
                upload_type='sample_document',
                file_name='../../lesson_notes.docx',
                content_type='application/octet-stream',
                file_size=2048,
            ),
        )

        assert resp.upload_url.startswith('http://localhost:9000/')
        assert resp.expires_in == 300
        mock_storage.generate_presigned_put_url.assert_awaited_once()
        call_kwargs = mock_storage.generate_presigned_put_url.call_args.kwargs
        assert call_kwargs['bucket'] == 'temp-upload'
        assert call_kwargs['key'].startswith(f'documents/{user.id}/')
        assert call_kwargs['key'].endswith('.docx')
        assert call_kwargs['content_type'] == 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
        assert call_kwargs['content_length'] == 2048

        stored = await db.scalar(select(StorageFile).where(StorageFile.external_id == resp.external_id))
        assert stored is not None
        assert stored.original_name == 'lesson_notes.docx'
        assert stored.status_id == FileStatus.INIT.value
        assert stored.type_id == SampleFileType.DOCUMENT.value
        assert stored.expires_at is not None

    async def test_create_presigned_upload_rejects_unknown_type_invalid_extension_mime_and_size(
        self,
        register_policies: None,
        file_service: FileService,
        mock_storage: MagicMock,
    ) -> None:
        user = UserDTO.model_validate(await UserFactory.create())

        with pytest.raises(InvalidInput) as type_exc:
            await file_service.create_presigned_upload(
                user=user,
                request=PresignedUploadRequest(
                    upload_type='unknown_policy',
                    file_name='notes.pdf',
                    content_type='application/pdf',
                    file_size=1024,
                ),
            )
        assert type_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert type_exc.value.error_key == FileErrorKey.INVALID_TYPE.value

        with pytest.raises(InvalidInput) as ext_exc:
            await file_service.create_presigned_upload(
                user=user,
                request=PresignedUploadRequest(
                    upload_type='sample_document',
                    file_name='script.exe',
                    content_type='application/pdf',
                    file_size=1024,
                ),
            )
        assert ext_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert ext_exc.value.error_key == FileErrorKey.INVALID_EXTENSION.value

        with pytest.raises(InvalidInput) as mime_exc:
            await file_service.create_presigned_upload(
                user=user,
                request=PresignedUploadRequest(
                    upload_type='sample_document',
                    file_name='scan.pdf',
                    content_type='image/png',
                    file_size=1024,
                ),
            )
        assert mime_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert mime_exc.value.error_key == FileErrorKey.INVALID_CONTENT_TYPE.value

        with pytest.raises(InvalidInput) as mb_size_exc:
            await file_service.create_presigned_upload(
                user=user,
                request=PresignedUploadRequest(
                    upload_type='sample_document',
                    file_name='huge.pdf',
                    content_type='application/pdf',
                    file_size=5 * 1024 * 1024 + 1,
                ),
            )
        assert mb_size_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert mb_size_exc.value.error_key == FileErrorKey.SIZE_OUT_OF_RANGE.value
        assert '5 MB' in mb_size_exc.value.message

        # Sub-1 MB policy formats in KB instead of "0 MB"
        with pytest.raises(InvalidInput) as kb_size_exc:
            await file_service.create_presigned_upload(
                user=user,
                request=PresignedUploadRequest(
                    upload_type='sample_avatar',
                    file_name='avatar.png',
                    content_type='image/png',
                    file_size=512 * 1024 + 1,
                ),
            )
        assert kb_size_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert kb_size_exc.value.error_key == FileErrorKey.SIZE_OUT_OF_RANGE.value
        assert '512 KB' in kb_size_exc.value.message
        assert '0 MB' not in kb_size_exc.value.message

        # Sub-1 KB policy formats in bytes
        with pytest.raises(InvalidInput) as bytes_size_exc:
            await file_service.create_presigned_upload(
                user=user,
                request=PresignedUploadRequest(
                    upload_type='sample_tiny',
                    file_name='token.txt',
                    content_type='text/plain',
                    file_size=513,
                ),
            )
        assert bytes_size_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert '512 bytes' in bytes_size_exc.value.message

        mock_storage.generate_presigned_put_url.assert_not_awaited()

    async def test_create_presigned_upload_invokes_pre_sign_guard(
        self,
        file_service: FileService,
        mock_storage: MagicMock,
    ) -> None:
        guard = AsyncMock(
            side_effect=GeneralException(
                message='Upload denied by guard.',
                status_code=http_status.HTTP_403_FORBIDDEN,
                error_key=ErrorKey.PERMISSION_ACTION_NOT_ALLOWED,
            )
        )
        policy = UploadPolicy(
            upload_type='guarded_upload',
            file_type=SampleFileType.SMALL_THUMBNAIL,
            bucket_attr='S3_TEMP_BUCKET',
            key_prefix='guarded',
            allowed_extensions=frozenset({'.png'}),
            allowed_content_types=frozenset({'image/png'}),
            extension_content_types={'.png': 'image/png'},
            max_size_bytes=1024 * 1024,
            ttl=timedelta(hours=1),
            pre_sign_guard=guard,
        )
        register_upload_policy(policy)
        try:
            user = UserDTO.model_validate(await UserFactory.create())
            req = PresignedUploadRequest(
                upload_type='guarded_upload',
                file_name='thumb.png',
                content_type='image/png',
                file_size=1024,
            )

            with pytest.raises(GeneralException) as exc:
                await file_service.create_presigned_upload(user=user, request=req)

            assert exc.value.status_code == http_status.HTTP_403_FORBIDDEN
            guard.assert_awaited_once_with(user, policy, req)
            mock_storage.generate_presigned_put_url.assert_not_awaited()
        finally:
            unregister_upload_policy('guarded_upload')

    async def test_finish_upload_transitions_init_to_success_and_validates(
        self,
        register_policies: None,
        file_service: FileService,
        mock_storage: MagicMock,
    ) -> None:
        user = await UserFactory.create()
        other_user = await UserFactory.create()

        sf = await StorageFileFactory.create(
            user_id=user.id,
            type_id=SampleFileType.DOCUMENT.value,
            status_id=FileStatus.INIT.value,
            size_bytes=999,
        )

        # Wrong user -> 404
        with pytest.raises(NotFoundException) as not_found_exc:
            await file_service.finish_upload(sf.external_id, user_id=other_user.id)
        assert not_found_exc.value.status_code == http_status.HTTP_404_NOT_FOUND
        assert not_found_exc.value.error_key == FileErrorKey.NOT_FOUND.value

        # Wrong expected_type -> 422
        with pytest.raises(InvalidInput) as type_exc:
            await file_service.finish_upload(
                sf.external_id,
                user_id=user.id,
                expected_type=SampleFileType.AVATAR,
            )
        assert type_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert type_exc.value.error_key == FileErrorKey.INVALID_TYPE.value

        # Missing in S3 -> 422
        mock_storage.head_object = AsyncMock(return_value=None)
        with pytest.raises(InvalidInput) as missing_s3_exc:
            await file_service.finish_upload(sf.external_id, user_id=user.id)
        assert missing_s3_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert missing_s3_exc.value.error_key == FileErrorKey.NOT_UPLOADED.value

        # Oversized in S3 -> 422
        mock_storage.head_object = AsyncMock(
            return_value=StorageObjectMeta(content_length=5 * 1024 * 1024 + 10, content_type='application/pdf')
        )
        with pytest.raises(InvalidInput) as oversized_exc:
            await file_service.finish_upload(sf.external_id, user_id=user.id)
        assert oversized_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert oversized_exc.value.error_key == FileErrorKey.SIZE_EXCEEDED.value

        # Present in S3 -> transitions INIT -> SUCCESS
        mock_storage.head_object = AsyncMock(
            return_value=StorageObjectMeta(content_length=4321, content_type='application/pdf')
        )
        finished = await file_service.finish_upload(
            sf.external_id,
            user_id=user.id,
            expected_type=SampleFileType.DOCUMENT,
        )
        assert finished.status_id == FileStatus.SUCCESS.value
        assert finished.size_bytes == 4321

        # Expired file -> 422
        expired = await StorageFileFactory.create(
            user_id=user.id,
            type_id=SampleFileType.DOCUMENT.value,
            status_id=FileStatus.INIT.value,
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        with pytest.raises(InvalidInput) as exp_exc:
            await file_service.finish_upload(expired.external_id, user_id=user.id)
        assert exp_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert exp_exc.value.error_key == FileErrorKey.EXPIRED.value

    async def test_create_download_url(
        self,
        file_service: FileService,
        mock_storage: MagicMock,
    ) -> None:
        owner = await UserFactory.create()
        other = await UserFactory.create()

        init_file = await StorageFileFactory.create(user_id=owner.id, status_id=FileStatus.INIT.value)
        expired_file = await StorageFileFactory.create(
            user_id=owner.id,
            status_id=FileStatus.SUCCESS.value,
            expires_at=datetime.now(UTC) - timedelta(minutes=1),
        )
        ready_file = await StorageFileFactory.create(
            user_id=owner.id,
            bucket='main-storage',
            path='exports/1/report.pdf',
            original_name='report.pdf',
            status_id=FileStatus.SUCCESS.value,
            expires_at=None,
        )

        # Wrong owner or nonexistent -> 404
        with pytest.raises(NotFoundException) as not_found_exc:
            await file_service.create_download_url(ready_file.external_id, user_id=other.id)
        assert not_found_exc.value.error_key == FileErrorKey.NOT_FOUND.value

        with pytest.raises(NotFoundException):
            await file_service.create_download_url(uuid4(), user_id=owner.id)

        # Unfinalized -> 422
        with pytest.raises(InvalidInput) as unfinalized_exc:
            await file_service.create_download_url(init_file.external_id, user_id=owner.id)
        assert unfinalized_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert unfinalized_exc.value.error_key == FileErrorKey.NOT_UPLOADED.value

        # Expired -> 422
        with pytest.raises(InvalidInput) as expired_exc:
            await file_service.create_download_url(expired_file.external_id, user_id=owner.id)
        assert expired_exc.value.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert expired_exc.value.error_key == FileErrorKey.EXPIRED.value

        # Inline download
        inline = await file_service.create_download_url(ready_file.external_id, user_id=owner.id, expires_in=600)
        assert inline.download_url == 'http://localhost:9000/temp-upload/documents/test.pdf?sig=2'
        mock_storage.generate_presigned_get_url.assert_awaited_with(
            bucket='main-storage',
            key='exports/1/report.pdf',
            expires_in=600,
            download_filename=None,
        )

        # Attachment download
        await file_service.create_download_url(
            ready_file.external_id,
            user_id=owner.id,
            expires_in=120,
            as_attachment=True,
        )
        mock_storage.generate_presigned_get_url.assert_awaited_with(
            bucket='main-storage',
            key='exports/1/report.pdf',
            expires_in=120,
            download_filename='report.pdf',
        )

    async def test_get_content_and_delete(
        self,
        db: AsyncSession,
        register_policies: None,
        file_service: FileService,
        mock_storage: MagicMock,
    ) -> None:
        user = await UserFactory.create()
        init_file = await StorageFileFactory.create(user_id=user.id, status_id=FileStatus.INIT.value)
        ready_file = await StorageFileFactory.create(
            user_id=user.id,
            type_id=SampleFileType.DOCUMENT.value,
            status_id=FileStatus.SUCCESS.value,
            path='documents/1/ready.txt',
            original_name='ready.txt',
            content_type='text/plain',
        )

        with pytest.raises(ValueError, match='not been finalized'):
            await file_service.get_content(init_file.id)

        with pytest.raises(FileNotFoundError):
            await file_service.get_content(999999)

        loaded_file, raw = await file_service.get_content(ready_file.id)
        assert loaded_file.id == ready_file.id
        assert raw == b'hello document bytes'

        await file_service.delete(ready_file.id)
        mock_storage.delete_object.assert_awaited_once_with(bucket='temp-upload', key='documents/1/ready.txt')
        assert await db.scalar(select(StorageFile).where(StorageFile.id == ready_file.id)) is None

        # Deleting an already deleted id is a safe no-op
        await file_service.delete(ready_file.id)

    async def test_cleanup_expired_and_lost_sweeps_expired_and_stale_init(
        self,
        db: AsyncSession,
        file_service: FileService,
        mock_storage: MagicMock,
    ) -> None:
        user = await UserFactory.create()
        now = datetime(2026, 12, 11, 3, 0, 0, tzinfo=UTC)

        expired_success = await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.SUCCESS.value,
            path='documents/1/expired.pdf',
            expires_at=now - timedelta(minutes=5),
        )
        stale_init = await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.INIT.value,
            path='documents/1/stale.pdf',
            expires_at=None,
            created_at=now - timedelta(hours=25),
        )
        fresh_init = await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.INIT.value,
            path='documents/1/fresh.pdf',
            expires_at=now + timedelta(hours=23),
            created_at=now - timedelta(hours=1),
        )
        valid_permanent = await StorageFileFactory.create(
            user_id=user.id,
            status_id=FileStatus.SUCCESS.value,
            bucket='main-storage',
            path='main/1/keep.pdf',
            expires_at=None,
            created_at=now - timedelta(days=30),
        )

        cleaned = await file_service.cleanup_expired_and_lost(batch_size=500, now=now)
        assert cleaned == 2

        remaining_ids = set((await db.scalars(select(StorageFile.id))).all())
        assert remaining_ids == {fresh_init.id, valid_permanent.id}
        assert expired_success.id not in remaining_ids
        assert stale_init.id not in remaining_ids
        assert mock_storage.delete_object.await_count == 2

    async def test_cleanup_task_and_build_file_service(self, db: AsyncSession) -> None:
        built = build_file_service(db)
        assert isinstance(built, FileService)

        assert cleanup_expired_files.task_name == 'files.cleanup_expired_files'
        assert cleanup_expired_files.labels['schedule'] == [{'cron': '0 3 * * *'}]

        mock_session = AsyncMock()
        session_ctx = MagicMock()
        session_ctx.__aenter__ = AsyncMock(return_value=mock_session)
        session_ctx.__aexit__ = AsyncMock(return_value=False)

        mock_file_service = MagicMock(cleanup_expired_and_lost=AsyncMock(return_value=3))
        with (
            patch('app.modules.files.tasks.async_session', return_value=session_ctx),
            patch('app.modules.files.tasks.build_file_service', return_value=mock_file_service),
        ):
            result = await cleanup_expired_files(batch_size=250)

        assert result == 3
        mock_file_service.cleanup_expired_and_lost.assert_awaited_once_with(batch_size=250)

    def test_register_upload_policy_rejects_duplicates_and_allows_idempotent_reregister(self) -> None:
        policy = UploadPolicy(
            upload_type='dup_test_doc',
            file_type=901,
            bucket_attr='S3_TEMP_BUCKET',
            key_prefix='dup',
            allowed_extensions=frozenset({'.txt'}),
            allowed_content_types=frozenset({'text/plain'}),
            extension_content_types={'.txt': 'text/plain'},
            max_size_bytes=1024,
            ttl=timedelta(hours=1),
        )
        register_upload_policy(policy)
        try:
            # Re-registering the exact same policy instance is idempotent
            assert register_upload_policy(policy) is policy

            # Different policy with same upload_type fails fast
            conflicting_upload_type = UploadPolicy(
                upload_type='dup_test_doc',
                file_type=902,
                bucket_attr='S3_TEMP_BUCKET',
                key_prefix='dup',
                allowed_extensions=frozenset({'.txt'}),
                allowed_content_types=frozenset({'text/plain'}),
                extension_content_types={'.txt': 'text/plain'},
                max_size_bytes=1024,
                ttl=timedelta(hours=1),
            )
            with pytest.raises(ValueError, match='upload_type'):
                register_upload_policy(conflicting_upload_type)

            # Different policy with same file_type ID fails fast
            conflicting_file_type = UploadPolicy(
                upload_type='dup_test_other',
                file_type=901,
                bucket_attr='S3_TEMP_BUCKET',
                key_prefix='dup',
                allowed_extensions=frozenset({'.txt'}),
                allowed_content_types=frozenset({'text/plain'}),
                extension_content_types={'.txt': 'text/plain'},
                max_size_bytes=1024,
                ttl=timedelta(hours=1),
            )
            with pytest.raises(ValueError, match='file_type'):
                register_upload_policy(conflicting_file_type)
        finally:
            unregister_upload_policy('dup_test_doc')

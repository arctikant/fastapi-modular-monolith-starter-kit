from collections.abc import Generator
from datetime import timedelta
from enum import IntEnum
from unittest.mock import AsyncMock, MagicMock
from uuid import uuid4

import pytest
from fastapi import status as http_status
from httpx import AsyncClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api import PROBLEM_MEDIA_TYPE, ErrorKey, GeneralException, ProblemDetail
from app.core.configs import app_config
from app.core.services.storage import PresignedUploadURL, StorageObjectMeta, StorageServiceInterface
from app.core.services.storage import get_storage_service as core_get_storage_service
from app.main import app
from app.modules.files.enums import FileErrorKey, FileStatus
from app.modules.files.models import StorageFile
from app.modules.files.policies import UploadPolicy, register_upload_policy, unregister_upload_policy
from app.modules.files.schemas import PresignedUploadResponse, StorageFileResponse
from tests.factories.file import StorageFileFactory
from tests.factories.user import UserFactory
from tests.utils import login_user


class IntegrationFileType(IntEnum):
    DOCUMENT = 201
    GUARDED = 202


class TestStorageRouter:
    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        StorageFileFactory._meta.sqlalchemy_session = db

    @pytest.fixture
    def register_policies(self) -> Generator[None, None, None]:
        async def _reject_non_admin_guard(_user: object, _policy: UploadPolicy, _request: object) -> None:
            raise GeneralException(
                message='Upload rejected by policy guard.',
                status_code=http_status.HTTP_403_FORBIDDEN,
                error_key=ErrorKey.PERMISSION_ACTION_NOT_ALLOWED,
            )

        register_upload_policy(
            UploadPolicy(
                upload_type='test_document',
                file_type=IntegrationFileType.DOCUMENT,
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
                upload_type='test_guarded',
                file_type=IntegrationFileType.GUARDED,
                bucket_attr='S3_TEMP_BUCKET',
                key_prefix='guarded',
                allowed_extensions=frozenset({'.pdf'}),
                allowed_content_types=frozenset({'application/pdf'}),
                extension_content_types={'.pdf': 'application/pdf'},
                max_size_bytes=1024 * 1024,
                ttl=timedelta(hours=1),
                pre_sign_guard=_reject_non_admin_guard,
            )
        )
        try:
            yield
        finally:
            unregister_upload_policy('test_document')
            unregister_upload_policy('test_guarded')

    async def test_unauthenticated_requests_rejected(self, client: AsyncClient) -> None:
        resp_url = await client.post(
            f'{app_config.API_V1_STR}/storage/upload-url',
            json={
                'upload_type': 'test_document',
                'file_name': 'notes.pdf',
                'content_type': 'application/pdf',
                'file_size': 1024,
            },
        )
        assert resp_url.status_code == http_status.HTTP_401_UNAUTHORIZED

        resp_finish = await client.post(f'{app_config.API_V1_STR}/storage/files/{uuid4()}/finish')
        assert resp_finish.status_code == http_status.HTTP_401_UNAUTHORIZED

    async def test_create_presigned_upload_url_validation_guard_and_success(
        self,
        client: AsyncClient,
        db: AsyncSession,
        register_policies: None,
    ) -> None:
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        mock_storage = MagicMock(spec=StorageServiceInterface)
        mock_storage.generate_presigned_put_url = AsyncMock(
            return_value=PresignedUploadURL(
                upload_url='http://localhost:9000/temp-upload/key.docx?sig=1',
                expires_in=300,
                headers={'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'},
            )
        )

        app.dependency_overrides[core_get_storage_service] = lambda: mock_storage
        try:
            # Unknown upload type rejected
            unknown_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/upload-url',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
                json={
                    'upload_type': 'nonexistent_type',
                    'file_name': 'article.pdf',
                    'content_type': 'application/pdf',
                    'file_size': 1024,
                },
            )
            assert unknown_resp.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
            assert unknown_resp.headers['content-type'] == PROBLEM_MEDIA_TYPE
            unknown_problem = ProblemDetail.model_validate(unknown_resp.json(), extra='forbid')
            assert unknown_problem.error_key == FileErrorKey.INVALID_TYPE.value

            # Invalid extension rejected
            bad_ext_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/upload-url',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
                json={
                    'upload_type': 'test_document',
                    'file_name': 'photo.png',
                    'content_type': 'image/png',
                    'file_size': 1024,
                },
            )
            assert bad_ext_resp.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
            assert bad_ext_resp.headers['content-type'] == PROBLEM_MEDIA_TYPE
            bad_ext_problem = ProblemDetail.model_validate(bad_ext_resp.json(), extra='forbid')
            assert bad_ext_problem.error_key == FileErrorKey.INVALID_EXTENSION.value

            # Oversized (>5 MB) rejected
            huge_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/upload-url',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
                json={
                    'upload_type': 'test_document',
                    'file_name': 'huge.pdf',
                    'content_type': 'application/pdf',
                    'file_size': 5 * 1024 * 1024 + 1,
                },
            )
            assert huge_resp.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
            assert huge_resp.headers['content-type'] == PROBLEM_MEDIA_TYPE
            huge_problem = ProblemDetail.model_validate(huge_resp.json(), extra='forbid')
            assert huge_problem.error_key == FileErrorKey.SIZE_OUT_OF_RANGE.value

            # Guard rejection returns 403
            guard_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/upload-url',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
                json={
                    'upload_type': 'test_guarded',
                    'file_name': 'secret.pdf',
                    'content_type': 'application/pdf',
                    'file_size': 1024,
                },
            )
            assert guard_resp.status_code == http_status.HTTP_403_FORBIDDEN
            assert guard_resp.headers['content-type'] == PROBLEM_MEDIA_TYPE
            guard_problem = ProblemDetail.model_validate(guard_resp.json(), extra='forbid')
            assert guard_problem.error_key == ErrorKey.PERMISSION_ACTION_NOT_ALLOWED.value

            # Success with octet-stream normalization for .docx
            ok_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/upload-url',
                headers={'Authorization': f'Bearer {tokens["access_token"]}'},
                json={
                    'upload_type': 'test_document',
                    'file_name': 'vocab.docx',
                    'content_type': 'application/octet-stream',
                    'file_size': 4096,
                },
            )
            assert ok_resp.status_code == http_status.HTTP_201_CREATED
            parsed = PresignedUploadResponse.model_validate(ok_resp.json(), extra='forbid')
            assert parsed.upload_url == 'http://localhost:9000/temp-upload/key.docx?sig=1'
            assert parsed.expires_in == 300
            assert parsed.headers == {
                'Content-Type': 'application/vnd.openxmlformats-officedocument.wordprocessingml.document'
            }

            stored = await db.scalar(select(StorageFile).where(StorageFile.user_id == user.id))
            assert stored is not None
            assert stored.external_id == parsed.external_id
            assert stored.status_id == FileStatus.INIT.value
            assert stored.type_id == IntegrationFileType.DOCUMENT.value
        finally:
            app.dependency_overrides.pop(core_get_storage_service, None)

    async def test_finish_file_upload_verifies_ownership_and_s3_object(
        self,
        client: AsyncClient,
        register_policies: None,
    ) -> None:
        owner = await UserFactory.create()
        other = await UserFactory.create()
        owner_tokens = await login_user(client=client, user=owner)
        other_tokens = await login_user(client=client, user=other)

        sf = await StorageFileFactory.create(
            user_id=owner.id,
            type_id=IntegrationFileType.DOCUMENT.value,
            status_id=FileStatus.INIT.value,
            size_bytes=500,
        )

        mock_storage = MagicMock(spec=StorageServiceInterface)
        mock_storage.head_object = AsyncMock(return_value=None)

        app.dependency_overrides[core_get_storage_service] = lambda: mock_storage
        try:
            # Other user cannot finish owner's upload
            other_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/files/{sf.external_id}/finish',
                headers={'Authorization': f'Bearer {other_tokens["access_token"]}'},
            )
            assert other_resp.status_code == http_status.HTTP_404_NOT_FOUND
            assert other_resp.headers['content-type'] == PROBLEM_MEDIA_TYPE
            ProblemDetail.model_validate(other_resp.json(), extra='forbid')

            # Missing in S3 returns 422
            missing_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/files/{sf.external_id}/finish',
                headers={'Authorization': f'Bearer {owner_tokens["access_token"]}'},
            )
            assert missing_resp.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
            assert missing_resp.headers['content-type'] == PROBLEM_MEDIA_TYPE
            ProblemDetail.model_validate(missing_resp.json(), extra='forbid')

            # Present in S3 transitions to SUCCESS
            mock_storage.head_object = AsyncMock(
                return_value=StorageObjectMeta(content_length=2048, content_type='application/pdf')
            )
            ok_resp = await client.post(
                f'{app_config.API_V1_STR}/storage/files/{sf.external_id}/finish',
                headers={'Authorization': f'Bearer {owner_tokens["access_token"]}'},
            )
            assert ok_resp.status_code == http_status.HTTP_200_OK
            parsed = StorageFileResponse.model_validate(ok_resp.json(), extra='forbid')
            assert parsed.status_id == FileStatus.SUCCESS.value
            assert parsed.size_bytes == 2048
        finally:
            app.dependency_overrides.pop(core_get_storage_service, None)

    def test_openapi_preserves_security_scheme(self) -> None:
        operation = app.openapi()['paths'][f'{app_config.API_V1_STR}/storage/upload-url']['post']
        assert operation.get('security')

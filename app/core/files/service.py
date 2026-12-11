from datetime import UTC, datetime, timedelta
from pathlib import PurePosixPath
from typing import TYPE_CHECKING
from uuid import UUID, uuid4

from fastapi import status as http_status

from app.core.api import ErrorKey, InvalidInput, NotFoundException
from app.core.files.enums import FileStatus
from app.core.files.models import StorageFile
from app.core.files.policies import (
    UploadPolicy,
    get_policy_for_file_type,
    get_upload_policy,
    sanitize_filename,
)
from app.core.files.repository import FileRepository
from app.core.files.schemas import (
    PresignedUploadRequest,
    PresignedUploadResponse,
    StorageFileCreate,
    StorageFileUpdate,
)
from app.core.services.log import get_log_service
from app.core.services.storage import PresignedDownloadURL, StorageServiceInterface

if TYPE_CHECKING:
    from app.account.models.user import User
    from app.account.schemas.user import UserDTO

logger = get_log_service()


def _format_size_limit(max_size_bytes: int) -> str:
    if max_size_bytes >= 1024 * 1024:
        return f'{max_size_bytes // (1024 * 1024)} MB'
    if max_size_bytes >= 1024:
        return f'{max_size_bytes // 1024} KB'
    return f'{max_size_bytes} bytes'


class FileService:
    """Single facade coordinating core_files DB records and object storage."""

    def __init__(
        self,
        file_repo: FileRepository,
        storage_service: StorageServiceInterface,
    ) -> None:
        self._file_repo = file_repo
        self._storage_service = storage_service

    @staticmethod
    def _validate_upload_request(policy: UploadPolicy, request: PresignedUploadRequest) -> tuple[str, str, str]:
        safe_name = sanitize_filename(request.file_name)
        ext = PurePosixPath(safe_name).suffix.lower()
        if ext not in policy.allowed_extensions:
            allowed = ', '.join(sorted(policy.allowed_extensions))
            raise InvalidInput(
                f'Unsupported file extension "{ext or "<none>"}". Allowed extensions: {allowed}.',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_INVALID_EXTENSION,
                error_params={'ext': ext or '<none>', 'allowed': allowed},
            )

        if request.file_size <= 0 or request.file_size > policy.max_size_bytes:
            limit_label = _format_size_limit(policy.max_size_bytes)
            raise InvalidInput(
                f'File size must be between 1 byte and {limit_label}.',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_SIZE_OUT_OF_RANGE,
                error_params={'max_size_bytes': policy.max_size_bytes, 'limit': limit_label},
            )

        raw_mime = request.content_type.split(';', 1)[0].strip().lower()
        if not raw_mime or raw_mime == 'application/octet-stream':
            normalized_mime = policy.extension_content_types.get(ext, '')
        else:
            normalized_mime = raw_mime

        if normalized_mime not in policy.allowed_content_types:
            raise InvalidInput(
                f'Unsupported content type "{request.content_type}" for {ext} file.',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_INVALID_CONTENT_TYPE,
                error_params={'content_type': request.content_type, 'ext': ext},
            )

        return safe_name, ext, normalized_mime

    async def create_presigned_upload(
        self,
        user: 'User | UserDTO',
        request: PresignedUploadRequest,
    ) -> PresignedUploadResponse:
        policy = get_upload_policy(request.upload_type)
        if policy is None:
            raise InvalidInput(
                f'Unsupported upload type "{request.upload_type}".',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_INVALID_TYPE,
                error_params={'upload_type': request.upload_type},
            )

        safe_name, ext, normalized_mime = self._validate_upload_request(policy, request)

        if policy.pre_sign_guard is not None:
            await policy.pre_sign_guard(user, policy, request)

        bucket = policy.bucket
        key = f'{policy.key_prefix}/{user.id}/{uuid4().hex}{ext}'
        expires_at = datetime.now(UTC) + policy.ttl if policy.ttl is not None else None

        presigned = await self._storage_service.generate_presigned_put_url(
            bucket=bucket,
            key=key,
            content_type=normalized_mime,
            content_length=request.file_size,
            expires_in=policy.url_expires_in_seconds,
        )

        storage_file = self._file_repo.create(
            StorageFileCreate(
                user_id=user.id,
                bucket=bucket,
                path=key,
                original_name=safe_name,
                content_type=normalized_mime,
                size_bytes=request.file_size,
                type_id=int(policy.file_type),
                status_id=FileStatus.INIT,
                expires_at=expires_at,
            )
        )
        await self._file_repo.commit()
        await self._file_repo.refresh(storage_file)

        return PresignedUploadResponse(
            external_id=storage_file.external_id,
            upload_url=presigned.upload_url,
            expires_in=presigned.expires_in,
            headers=presigned.headers,
        )

    async def finish_upload(
        self,
        external_id: UUID,
        user_id: int,
        expected_type: int | None = None,
    ) -> StorageFile:
        storage_file = await self._file_repo.get_by_external_id(external_id=external_id, user_id=user_id)
        if storage_file is None:
            raise NotFoundException('File not found', error_key=ErrorKey.FILE_NOT_FOUND)

        if expected_type is not None and storage_file.type_id != int(expected_type):
            raise InvalidInput(
                'Invalid file type for this operation.',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_INVALID_TYPE,
            )

        now = datetime.now(UTC)
        if storage_file.expires_at is not None and storage_file.expires_at <= now:
            raise InvalidInput(
                'Uploaded file has expired. Please upload the file again.',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_EXPIRED,
            )

        if storage_file.status_id == FileStatus.INIT.value:
            meta = await self._storage_service.head_object(bucket=storage_file.bucket, key=storage_file.path)
            if meta is None:
                raise InvalidInput(
                    'File has not been uploaded to storage yet.',
                    status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                    error_key=ErrorKey.FILE_NOT_UPLOADED,
                )

            policy = get_policy_for_file_type(storage_file.type_id)
            if meta.content_length <= 0 or (policy is not None and meta.content_length > policy.max_size_bytes):
                raise InvalidInput(
                    'Uploaded file size is invalid or exceeds allowed limit.',
                    status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                    error_key=ErrorKey.FILE_SIZE_EXCEEDED,
                )

            storage_file = self._file_repo.update(
                storage_file,
                StorageFileUpdate(
                    size_bytes=meta.content_length,
                    status_id=FileStatus.SUCCESS,
                ),
            )
            await self._file_repo.commit()
            await self._file_repo.refresh(storage_file)

        return storage_file

    async def create_download_url(
        self,
        external_id: UUID,
        user_id: int,
        expires_in: int = 300,
        as_attachment: bool = False,
    ) -> PresignedDownloadURL:
        storage_file = await self._file_repo.get_by_external_id(external_id=external_id, user_id=user_id)
        if storage_file is None:
            raise NotFoundException('File not found', error_key=ErrorKey.FILE_NOT_FOUND)

        if storage_file.status_id != FileStatus.SUCCESS.value:
            raise InvalidInput(
                'File upload has not been finalized.',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_NOT_UPLOADED,
            )

        if storage_file.expires_at is not None and storage_file.expires_at <= datetime.now(UTC):
            raise InvalidInput(
                'Uploaded file has expired.',
                status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
                error_key=ErrorKey.FILE_EXPIRED,
            )

        return await self._storage_service.generate_presigned_get_url(
            bucket=storage_file.bucket,
            key=storage_file.path,
            expires_in=expires_in,
            download_filename=storage_file.original_name if as_attachment else None,
        )

    async def get_content(self, file_id: int) -> tuple[StorageFile, bytes]:
        storage_file = await self._file_repo.get(file_id)
        if storage_file is None:
            raise FileNotFoundError(f'File {file_id} not found.')

        if storage_file.status_id != FileStatus.SUCCESS.value:
            raise ValueError(f'File {file_id} upload has not been finalized.')

        if storage_file.expires_at is not None and storage_file.expires_at <= datetime.now(UTC):
            raise FileNotFoundError(f'File {file_id} has expired.')

        meta = await self._storage_service.head_object(bucket=storage_file.bucket, key=storage_file.path)
        if meta is None:
            raise FileNotFoundError(f'Object not found in storage for file {file_id}.')

        policy = get_policy_for_file_type(storage_file.type_id)
        if meta.content_length <= 0 or (policy is not None and meta.content_length > policy.max_size_bytes):
            raise ValueError(f'Stored file {file_id} exceeds allowed size limit.')

        raw_bytes = await self._storage_service.get_object_bytes(bucket=storage_file.bucket, key=storage_file.path)
        return storage_file, raw_bytes

    async def delete(self, file_id: int) -> None:
        storage_file = await self._file_repo.get(file_id)
        if storage_file is None:
            return

        await self._storage_service.delete_object(bucket=storage_file.bucket, key=storage_file.path)
        await self._file_repo.delete(model=storage_file, is_soft=False)
        await self._file_repo.commit()

    async def cleanup_expired_and_lost(self, batch_size: int = 500, now: datetime | None = None) -> int:
        current_now = now or datetime.now(UTC)
        stale_init_before = current_now - timedelta(hours=24)
        total_cleaned = 0
        after_id = 0

        while True:
            files = await self._file_repo.get_expired_or_stale_init(
                now=current_now,
                stale_init_before=stale_init_before,
                limit=batch_size,
                after_id=after_id,
            )
            if not files:
                break

            after_id = files[-1].id
            cleaned_ids: list[int] = []
            for storage_file in files:
                try:
                    await self._storage_service.delete_object(
                        bucket=storage_file.bucket,
                        key=storage_file.path,
                    )
                    cleaned_ids.append(storage_file.id)
                except Exception:
                    await logger.a_exception(
                        'file_cleanup_s3_delete_failed',
                        file_id=storage_file.id,
                        bucket=storage_file.bucket,
                        path=storage_file.path,
                    )

            if cleaned_ids:
                deleted_count = await self._file_repo.delete_by_ids(cleaned_ids)
                await self._file_repo.commit()
                total_cleaned += deleted_count

            if len(files) < batch_size:
                break

        return total_cleaned

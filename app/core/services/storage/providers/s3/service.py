from typing import Any, Literal

import aioboto3
from botocore.config import Config
from botocore.exceptions import ClientError

from app.core.configs import app_config
from app.core.services.storage.base_service import (
    PresignedDownloadURL,
    PresignedUploadURL,
    StorageObjectMeta,
    StorageServiceInterface,
)


def _is_not_found_error(exc: ClientError) -> bool:
    error_code = str(exc.response.get('Error', {}).get('Code', ''))
    status_code = exc.response.get('ResponseMetadata', {}).get('HTTPStatusCode')
    return status_code == 404 or error_code in {'404', 'NoSuchKey', 'NotFound'}


def _sanitize_download_filename(download_filename: str) -> str:
    safe_name = ''.join(
        ch for ch in download_filename if ch.isprintable() and ch not in {'"', '\\', '\r', '\n'}
    ).strip()
    return safe_name or 'download'


class S3StorageService(StorageServiceInterface):
    """S3-compatible object storage adapter backed by aioboto3."""

    def __init__(
        self,
        session: aioboto3.Session,
        internal_endpoint_url: str | None = None,
        public_endpoint_url: str | None = None,
        addressing_style: Literal['auto', 'virtual', 'path'] | None = None,
    ) -> None:
        self._session = session
        self._internal_endpoint_url = (
            internal_endpoint_url if internal_endpoint_url is not None else (app_config.S3_ENDPOINT_URL or None)
        )
        self._public_endpoint_url = (
            public_endpoint_url if public_endpoint_url is not None else (app_config.S3_PUBLIC_ENDPOINT_URL or None)
        )
        resolved_addressing_style = addressing_style if addressing_style is not None else app_config.S3_ADDRESSING_STYLE
        self._client_config = Config(
            signature_version='s3v4',
            s3={'addressing_style': resolved_addressing_style},
        )

    async def generate_presigned_put_url(
        self,
        *,
        bucket: str,
        key: str,
        content_type: str,
        content_length: int,
        expires_in: int,
    ) -> PresignedUploadURL:
        async with self._session.client(
            's3',
            endpoint_url=self._public_endpoint_url,
            config=self._client_config,
        ) as client:
            upload_url = await client.generate_presigned_url(
                'put_object',
                Params={
                    'Bucket': bucket,
                    'Key': key,
                    'ContentType': content_type,
                    'ContentLength': content_length,
                },
                ExpiresIn=expires_in,
            )

        return PresignedUploadURL(
            upload_url=upload_url,
            expires_in=expires_in,
            headers={'Content-Type': content_type},
        )

    async def generate_presigned_get_url(
        self,
        *,
        bucket: str,
        key: str,
        expires_in: int,
        download_filename: str | None = None,
    ) -> PresignedDownloadURL:
        params: dict[str, Any] = {
            'Bucket': bucket,
            'Key': key,
        }
        if download_filename is not None:
            safe_name = _sanitize_download_filename(download_filename)
            params['ResponseContentDisposition'] = f'attachment; filename="{safe_name}"'

        async with self._session.client(
            's3',
            endpoint_url=self._public_endpoint_url,
            config=self._client_config,
        ) as client:
            download_url = await client.generate_presigned_url(
                'get_object',
                Params=params,
                ExpiresIn=expires_in,
            )

        return PresignedDownloadURL(
            download_url=download_url,
            expires_in=expires_in,
        )

    async def head_object(self, *, bucket: str, key: str) -> StorageObjectMeta | None:
        async with self._session.client(
            's3',
            endpoint_url=self._internal_endpoint_url,
            config=self._client_config,
        ) as client:
            try:
                response = await client.head_object(Bucket=bucket, Key=key)
            except ClientError as exc:
                if _is_not_found_error(exc):
                    return None
                raise

        return StorageObjectMeta(
            content_length=int(response['ContentLength']),
            content_type=response.get('ContentType'),
            etag=response.get('ETag'),
        )

    async def put_object(
        self,
        *,
        bucket: str,
        key: str,
        body: bytes,
        content_type: str,
    ) -> None:
        async with self._session.client(
            's3',
            endpoint_url=self._internal_endpoint_url,
            config=self._client_config,
        ) as client:
            await client.put_object(
                Bucket=bucket,
                Key=key,
                Body=body,
                ContentType=content_type,
            )

    async def get_object_bytes(self, *, bucket: str, key: str) -> bytes:
        async with self._session.client(
            's3',
            endpoint_url=self._internal_endpoint_url,
            config=self._client_config,
        ) as client:
            response = await client.get_object(Bucket=bucket, Key=key)
            async with response['Body'] as stream:
                return await stream.read()

    async def delete_object(self, *, bucket: str, key: str) -> None:
        async with self._session.client(
            's3',
            endpoint_url=self._internal_endpoint_url,
            config=self._client_config,
        ) as client:
            try:
                await client.delete_object(Bucket=bucket, Key=key)
            except ClientError as exc:
                if _is_not_found_error(exc):
                    return
                raise

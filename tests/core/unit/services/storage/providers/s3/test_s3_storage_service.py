from unittest.mock import AsyncMock, MagicMock

import pytest
from botocore.exceptions import ClientError

from app.core.services.storage.providers.s3.service import S3StorageService


def _make_client_context(mock_client: MagicMock) -> MagicMock:
    ctx = MagicMock()
    ctx.__aenter__ = AsyncMock(return_value=mock_client)
    ctx.__aexit__ = AsyncMock(return_value=False)
    return ctx


class TestS3StorageService:
    async def test_generate_presigned_put_url_uses_public_endpoint_and_addressing_style(self) -> None:
        mock_client = MagicMock()
        mock_client.generate_presigned_url = AsyncMock(return_value='http://localhost:9000/temp-upload/k.pdf?sig=1')
        mock_session = MagicMock()
        mock_session.client = MagicMock(return_value=_make_client_context(mock_client))

        service = S3StorageService(
            session=mock_session,
            internal_endpoint_url='http://rustfs:9000',
            public_endpoint_url='http://localhost:9000',
            addressing_style='virtual',
        )

        result = await service.generate_presigned_put_url(
            bucket='temp-upload',
            key='uploads/1/abc.pdf',
            content_type='application/pdf',
            content_length=2048,
            expires_in=300,
        )

        assert result.upload_url == 'http://localhost:9000/temp-upload/k.pdf?sig=1'
        assert result.expires_in == 300
        assert result.headers == {'Content-Type': 'application/pdf'}
        call_kwargs = mock_session.client.call_args.kwargs
        assert call_kwargs['endpoint_url'] == 'http://localhost:9000'
        assert call_kwargs['config'].s3 == {'addressing_style': 'virtual'}
        mock_client.generate_presigned_url.assert_awaited_once_with(
            'put_object',
            Params={
                'Bucket': 'temp-upload',
                'Key': 'uploads/1/abc.pdf',
                'ContentType': 'application/pdf',
                'ContentLength': 2048,
            },
            ExpiresIn=300,
        )

    async def test_generate_presigned_get_url_with_and_without_download_filename(self) -> None:
        mock_client = MagicMock()
        mock_client.generate_presigned_url = AsyncMock(
            side_effect=[
                'http://localhost:9000/main-storage/doc.pdf?sig=1',
                'http://localhost:9000/main-storage/doc.pdf?sig=2',
                'http://localhost:9000/main-storage/doc.pdf?sig=3',
            ]
        )
        mock_session = MagicMock()
        mock_session.client = MagicMock(return_value=_make_client_context(mock_client))

        service = S3StorageService(
            session=mock_session,
            internal_endpoint_url='http://rustfs:9000',
            public_endpoint_url='http://localhost:9000',
        )

        # Inline (no download_filename)
        plain = await service.generate_presigned_get_url(
            bucket='main-storage',
            key='exports/1/report.pdf',
            expires_in=600,
        )
        assert plain.download_url == 'http://localhost:9000/main-storage/doc.pdf?sig=1'
        assert plain.expires_in == 600
        assert mock_session.client.call_args.kwargs['endpoint_url'] == 'http://localhost:9000'
        assert mock_client.generate_presigned_url.await_args_list[0].kwargs['Params'] == {
            'Bucket': 'main-storage',
            'Key': 'exports/1/report.pdf',
        }
        assert mock_client.generate_presigned_url.await_args_list[0].kwargs['ExpiresIn'] == 600

        # Attachment with sanitized filename
        sanitized = await service.generate_presigned_get_url(
            bucket='main-storage',
            key='exports/1/report.pdf',
            expires_in=120,
            download_filename='my "report"\\\r\n.pdf',
        )
        assert sanitized.download_url == 'http://localhost:9000/main-storage/doc.pdf?sig=2'
        assert mock_client.generate_presigned_url.await_args_list[1].kwargs['Params'] == {
            'Bucket': 'main-storage',
            'Key': 'exports/1/report.pdf',
            'ResponseContentDisposition': 'attachment; filename="my report.pdf"',
        }

        # Fallback when filename has only stripped characters
        fallback = await service.generate_presigned_get_url(
            bucket='main-storage',
            key='exports/1/report.pdf',
            expires_in=120,
            download_filename='"\\\r\n',
        )
        assert fallback.download_url == 'http://localhost:9000/main-storage/doc.pdf?sig=3'
        assert mock_client.generate_presigned_url.await_args_list[2].kwargs['Params'] == {
            'Bucket': 'main-storage',
            'Key': 'exports/1/report.pdf',
            'ResponseContentDisposition': 'attachment; filename="download"',
        }

    async def test_head_object_success_and_not_found(self) -> None:
        mock_client = MagicMock()
        mock_client.head_object = AsyncMock(
            return_value={
                'ContentLength': 4096,
                'ContentType': 'application/pdf',
                'ETag': '"abc123"',
            }
        )
        mock_session = MagicMock()
        mock_session.client = MagicMock(return_value=_make_client_context(mock_client))

        service = S3StorageService(
            session=mock_session,
            internal_endpoint_url='http://rustfs:9000',
            public_endpoint_url='http://localhost:9000',
        )

        meta = await service.head_object(bucket='temp-upload', key='file.pdf')
        assert meta is not None
        assert meta.content_length == 4096
        assert meta.content_type == 'application/pdf'
        assert meta.etag == '"abc123"'
        assert mock_session.client.call_args.kwargs['endpoint_url'] == 'http://rustfs:9000'

        mock_client.head_object = AsyncMock(
            side_effect=ClientError(
                {'Error': {'Code': '404', 'Message': 'Not Found'}, 'ResponseMetadata': {'HTTPStatusCode': 404}},
                'HeadObject',
            )
        )
        assert await service.head_object(bucket='temp-upload', key='missing.pdf') is None

        mock_client.head_object = AsyncMock(
            side_effect=ClientError(
                {'Error': {'Code': 'AccessDenied', 'Message': 'Denied'}, 'ResponseMetadata': {'HTTPStatusCode': 403}},
                'HeadObject',
            )
        )
        with pytest.raises(ClientError):
            await service.head_object(bucket='temp-upload', key='forbidden.pdf')

    async def test_put_object_uses_internal_endpoint(self) -> None:
        mock_client = MagicMock()
        mock_client.put_object = AsyncMock(return_value={})
        mock_session = MagicMock()
        mock_session.client = MagicMock(return_value=_make_client_context(mock_client))

        service = S3StorageService(
            session=mock_session,
            internal_endpoint_url='http://rustfs:9000',
            public_endpoint_url='http://localhost:9000',
        )

        await service.put_object(
            bucket='main-storage',
            key='reports/1/data.csv',
            body=b'col1,col2\n1,2\n',
            content_type='text/csv',
        )

        assert mock_session.client.call_args.kwargs['endpoint_url'] == 'http://rustfs:9000'
        mock_client.put_object.assert_awaited_once_with(
            Bucket='main-storage',
            Key='reports/1/data.csv',
            Body=b'col1,col2\n1,2\n',
            ContentType='text/csv',
        )

    async def test_get_object_bytes_reads_body_stream(self) -> None:
        body_stream = MagicMock()
        body_stream.__aenter__ = AsyncMock(return_value=body_stream)
        body_stream.__aexit__ = AsyncMock(return_value=False)
        body_stream.read = AsyncMock(return_value=b'sample pdf bytes')

        mock_client = MagicMock()
        mock_client.get_object = AsyncMock(return_value={'Body': body_stream})
        mock_session = MagicMock()
        mock_session.client = MagicMock(return_value=_make_client_context(mock_client))

        service = S3StorageService(
            session=mock_session,
            internal_endpoint_url='http://rustfs:9000',
            public_endpoint_url='http://localhost:9000',
        )

        content = await service.get_object_bytes(bucket='temp-upload', key='file.pdf')
        assert content == b'sample pdf bytes'
        assert mock_session.client.call_args.kwargs['endpoint_url'] == 'http://rustfs:9000'

    async def test_delete_object_handles_success_not_found_and_errors(self) -> None:
        mock_client = MagicMock()
        mock_client.delete_object = AsyncMock(return_value={})
        mock_session = MagicMock()
        mock_session.client = MagicMock(return_value=_make_client_context(mock_client))

        service = S3StorageService(
            session=mock_session,
            internal_endpoint_url='http://rustfs:9000',
            public_endpoint_url='http://localhost:9000',
        )

        await service.delete_object(bucket='temp-upload', key='existing.pdf')
        assert mock_session.client.call_args.kwargs['endpoint_url'] == 'http://rustfs:9000'
        mock_client.delete_object.assert_awaited_once_with(Bucket='temp-upload', Key='existing.pdf')

        mock_client.delete_object = AsyncMock(
            side_effect=ClientError(
                {'Error': {'Code': 'NoSuchKey', 'Message': 'Not Found'}, 'ResponseMetadata': {'HTTPStatusCode': 404}},
                'DeleteObject',
            )
        )
        await service.delete_object(bucket='temp-upload', key='gone.pdf')

        mock_client.delete_object = AsyncMock(
            side_effect=ClientError(
                {'Error': {'Code': 'AccessDenied', 'Message': 'Denied'}, 'ResponseMetadata': {'HTTPStatusCode': 403}},
                'DeleteObject',
            )
        )
        with pytest.raises(ClientError):
            await service.delete_object(bucket='temp-upload', key='forbidden.pdf')

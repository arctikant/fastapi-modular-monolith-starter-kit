import asyncio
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


class TestS3StorageServicePooling:
    @staticmethod
    def _make_service(contexts: list[MagicMock], **kwargs) -> tuple[S3StorageService, MagicMock]:
        mock_session = MagicMock()
        mock_session.client = MagicMock(side_effect=contexts)
        service = S3StorageService(
            session=mock_session,
            internal_endpoint_url='http://rustfs:9000',
            public_endpoint_url='http://localhost:9000',
            **kwargs,
        )
        return service, mock_session

    @staticmethod
    def _make_client() -> MagicMock:
        client = MagicMock()
        client.head_object = AsyncMock(return_value={'ContentLength': 1})
        client.delete_object = AsyncMock(return_value={})
        client.generate_presigned_url = AsyncMock(return_value='http://localhost:9000/b/k?sig=1')
        return client

    async def test_internal_client_is_reused_across_calls(self) -> None:
        ctx = _make_client_context(self._make_client())
        service, mock_session = self._make_service([ctx])

        await service.head_object(bucket='b', key='k1')
        await service.head_object(bucket='b', key='k2')
        await service.delete_object(bucket='b', key='k3')

        assert mock_session.client.call_count == 1
        assert mock_session.client.call_args.kwargs['endpoint_url'] == 'http://rustfs:9000'

    async def test_internal_and_public_clients_are_separate(self) -> None:
        service, mock_session = self._make_service(
            [_make_client_context(self._make_client()), _make_client_context(self._make_client())]
        )

        await service.head_object(bucket='b', key='k')
        await service.generate_presigned_put_url(
            bucket='b', key='k', content_type='text/plain', content_length=1, expires_in=60
        )
        await service.generate_presigned_get_url(bucket='b', key='k', expires_in=60)

        assert mock_session.client.call_count == 2
        endpoints = {call.kwargs['endpoint_url'] for call in mock_session.client.call_args_list}
        assert endpoints == {'http://rustfs:9000', 'http://localhost:9000'}

    async def test_close_releases_clients_is_idempotent_and_allows_reopen(self) -> None:
        first_ctx = _make_client_context(self._make_client())
        second_ctx = _make_client_context(self._make_client())
        service, mock_session = self._make_service([first_ctx, second_ctx])

        await service.head_object(bucket='b', key='k')
        await service.close()
        first_ctx.__aexit__.assert_awaited_once()

        await service.close()
        first_ctx.__aexit__.assert_awaited_once()

        await service.head_object(bucket='b', key='k')
        assert mock_session.client.call_count == 2

    async def test_close_without_open_clients_is_noop(self) -> None:
        service, mock_session = self._make_service([])

        await service.close()

        mock_session.client.assert_not_called()

    async def test_max_pool_connections_is_applied_to_client_config(self) -> None:
        service, mock_session = self._make_service([_make_client_context(self._make_client())], max_pool_connections=25)

        await service.head_object(bucket='b', key='k')

        assert mock_session.client.call_args.kwargs['config'].max_pool_connections == 25

    def test_get_storage_service_returns_singleton(self) -> None:
        from app.core.services.storage import get_storage_service

        assert get_storage_service() is get_storage_service()

    async def test_concurrent_cold_start_opens_single_client(self) -> None:
        client = self._make_client()
        ctx = _make_client_context(client)

        async def delayed_enter(*_args: object) -> MagicMock:
            await asyncio.sleep(0)
            return client

        ctx.__aenter__ = AsyncMock(side_effect=delayed_enter)
        service, mock_session = self._make_service([ctx])

        await asyncio.gather(
            service.head_object(bucket='b', key='k1'),
            service.head_object(bucket='b', key='k2'),
            service.delete_object(bucket='b', key='k3'),
        )

        assert mock_session.client.call_count == 1

    async def test_close_waits_for_inflight_client_open_and_closes_it(self) -> None:
        first_client = self._make_client()
        first_ctx = _make_client_context(first_client)
        second_ctx = _make_client_context(self._make_client())
        entered = asyncio.Event()
        release = asyncio.Event()

        async def slow_enter(*_args: object) -> MagicMock:
            entered.set()
            await release.wait()
            return first_client

        first_ctx.__aenter__ = AsyncMock(side_effect=slow_enter)
        service, mock_session = self._make_service([first_ctx, second_ctx])

        head_task = asyncio.create_task(service.head_object(bucket='b', key='k1'))
        await asyncio.wait_for(entered.wait(), timeout=2)

        close_task = asyncio.create_task(service.close())
        await asyncio.sleep(0)
        assert first_ctx.__aexit__.await_count == 0

        release.set()
        await asyncio.gather(head_task, close_task)

        first_ctx.__aexit__.assert_awaited_once()
        await service.head_object(bucket='b', key='k2')
        assert mock_session.client.call_count == 2

    @pytest.mark.parametrize('pool_size', [0, -1])
    def test_invalid_max_pool_connections_raises(self, pool_size: int) -> None:
        with pytest.raises(ValueError, match='max_pool_connections must be >= 1'):
            S3StorageService(session=MagicMock(), max_pool_connections=pool_size)

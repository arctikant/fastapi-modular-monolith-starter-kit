import asyncio
import json
import logging
import uuid
from collections.abc import AsyncIterator
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, Mock, patch

import anyio
import pytest
import structlog
from fastapi import FastAPI, Request
from fastapi.responses import StreamingResponse
from httpx import ASGITransport, AsyncClient
from starlette.datastructures import Headers
from starlette.middleware.base import BaseHTTPMiddleware
from starlette.types import Message, Receive, Scope, Send

from app.core import middlewares
from app.core.exception_handlers import ExceptionHandlers
from app.core.middlewares import LoggingMiddleware
from app.core.services.log.providers.structlog.service import StructLogService
from app.core.services.log.providers.structlog.setup import configure_logging


def _cleanup_logger(logger_name: str) -> None:
    stdlib_logger = logging.getLogger(logger_name)
    for handler in list(stdlib_logger.handlers):
        handler.close()
        stdlib_logger.removeHandler(handler)


class TestLoggingMiddleware:
    def test_is_pure_asgi_middleware(self) -> None:
        assert not issubclass(LoggingMiddleware, BaseHTTPMiddleware)

    @pytest.mark.parametrize('scope_type', ['lifespan', 'websocket'])
    async def test_non_http_scopes_pass_through_without_logging(self, scope_type: str) -> None:
        called_with: list[tuple[Scope, Receive, Send]] = []

        async def downstream(scope: Scope, receive: Receive, send: Send) -> None:
            called_with.append((scope, receive, send))

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'lifespan.startup'}

        async def dummy_send(_message: Any) -> None:
            pass

        middleware = LoggingMiddleware(downstream)
        scope: Scope = {'type': scope_type}

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            await middleware(scope, dummy_receive, dummy_send)

        assert len(called_with) == 1
        assert called_with[0][0] is scope
        mock_log.assert_not_called()

    async def test_http_request_generates_request_id_binds_context_and_unbinds(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        logger_name = 'test_middleware_context'
        try:
            configured = configure_logging(
                log_handlers=['stream'],
                log_level='INFO',
                log_dir=tmp_path / 'unused',
                environment='production',
                logger_name=logger_name,
            )
            route_logger = StructLogService(configured)
            captured_state_ids: list[str] = []

            test_app = FastAPI()
            test_app.add_middleware(LoggingMiddleware)

            @test_app.get('/ping')
            async def ping(request: Request) -> dict[str, str]:
                captured_state_ids.append(request.state.request_id)
                await route_logger.a_info('inside_route')
                return {'request_id': request.state.request_id}

            with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
                async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
                    response = await client.get('/ping')

                # Emit a log after request completion to confirm contextvars were unbound.
                await route_logger.a_info('after_request')

            assert response.status_code == 200
            header_request_id = response.headers['X-Request-ID']
            assert str(uuid.UUID(header_request_id)) == header_request_id
            assert captured_state_ids == [header_request_id]
            assert response.json() == {'request_id': header_request_id}
            assert 'request_id' not in structlog.contextvars.get_contextvars()

            captured = capsys.readouterr()
            log_lines = [json.loads(line) for line in captured.err.strip().splitlines()]
            assert len(log_lines) == 2
            assert log_lines[0]['event'] == 'inside_route'
            assert log_lines[0]['request_id'] == header_request_id
            assert log_lines[1]['event'] == 'after_request'
            assert 'request_id' not in log_lines[1]

            mock_log.assert_called_once()
            _, kwargs = mock_log.call_args
            assert mock_log.call_args.args == ('request',)
            assert kwargs['method'] == 'GET'
            assert kwargs['path'] == '/ping'
            assert kwargs['status_code'] == 200
            assert isinstance(kwargs['duration_ms'], float)
            assert kwargs['duration_ms'] >= 0
            assert 'aborted' not in kwargs
            assert 'error' not in kwargs
        finally:
            _cleanup_logger(logger_name)

    async def test_preserves_valid_incoming_request_id(self) -> None:
        test_app = FastAPI()
        test_app.add_middleware(LoggingMiddleware)
        seen_ids: list[str] = []

        @test_app.get('/echo')
        async def echo(request: Request) -> dict[str, str]:
            seen_ids.append(request.state.request_id)
            return {'ok': 'true'}

        valid_id = 'trace-123_abc.XYZ'
        with patch.object(middlewares.logger, 'info', new_callable=Mock):
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
                response = await client.get('/echo', headers={'X-Request-ID': valid_id})

        assert response.status_code == 200
        assert response.headers['X-Request-ID'] == valid_id
        assert seen_ids == [valid_id]

    @pytest.mark.parametrize(
        'invalid_id',
        [
            'bad value with spaces',
            'abc\tdef',
            'x' * 129,
            '',
            'bad/slash',
        ],
    )
    async def test_rejects_invalid_incoming_request_id(self, invalid_id: str) -> None:
        async def ok_app(scope: Scope, _receive: Receive, send: Send) -> None:
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            await send({'type': 'http.response.body', 'body': b'ok'})
            assert scope['state']['request_id'] != invalid_id

        sent_messages: list[Message] = []

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'http.request'}

        async def capture_send(message: Message) -> None:
            sent_messages.append(message)

        middleware = LoggingMiddleware(ok_app)
        scope: Scope = {
            'type': 'http',
            'method': 'GET',
            'path': '/check',
            'headers': [(b'x-request-id', invalid_id.encode('latin-1'))],
        }

        with patch.object(middlewares.logger, 'info', new_callable=Mock):
            await middleware(scope, dummy_receive, capture_send)

        generated = scope['state']['request_id']
        assert generated != invalid_id
        assert str(uuid.UUID(generated)) == generated
        assert Headers(scope=sent_messages[0])['X-Request-ID'] == generated

    async def test_rejects_crlf_injection_in_request_id(self) -> None:
        test_app = FastAPI()
        test_app.add_middleware(LoggingMiddleware)

        @test_app.get('/crlf')
        async def crlf_route() -> dict[str, str]:
            return {'ok': 'true'}

        # Validate _resolve_request_id directly because httpx validates outgoing CRLF headers.
        middleware = LoggingMiddleware(test_app)
        scope: Scope = {
            'type': 'http',
            'method': 'GET',
            'path': '/crlf',
            'headers': [(b'x-request-id', b'abc\r\ndef')],
        }
        resolved = middleware._resolve_request_id(scope)
        assert resolved != 'abc\r\ndef'
        assert str(uuid.UUID(resolved)) == resolved

    async def test_query_string_is_stripped_from_logs(self) -> None:
        test_app = FastAPI()
        test_app.add_middleware(LoggingMiddleware)

        @test_app.get('/verify-email')
        async def verify_email(token: str) -> dict[str, bool]:
            return {'received': bool(token)}

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
                response = await client.get('/verify-email?token=super-secret')

        assert response.status_code == 200
        mock_log.assert_called_once()
        args, kwargs = mock_log.call_args
        assert kwargs['path'] == '/verify-email'
        serialized = json.dumps({'args': args, 'kwargs': kwargs})
        assert 'super-secret' not in serialized

    async def test_root_path_is_not_doubled(self) -> None:
        async def ok_app(_scope: Scope, _receive: Receive, send: Send) -> None:
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            await send({'type': 'http.response.body', 'body': b'ok'})

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'http.request'}

        async def dummy_send(_message: Message) -> None:
            pass

        middleware = LoggingMiddleware(ok_app)
        # Uvicorn already includes root_path in scope['path'].
        scope: Scope = {
            'type': 'http',
            'method': 'GET',
            'root_path': '/api',
            'path': '/api/v1/items',
            'headers': [],
        }

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            await middleware(scope, dummy_receive, dummy_send)

        mock_log.assert_called_once()
        assert mock_log.call_args.kwargs['path'] == '/api/v1/items'

    async def test_streaming_response_streams_intact(self) -> None:
        test_app = FastAPI()
        test_app.add_middleware(LoggingMiddleware)

        async def chunk_generator() -> AsyncIterator[bytes]:
            yield b'chunk1'
            yield b'chunk2'

        @test_app.get('/stream')
        async def stream() -> StreamingResponse:
            return StreamingResponse(chunk_generator(), media_type='text/plain')

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
                response = await client.get('/stream')

        assert response.status_code == 200
        assert response.content == b'chunk1chunk2'
        assert str(uuid.UUID(response.headers['X-Request-ID'])) == response.headers['X-Request-ID']

        mock_log.assert_called_once()
        _, kwargs = mock_log.call_args
        assert kwargs['status_code'] == 200
        assert kwargs['duration_ms'] >= 0

    async def test_duration_ms_excludes_post_response_work(self) -> None:
        clock = 1.0

        async def app_with_post_response_work(_scope: Scope, _receive: Receive, send: Send) -> None:
            nonlocal clock
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            clock = 1.005
            await send({'type': 'http.response.body', 'body': b'part1', 'more_body': True})
            clock = 1.015
            await send({'type': 'http.response.body', 'body': b'part2', 'more_body': False})
            # Simulate post-response work (e.g., BackgroundTasks) running after body completion.
            clock = 1.5

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'http.request'}

        async def dummy_send(_message: Message) -> None:
            pass

        middleware = LoggingMiddleware(app_with_post_response_work)
        scope: Scope = {'type': 'http', 'method': 'GET', 'path': '/events', 'headers': []}

        with (
            patch.object(middlewares.time, 'perf_counter', side_effect=lambda: clock),
            patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log,
        ):
            await middleware(scope, dummy_receive, dummy_send)

        mock_log.assert_called_once()
        _, kwargs = mock_log.call_args
        assert kwargs['status_code'] == 200
        assert kwargs['duration_ms'] == 15.0

    async def test_cancelled_request_logs_aborted_and_reraises(self) -> None:
        async def cancelled_app(_scope: Scope, _receive: Receive, _send: Send) -> None:
            raise asyncio.CancelledError

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'http.request'}

        async def dummy_send(_message: Message) -> None:
            pass

        middleware = LoggingMiddleware(cancelled_app)
        scope: Scope = {'type': 'http', 'method': 'GET', 'path': '/disconnect', 'headers': []}

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            with pytest.raises(asyncio.CancelledError):
                await middleware(scope, dummy_receive, dummy_send)

        mock_log.assert_called_once()
        _, kwargs = mock_log.call_args
        assert kwargs['method'] == 'GET'
        assert kwargs['path'] == '/disconnect'
        assert kwargs['status_code'] is None
        assert kwargs['aborted'] is True
        assert 'error' not in kwargs

    async def test_cancelled_anyio_cancel_scope_still_logs_synchronously(self) -> None:
        cancel_scope = anyio.CancelScope()

        async def cancelling_app(_scope: Scope, _receive: Receive, _send: Send) -> None:
            cancel_scope.cancel()
            await anyio.sleep(0)

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'http.request'}

        async def dummy_send(_message: Message) -> None:
            pass

        middleware = LoggingMiddleware(cancelling_app)
        scope: Scope = {'type': 'http', 'method': 'GET', 'path': '/timeout', 'headers': []}

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            with cancel_scope:
                await middleware(scope, dummy_receive, dummy_send)

        mock_log.assert_called_once()
        _, kwargs = mock_log.call_args
        assert kwargs['path'] == '/timeout'
        assert kwargs['status_code'] is None
        assert kwargs['aborted'] is True
        assert 'error' not in kwargs

    async def test_unhandled_exception_logs_500_and_reraises(self) -> None:
        async def failing_app(_scope: Scope, _receive: Receive, _send: Send) -> None:
            raise RuntimeError('boom')

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'http.request'}

        async def dummy_send(_message: Any) -> None:
            pass

        middleware = LoggingMiddleware(failing_app)
        scope: Scope = {'type': 'http', 'method': 'POST', 'path': '/explode', 'headers': []}

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            with pytest.raises(RuntimeError, match='boom'):
                await middleware(scope, dummy_receive, dummy_send)

        mock_log.assert_called_once()
        _, kwargs = mock_log.call_args
        assert kwargs['method'] == 'POST'
        assert kwargs['path'] == '/explode'
        assert kwargs['status_code'] == 500
        assert kwargs['error'] is True
        assert 'aborted' not in kwargs

    async def test_mid_stream_exception_preserves_status_and_marks_error(self) -> None:
        async def stream_then_fail(_scope: Scope, _receive: Receive, send: Send) -> None:
            await send({'type': 'http.response.start', 'status': 200, 'headers': []})
            await send({'type': 'http.response.body', 'body': b'chunk1', 'more_body': True})
            raise RuntimeError('stream broke')

        async def dummy_receive() -> dict[str, Any]:
            return {'type': 'http.request'}

        async def dummy_send(_message: Message) -> None:
            pass

        middleware = LoggingMiddleware(stream_then_fail)
        scope: Scope = {'type': 'http', 'method': 'GET', 'path': '/stream-fail', 'headers': []}

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            with pytest.raises(RuntimeError, match='stream broke'):
                await middleware(scope, dummy_receive, dummy_send)

        mock_log.assert_called_once()
        _, kwargs = mock_log.call_args
        assert kwargs['method'] == 'GET'
        assert kwargs['path'] == '/stream-fail'
        assert kwargs['status_code'] == 200
        assert kwargs['error'] is True
        assert 'aborted' not in kwargs

    async def test_fastapi_unhandled_exception_correlates_header_and_logs(self) -> None:
        test_app = FastAPI()
        test_app.add_middleware(LoggingMiddleware)
        for exception_class, handler in ExceptionHandlers.get_handlers().items():
            test_app.add_exception_handler(exception_class, handler)

        @test_app.get('/crash')
        async def crash() -> None:
            raise RuntimeError('unexpected failure')

        captured_request_ids: list[str | None] = []
        original_bind_context = middlewares.logger.bind_context

        def spy_bind_context(**kwargs: Any):
            captured_request_ids.append(kwargs.get('request_id'))
            return original_bind_context(**kwargs)

        with (
            patch.object(middlewares.logger, 'bind_context', side_effect=spy_bind_context),
            patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_info,
            patch('app.core.exception_handlers.logger.a_exception', new_callable=AsyncMock) as mock_exc,
        ):
            async with AsyncClient(
                transport=ASGITransport(app=test_app, raise_app_exceptions=False),
                base_url='http://test',
            ) as client:
                response = await client.get('/crash')

        assert response.status_code == 500
        header_request_id = response.headers['X-Request-ID']
        assert str(uuid.UUID(header_request_id)) == header_request_id
        assert captured_request_ids == [header_request_id]

        mock_info.assert_called_once()
        _, info_kwargs = mock_info.call_args
        assert info_kwargs['status_code'] == 500
        assert info_kwargs['path'] == '/crash'

        mock_exc.assert_awaited_once_with('unhandled_exception', request_id=header_request_id)

    @pytest.mark.parametrize('probe_path', ['/health', '/ready'])
    async def test_quiet_probe_paths_skip_success_access_log(self, probe_path: str) -> None:
        test_app = FastAPI()
        test_app.add_middleware(LoggingMiddleware)
        seen_ids: list[str] = []

        @test_app.get(probe_path)
        async def probe(request: Request) -> dict[str, str]:
            seen_ids.append(request.state.request_id)
            return {'status': 'ok'}

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
                response = await client.get(probe_path)

        assert response.status_code == 200
        header_request_id = response.headers['X-Request-ID']
        assert str(uuid.UUID(header_request_id)) == header_request_id
        assert seen_ids == [header_request_id]
        mock_log.assert_not_called()

    async def test_quiet_probe_path_logs_when_status_is_503(self) -> None:
        from fastapi.responses import JSONResponse

        test_app = FastAPI()
        test_app.add_middleware(LoggingMiddleware)

        @test_app.get('/ready')
        async def failing_ready() -> JSONResponse:
            return JSONResponse({'status': 'error'}, status_code=503)

        with patch.object(middlewares.logger, 'info', new_callable=Mock) as mock_log:
            async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
                response = await client.get('/ready')

        assert response.status_code == 503
        mock_log.assert_called_once()
        _, kwargs = mock_log.call_args
        assert kwargs['path'] == '/ready'
        assert kwargs['status_code'] == 503

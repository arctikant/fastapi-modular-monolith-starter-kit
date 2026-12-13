import json
import logging
from pathlib import Path
from unittest.mock import AsyncMock, Mock

import pytest

from app.core.services.log.providers.structlog.service import StructLogService
from app.core.services.log.providers.structlog.setup import configure_logging


class TestStructLogService:
    # Fixtures

    @pytest.fixture
    def mock_logger(self) -> Mock:
        return Mock()

    @pytest.fixture
    def mock_async_logger(self) -> AsyncMock:
        return AsyncMock()

    @pytest.fixture
    def log_service(self, mock_logger: Mock) -> StructLogService:
        return StructLogService(mock_logger)

    @pytest.fixture
    def async_log_service(self, mock_async_logger: AsyncMock) -> StructLogService:
        return StructLogService(mock_async_logger)

    # Tests

    def test_log(self, mock_logger: Mock, log_service: StructLogService) -> None:
        log_service.log(logging.INFO, 'msg', 15, abc='abc')
        mock_logger.log.assert_called_once_with(logging.INFO, 'msg', 15, abc='abc')

    def test_debug(self, mock_logger: Mock, log_service: StructLogService) -> None:
        log_service.debug('msg', 15, abc='abc')
        mock_logger.debug.assert_called_once_with('msg', 15, abc='abc')

    def test_info(self, mock_logger: Mock, log_service: StructLogService) -> None:
        log_service.info('msg', 15, abc='abc')
        mock_logger.info.assert_called_once_with('msg', 15, abc='abc')

    def test_warning(self, mock_logger: Mock, log_service: StructLogService) -> None:
        log_service.warning('msg', 15, abc='abc')
        mock_logger.warning.assert_called_once_with('msg', 15, abc='abc')

    def test_error(self, mock_logger: Mock, log_service: StructLogService) -> None:
        log_service.error('msg', 15, abc='abc')
        mock_logger.error.assert_called_once_with('msg', 15, abc='abc')

    def test_critical(self, mock_logger: Mock, log_service: StructLogService) -> None:
        log_service.critical('msg', 15, abc='abc')
        mock_logger.critical.assert_called_once_with('msg', 15, abc='abc')

    def test_exception(self, mock_logger: Mock, log_service: StructLogService) -> None:
        log_service.exception('msg', 15, abc='abc')
        mock_logger.exception.assert_called_once_with('msg', 15, abc='abc')

    async def test_a_debug(self, mock_async_logger: AsyncMock, async_log_service: StructLogService) -> None:
        await async_log_service.a_debug('msg', 15, abc='abc')
        mock_async_logger.adebug.assert_called_once_with('msg', 15, abc='abc')

    async def test_a_info(self, mock_async_logger: AsyncMock, async_log_service: StructLogService) -> None:
        await async_log_service.a_info('msg', 15, abc='abc')
        mock_async_logger.ainfo.assert_called_once_with('msg', 15, abc='abc')

    async def test_a_warning(self, mock_async_logger: AsyncMock, async_log_service: StructLogService) -> None:
        await async_log_service.a_warning('msg', 15, abc='abc')
        mock_async_logger.awarning.assert_called_once_with('msg', 15, abc='abc')

    async def test_a_error(self, mock_async_logger: AsyncMock, async_log_service: StructLogService) -> None:
        await async_log_service.a_error('msg', 15, abc='abc')
        mock_async_logger.aerror.assert_called_once_with('msg', 15, abc='abc')

    async def test_a_critical(self, mock_async_logger: AsyncMock, async_log_service: StructLogService) -> None:
        await async_log_service.a_critical('msg', 15, abc='abc')
        mock_async_logger.acritical.assert_called_once_with('msg', 15, abc='abc')

    async def test_a_exception(self, mock_async_logger: AsyncMock, async_log_service: StructLogService) -> None:
        await async_log_service.a_exception('msg', 15, abc='abc')
        mock_async_logger.aexception.assert_called_once_with('msg', 15, abc='abc')


class TestConfigureLogging:
    def _cleanup_logger(self, logger_name: str) -> None:
        stdlib_logger = logging.getLogger(logger_name)
        for handler in list(stdlib_logger.handlers):
            handler.close()
            stdlib_logger.removeHandler(handler)

    def test_stream_only_does_not_create_log_dir(self, tmp_path: Path) -> None:
        missing_dir = tmp_path / 'should_not_exist'
        logger_name = 'test_stream_only'
        try:
            configure_logging(
                log_handlers=['stream'],
                log_level='INFO',
                log_dir=missing_dir,
                environment='testing',
                logger_name=logger_name,
            )
            assert not missing_dir.exists()
        finally:
            self._cleanup_logger(logger_name)

    def test_file_handler_creates_dir_and_writes_json_with_caller_info(self, tmp_path: Path) -> None:
        log_dir = tmp_path / 'logs'
        logger_name = 'test_file_json'
        try:
            configured = configure_logging(
                log_handlers=['file'],
                log_level='INFO',
                log_dir=log_dir,
                environment='production',
                logger_name=logger_name,
            )
            service = StructLogService(configured)

            def emit_sample_log() -> None:
                service.info('file_event', item_id=42)

            emit_sample_log()

            for handler in logging.getLogger(logger_name).handlers:
                handler.flush()

            log_file = log_dir / 'app.log'
            assert log_dir.is_dir()
            assert log_file.is_file()

            payload = json.loads(log_file.read_text().strip())
            assert payload['event'] == 'file_event'
            assert payload['item_id'] == 42
            assert payload['level'] == 'info'
            assert payload['func_name'] == 'emit_sample_log'
        finally:
            self._cleanup_logger(logger_name)

    def test_production_stream_outputs_valid_json(self, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
        logger_name = 'test_prod_stream'
        try:
            configured = configure_logging(
                log_handlers=['stream'],
                log_level='INFO',
                log_dir=tmp_path / 'unused',
                environment='production',
                logger_name=logger_name,
            )
            service = StructLogService(configured)
            service.info('stream_event', ok=True)

            captured = capsys.readouterr()
            payload = json.loads(captured.err.strip())
            assert payload['event'] == 'stream_event'
            assert payload['ok'] is True
            assert payload['level'] == 'info'
        finally:
            self._cleanup_logger(logger_name)

    async def test_bind_context_injects_and_restores_contextvars(
        self, capsys: pytest.CaptureFixture[str], tmp_path: Path
    ) -> None:
        logger_name = 'test_bind_context'
        try:
            configured = configure_logging(
                log_handlers=['stream'],
                log_level='INFO',
                log_dir=tmp_path / 'unused',
                environment='production',
                logger_name=logger_name,
            )
            service = StructLogService(configured)

            with service.bind_context(request_id='req-123'):
                service.info('sync_bound')
                await service.a_info('async_bound')

            await service.a_info('after_unbind')

            captured = capsys.readouterr()
            lines = [json.loads(line) for line in captured.err.strip().splitlines()]
            assert len(lines) == 3

            assert lines[0]['event'] == 'sync_bound'
            assert lines[0]['request_id'] == 'req-123'
            assert lines[1]['event'] == 'async_bound'
            assert lines[1]['request_id'] == 'req-123'
            assert lines[2]['event'] == 'after_unbind'
            assert 'request_id' not in lines[2]
        finally:
            self._cleanup_logger(logger_name)

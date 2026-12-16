import importlib
import inspect
from typing import get_type_hints
from unittest.mock import AsyncMock, MagicMock, patch

from taskiq import InMemoryBroker, TaskiqMessage, TaskiqScheduler, TaskiqState
from taskiq.formatters.json_formatter import JSONFormatter
from taskiq.receiver.params_parser import parse_params
from taskiq.schedule_sources import LabelScheduleSource
from taskiq.serializers import JSONSerializer
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

from app.core.queue import broker as core_broker
from app.core.queue import close_queue, init_queue
from app.core.queue import setup as queue_setup
from app.core.services.mail.base_service import EmailData
from app.core.services.mail.providers.aiosmtplib.tasks import send_email_task


class TestTaskiqSetupAndLifecycle:
    def test_scheduler_binds_broker_with_label_schedule_source(self) -> None:
        assert isinstance(queue_setup.scheduler, TaskiqScheduler)
        assert queue_setup.scheduler.broker is queue_setup.broker
        assert any(isinstance(source, LabelScheduleSource) for source in queue_setup.scheduler.sources)

    def test_app_core_tasks_imports_without_circular_import(self) -> None:
        module = importlib.import_module('app.core.tasks')
        assert hasattr(module, 'tasks')

        mail_task = core_broker.find_task('mail.send')
        cleanup_task = core_broker.find_task('files.cleanup_expired_files')
        assert mail_task is send_email_task
        assert cleanup_task is not None
        assert cleanup_task.labels['schedule'] == [{'cron': '0 3 * * *'}]

    def test_send_email_task_preserves_signature_and_roundtrips_email_data(self) -> None:
        signature = inspect.signature(send_email_task.original_func)
        type_hints = get_type_hints(send_email_task.original_func)
        formatter = JSONFormatter()
        payload = EmailData(subject='Verify', recipient='user@example.com')

        broker_msg = formatter.dumps(
            TaskiqMessage(
                task_id='task-1',
                task_name='mail.send',
                labels={},
                args=[],
                kwargs={'content': '<p>Hello</p>', 'email_data': payload},
            )
        )
        decoded = formatter.loads(broker_msg.message)
        parse_params(signature, type_hints, decoded)

        assert decoded.kwargs['content'] == '<p>Hello</p>'
        assert decoded.kwargs['email_data'] == payload
        assert isinstance(decoded.kwargs['email_data'], EmailData)

    def test_build_broker_returns_in_memory_broker_in_testing(self) -> None:
        built_broker = queue_setup.build_broker(environment='testing')

        assert isinstance(built_broker, InMemoryBroker)

    async def test_build_broker_returns_redis_stream_broker_in_production(self) -> None:
        built_broker = queue_setup.build_broker(
            environment='production',
            broker_url='redis://localhost:6379/1',
            result_backend_url='redis://localhost:6379/2',
            socket_timeout=2.0,
        )
        try:
            assert isinstance(built_broker, RedisStreamBroker)
            assert built_broker.consumer_id == '0'
            assert built_broker.count == queue_setup.QUEUE_XREAD_COUNT
            assert built_broker.idle_timeout == queue_setup.QUEUE_IDLE_TIMEOUT_MS
            assert built_broker.maxlen == queue_setup.QUEUE_STREAM_MAXLEN
            assert built_broker.approximate is True
            assert built_broker.block == queue_setup.QUEUE_XREAD_BLOCK_MS
            assert built_broker.unacknowledged_lock_timeout == queue_setup.QUEUE_UNACK_LOCK_TIMEOUT_SECONDS
            assert built_broker.connection_pool.connection_kwargs['socket_timeout'] == 5.0

            assert isinstance(built_broker.result_backend, RedisAsyncResultBackend)
            assert built_broker.result_backend.result_ex_time == queue_setup.QUEUE_RESULT_TTL_SECONDS
            assert isinstance(built_broker.result_backend.serializer, JSONSerializer)
            assert built_broker.result_backend.redis_pool.connection_kwargs['socket_timeout'] == 2.0
        finally:
            await built_broker.shutdown()

    async def test_init_and_close_queue_manage_non_worker_stream_broker(self) -> None:
        mock_broker = MagicMock(spec=RedisStreamBroker)
        mock_broker.is_worker_process = False
        mock_broker.is_scheduler_process = False
        mock_broker.startup = AsyncMock()
        mock_broker.shutdown = AsyncMock()

        with patch('app.core.queue.setup.broker', mock_broker):
            await init_queue()
            await close_queue()

        mock_broker.startup.assert_awaited_once()
        mock_broker.shutdown.assert_awaited_once()

    async def test_init_and_close_queue_skip_worker_scheduler_and_in_memory_brokers(self) -> None:
        worker_broker = MagicMock(spec=RedisStreamBroker)
        worker_broker.is_worker_process = True
        worker_broker.is_scheduler_process = False
        worker_broker.startup = AsyncMock()
        worker_broker.shutdown = AsyncMock()

        with patch('app.core.queue.setup.broker', worker_broker):
            await init_queue()
            await close_queue()

        worker_broker.startup.assert_not_awaited()
        worker_broker.shutdown.assert_not_awaited()

        scheduler_broker = MagicMock(spec=RedisStreamBroker)
        scheduler_broker.is_worker_process = False
        scheduler_broker.is_scheduler_process = True
        scheduler_broker.startup = AsyncMock()
        scheduler_broker.shutdown = AsyncMock()

        with patch('app.core.queue.setup.broker', scheduler_broker):
            await init_queue()
            await close_queue()

        scheduler_broker.startup.assert_not_awaited()
        scheduler_broker.shutdown.assert_not_awaited()

        in_memory_broker = InMemoryBroker()
        in_memory_broker.is_worker_process = False
        in_memory_broker.is_scheduler_process = False
        with (
            patch('app.core.queue.setup.broker', in_memory_broker),
            patch.object(in_memory_broker, 'startup', new_callable=AsyncMock) as mock_startup,
            patch.object(in_memory_broker, 'shutdown', new_callable=AsyncMock) as mock_shutdown,
        ):
            await init_queue()
            await close_queue()

        mock_startup.assert_not_awaited()
        mock_shutdown.assert_not_awaited()

    async def test_worker_shutdown_disposes_engine_and_closes_services(self) -> None:
        state = MagicMock(spec=TaskiqState)
        mock_engine = MagicMock()
        mock_engine.dispose = AsyncMock()
        with (
            patch('app.core.queue.setup.engine', mock_engine),
            patch('app.core.queue.setup.close_storage_service', new_callable=AsyncMock) as mock_close_storage,
            patch('app.core.queue.setup.close_cache_service', new_callable=AsyncMock) as mock_close_cache,
        ):
            result = queue_setup._close_services_on_worker_shutdown(state)
            assert result is not None
            await result

        mock_close_cache.assert_awaited_once()
        mock_close_storage.assert_awaited_once()
        mock_engine.dispose.assert_awaited_once()

    async def test_worker_shutdown_runs_all_cleanups_if_one_fails(self) -> None:
        state = MagicMock(spec=TaskiqState)
        mock_engine = MagicMock()
        mock_engine.dispose = AsyncMock()
        mock_logger = MagicMock()
        mock_logger.a_exception = AsyncMock()
        with (
            patch('app.core.queue.setup.engine', mock_engine),
            patch('app.core.queue.setup.get_log_service', return_value=mock_logger),
            patch('app.core.queue.setup.close_storage_service', new_callable=AsyncMock) as mock_close_storage,
            patch(
                'app.core.queue.setup.close_cache_service',
                new_callable=AsyncMock,
                side_effect=RuntimeError('redis down'),
            ) as mock_close_cache,
        ):
            result = queue_setup._close_services_on_worker_shutdown(state)
            assert result is not None
            await result

        mock_close_cache.assert_awaited_once()
        mock_logger.a_exception.assert_awaited_once_with('worker_shutdown_cleanup_failed', service='cache')
        mock_close_storage.assert_awaited_once()
        mock_engine.dispose.assert_awaited_once()

import importlib
from typing import Any, ClassVar
from unittest.mock import AsyncMock, MagicMock, patch

from taskiq import InMemoryBroker, TaskiqScheduler, TaskiqState
from taskiq.schedule_sources import LabelScheduleSource
from taskiq.serializers import JSONSerializer
from taskiq_redis import RedisAsyncResultBackend, RedisStreamBroker

from app.core.services.queue import BaseTask, close_queue_service, init_queue_service
from app.core.services.queue.providers.taskiq import setup as taskiq_setup
from app.core.services.queue.providers.taskiq.decorators import TaskiqQueuedDecorator


class UnscheduledDummyTask(BaseTask):
    __task_name__ = 'dummy.unscheduled'

    async def run(self, value: int) -> int:
        return value + 1


class ScheduledDummyTask(BaseTask):
    __task_name__ = 'dummy.scheduled'
    __schedule__: ClassVar[list[dict[str, Any]]] = [{'cron': '* * * * *'}]

    async def run(self) -> str:
        return 'ok'


class StatefulDummyTask(BaseTask):
    __task_name__ = 'dummy.stateful'
    init_count: ClassVar[int] = 0

    def __init__(self) -> None:
        type(self).init_count += 1
        self.calls = 0

    async def run(self, value: int) -> int:
        """Increment instance counter and return total."""
        self.calls += 1
        return value + self.calls


class TestTaskiqQueuedDecorator:
    def test_base_task_get_schedule_returns_empty_list_by_default(self) -> None:
        assert UnscheduledDummyTask.get_schedule() == []

    def test_base_task_get_schedule_returns_schedule_when_defined(self) -> None:
        assert ScheduledDummyTask.get_schedule() == [{'cron': '* * * * *'}]

    def test_decorator_registers_unscheduled_task_without_schedule_kwarg(self) -> None:
        broker = MagicMock()
        decorator = TaskiqQueuedDecorator(broker)

        result_cls = decorator(UnscheduledDummyTask)

        assert result_cls is UnscheduledDummyTask
        broker.register_task.assert_called_once()
        call_kwargs = broker.register_task.call_args.kwargs
        assert call_kwargs['task_name'] == 'dummy.unscheduled'
        assert 'schedule' not in call_kwargs

    def test_decorator_registers_scheduled_task_with_schedule_kwarg(self) -> None:
        broker = MagicMock()
        decorator = TaskiqQueuedDecorator(broker)

        result_cls = decorator(ScheduledDummyTask)

        assert result_cls is ScheduledDummyTask
        broker.register_task.assert_called_once()
        call_kwargs = broker.register_task.call_args.kwargs
        assert call_kwargs['task_name'] == 'dummy.scheduled'
        assert call_kwargs['schedule'] == [{'cron': '* * * * *'}]

    async def test_decorator_instantiates_fresh_task_per_execution(self) -> None:
        StatefulDummyTask.init_count = 0
        broker = MagicMock()
        decorator = TaskiqQueuedDecorator(broker)

        decorator(StatefulDummyTask)

        assert StatefulDummyTask.init_count == 0
        task_wrapper = broker.register_task.call_args.kwargs['func']
        assert task_wrapper.__doc__ == StatefulDummyTask.run.__doc__

        first_result = await task_wrapper(value=10)
        second_result = await task_wrapper(value=10)

        assert first_result == 11
        assert second_result == 11
        assert StatefulDummyTask.init_count == 2

    def test_scheduler_binds_broker_with_label_schedule_source(self) -> None:
        assert isinstance(taskiq_setup.scheduler, TaskiqScheduler)
        assert taskiq_setup.scheduler.broker is taskiq_setup.broker
        assert any(isinstance(source, LabelScheduleSource) for source in taskiq_setup.scheduler.sources)

    def test_app_core_tasks_imports_without_circular_import(self) -> None:
        module = importlib.import_module('app.core.tasks')
        assert hasattr(module, 'tasks')


class TestTaskiqSetupAndLifecycle:
    def test_build_broker_returns_in_memory_broker_in_testing(self) -> None:
        broker = taskiq_setup.build_broker(environment='testing')

        assert isinstance(broker, InMemoryBroker)

    async def test_build_broker_returns_redis_stream_broker_in_production(self) -> None:
        broker = taskiq_setup.build_broker(
            environment='production',
            broker_url='redis://localhost:6379/1',
            result_backend_url='redis://localhost:6379/2',
            socket_timeout=2.0,
        )
        try:
            assert isinstance(broker, RedisStreamBroker)
            assert broker.consumer_id == '0'
            assert broker.count == taskiq_setup.QUEUE_XREAD_COUNT
            assert broker.idle_timeout == taskiq_setup.QUEUE_IDLE_TIMEOUT_MS
            assert broker.maxlen == taskiq_setup.QUEUE_STREAM_MAXLEN
            assert broker.approximate is True
            assert broker.block == taskiq_setup.QUEUE_XREAD_BLOCK_MS
            assert broker.unacknowledged_lock_timeout == taskiq_setup.QUEUE_UNACK_LOCK_TIMEOUT_SECONDS
            assert broker.connection_pool.connection_kwargs['socket_timeout'] == 5.0

            assert isinstance(broker.result_backend, RedisAsyncResultBackend)
            assert broker.result_backend.result_ex_time == taskiq_setup.QUEUE_RESULT_TTL_SECONDS
            assert isinstance(broker.result_backend.serializer, JSONSerializer)
            assert broker.result_backend.redis_pool.connection_kwargs['socket_timeout'] == 2.0
        finally:
            await broker.shutdown()

    async def test_init_and_close_queue_service_manage_non_worker_stream_broker(self) -> None:
        mock_broker = MagicMock(spec=RedisStreamBroker)
        mock_broker.is_worker_process = False
        mock_broker.is_scheduler_process = False
        mock_broker.startup = AsyncMock()
        mock_broker.shutdown = AsyncMock()

        with patch('app.core.services.queue.providers.taskiq.setup.broker', mock_broker):
            await init_queue_service()
            await close_queue_service()

        mock_broker.startup.assert_awaited_once()
        mock_broker.shutdown.assert_awaited_once()

    async def test_init_and_close_queue_service_skip_worker_scheduler_and_in_memory_brokers(self) -> None:
        worker_broker = MagicMock(spec=RedisStreamBroker)
        worker_broker.is_worker_process = True
        worker_broker.is_scheduler_process = False
        worker_broker.startup = AsyncMock()
        worker_broker.shutdown = AsyncMock()

        with patch('app.core.services.queue.providers.taskiq.setup.broker', worker_broker):
            await init_queue_service()
            await close_queue_service()

        worker_broker.startup.assert_not_awaited()
        worker_broker.shutdown.assert_not_awaited()

        scheduler_broker = MagicMock(spec=RedisStreamBroker)
        scheduler_broker.is_worker_process = False
        scheduler_broker.is_scheduler_process = True
        scheduler_broker.startup = AsyncMock()
        scheduler_broker.shutdown = AsyncMock()

        with patch('app.core.services.queue.providers.taskiq.setup.broker', scheduler_broker):
            await init_queue_service()
            await close_queue_service()

        scheduler_broker.startup.assert_not_awaited()
        scheduler_broker.shutdown.assert_not_awaited()

        in_memory_broker = InMemoryBroker()
        in_memory_broker.is_worker_process = False
        in_memory_broker.is_scheduler_process = False
        with (
            patch('app.core.services.queue.providers.taskiq.setup.broker', in_memory_broker),
            patch.object(in_memory_broker, 'startup', new_callable=AsyncMock) as mock_startup,
            patch.object(in_memory_broker, 'shutdown', new_callable=AsyncMock) as mock_shutdown,
        ):
            await init_queue_service()
            await close_queue_service()

        mock_startup.assert_not_awaited()
        mock_shutdown.assert_not_awaited()

    async def test_worker_shutdown_disposes_engine_and_closes_services(self) -> None:
        state = MagicMock(spec=TaskiqState)
        mock_engine = MagicMock()
        mock_engine.dispose = AsyncMock()
        with (
            patch('app.core.services.queue.providers.taskiq.setup.engine', mock_engine),
            patch('app.core.services.queue.providers.taskiq.setup.close_storage_service', new_callable=AsyncMock) as (
                mock_close_storage
            ),
            patch('app.core.services.queue.providers.taskiq.setup.close_cache_service', new_callable=AsyncMock) as (
                mock_close_cache
            ),
        ):
            result = taskiq_setup._close_services_on_worker_shutdown(state)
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
            patch('app.core.services.queue.providers.taskiq.setup.engine', mock_engine),
            patch('app.core.services.queue.providers.taskiq.setup.get_log_service', return_value=mock_logger),
            patch('app.core.services.queue.providers.taskiq.setup.close_storage_service', new_callable=AsyncMock) as (
                mock_close_storage
            ),
            patch(
                'app.core.services.queue.providers.taskiq.setup.close_cache_service',
                new_callable=AsyncMock,
                side_effect=RuntimeError('redis down'),
            ) as mock_close_cache,
        ):
            result = taskiq_setup._close_services_on_worker_shutdown(state)
            assert result is not None
            await result

        mock_close_cache.assert_awaited_once()
        mock_logger.a_exception.assert_awaited_once_with('worker_shutdown_cleanup_failed', service='cache')
        mock_close_storage.assert_awaited_once()
        mock_engine.dispose.assert_awaited_once()

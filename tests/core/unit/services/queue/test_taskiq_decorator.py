import importlib
from typing import Any, ClassVar
from unittest.mock import MagicMock

from taskiq import TaskiqScheduler
from taskiq.schedule_sources import LabelScheduleSource

from app.core.services.queue.base_task import BaseTask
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

    def test_scheduler_binds_broker_with_label_schedule_source(self) -> None:
        assert isinstance(taskiq_setup.scheduler, TaskiqScheduler)
        assert taskiq_setup.scheduler.broker is taskiq_setup.broker
        assert any(isinstance(source, LabelScheduleSource) for source in taskiq_setup.scheduler.sources)

    def test_app_core_tasks_imports_without_circular_import(self) -> None:
        module = importlib.import_module('app.core.tasks')
        assert hasattr(module, 'tasks')

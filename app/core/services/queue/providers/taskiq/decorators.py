import functools

from taskiq import AsyncBroker

from app.core.services.queue.base_task import BaseTask


class TaskiqQueuedDecorator:
    def __init__(self, broker: AsyncBroker) -> None:
        self._broker = broker

    def __call__(self, cls: type[BaseTask]) -> type[BaseTask]:
        async def wrapper(*args, **kwargs):
            return await cls().run(*args, **kwargs)

        functools.update_wrapper(wrapper, cls.run, assigned=('__doc__',), updated=())

        schedule = cls.get_schedule()
        if schedule:
            self._broker.register_task(func=wrapper, task_name=cls.get_name(), schedule=schedule)
        else:
            self._broker.register_task(func=wrapper, task_name=cls.get_name())
        return cls

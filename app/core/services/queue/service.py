from typing import Any

from app.core.services.queue.base_service import QueueServiceInterface
from app.core.services.queue.providers.taskiq.decorators import TaskiqQueuedDecorator
from app.core.services.queue.providers.taskiq.service import TaskiqQueueService
from app.core.services.queue.providers.taskiq.setup import broker, close_broker, init_broker


def get_queue_service() -> QueueServiceInterface:
    return TaskiqQueueService(broker)


def get_queued_decorator() -> Any:
    return TaskiqQueuedDecorator(broker)


async def init_queue_service() -> None:
    """Initialize the queue broker client resources."""
    await init_broker()


async def close_queue_service() -> None:
    """Shutdown the queue broker client resources."""
    await close_broker()

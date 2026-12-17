from abc import ABC, abstractmethod
from collections.abc import Awaitable, Callable

from app.core.services.events.base_event import BaseEvent

type EventHandler[E: BaseEvent] = Callable[[E], Awaitable[None]]


class EventsServiceInterface(ABC):
    @abstractmethod
    async def dispatch(self, event: BaseEvent) -> None:
        raise NotImplementedError

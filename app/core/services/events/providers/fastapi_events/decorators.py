import inspect
from collections.abc import Callable
from functools import wraps
from typing import Any

from fastapi_events.handlers.local import local_handler

from app.core.services.events import ListenedEvent
from app.core.services.events.base_event import BaseEvent


def _to_listened_event(event: Any) -> ListenedEvent:
    if isinstance(event, ListenedEvent):
        return event
    return ListenedEvent(name=event[0], data=event[1])


class LocalListenerDecorator:
    def __call__(self, cls: type[BaseEvent]) -> Callable:
        def decorator(func: Callable) -> Callable:
            if inspect.iscoroutinefunction(func):

                @wraps(func)
                async def wrapper(event: Any, **kwargs: Any) -> Any:
                    return await func(_to_listened_event(event), **kwargs)

            else:

                @wraps(func)
                def wrapper(event: Any, **kwargs: Any) -> Any:
                    return func(_to_listened_event(event), **kwargs)

            local_handler.register(_func=wrapper, event_name=cls.get_name())

            return wrapper

        return decorator

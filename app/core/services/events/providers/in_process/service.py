import inspect
from abc import ABC
from collections import defaultdict
from collections.abc import Callable
from typing import Any

from app.core.services.events.base_event import BaseEvent
from app.core.services.events.base_service import EventHandler, EventsServiceInterface
from app.core.services.log import get_log_service


class InProcessEventsService(EventsServiceInterface):
    """Typed, async in-process domain event bus with per-listener error isolation."""

    def __init__(self, *, raise_on_error: bool = False) -> None:
        self._listeners: dict[str, list[EventHandler[Any]]] = defaultdict(list)
        self._event_types: dict[str, type[BaseEvent]] = {}
        self._raise_on_error = raise_on_error

    @staticmethod
    def _validate_event_type(event_type: Any) -> str:
        if (
            not isinstance(event_type, type)
            or not issubclass(event_type, BaseEvent)
            or event_type is BaseEvent
            or ABC in event_type.__bases__
        ):
            raise TypeError(f'Expected a concrete BaseEvent subclass, got {event_type!r}')

        return event_type.get_name()

    def register[E: BaseEvent](self, event_type: type[E], handler: EventHandler[E]) -> EventHandler[E]:
        """Register an async listener for a concrete BaseEvent subclass."""
        event_name = self._validate_event_type(event_type)
        if not inspect.iscoroutinefunction(handler):
            raise TypeError(f'Event listener {handler!r} must be an async function')

        existing_type = self._event_types.get(event_name)
        if existing_type is not None and existing_type is not event_type:
            existing_name = f'{existing_type.__module__}.{existing_type.__qualname__}'
            new_name = f'{event_type.__module__}.{event_type.__qualname__}'
            raise ValueError(
                f'Event name "{event_name}" is already registered for {existing_name}, '
                f'cannot also register for {new_name}'
            )

        self._event_types[event_name] = event_type
        handlers = self._listeners[event_name]
        if handler not in handlers:
            handlers.append(handler)

        return handler

    def unregister[E: BaseEvent](self, event_type: type[E], handler: EventHandler[E]) -> None:
        """Remove a previously registered listener for the given event type."""
        event_name = self._validate_event_type(event_type)
        if self._event_types.get(event_name) is not event_type:
            return

        handlers = self._listeners.get(event_name)
        if not handlers or handler not in handlers:
            return

        handlers.remove(handler)
        if not handlers:
            self._listeners.pop(event_name, None)
            self._event_types.pop(event_name, None)

    def clear(self) -> None:
        """Remove all registered event types and listeners."""
        self._listeners.clear()
        self._event_types.clear()

    def resolve_event_type(self, event_name: str) -> type[BaseEvent] | None:
        """Return the registered BaseEvent class for an event name, if any."""
        return self._event_types.get(event_name)

    def listener[E: BaseEvent](self, event_type: type[E]) -> Callable[[EventHandler[E]], EventHandler[E]]:
        """Decorator that registers an async listener for ``event_type``."""
        self._validate_event_type(event_type)

        def decorator(func: EventHandler[E]) -> EventHandler[E]:
            return self.register(event_type, func)

        return decorator

    async def dispatch(self, event: BaseEvent) -> None:
        """Dispatch ``event`` sequentially to all registered listeners for its event type."""
        if not isinstance(event, BaseEvent):
            raise TypeError(f'Expected a BaseEvent instance, got {event!r}')

        event_name = event.get_name()
        expected_type = self._event_types.get(event_name)
        if expected_type is not None and not isinstance(event, expected_type):
            expected_name = f'{expected_type.__module__}.{expected_type.__qualname__}'
            actual_name = f'{type(event).__module__}.{type(event).__qualname__}'
            raise TypeError(f'Event "{event_name}" expects instance of {expected_name}, got {actual_name}')

        handlers = tuple(self._listeners.get(event_name, ()))
        if not handlers:
            return

        for handler in handlers:
            try:
                await handler(event)
            except Exception:
                module = getattr(handler, '__module__', '')
                qualname = getattr(handler, '__qualname__', type(handler).__name__)
                listener_name = f'{module}.{qualname}' if module else str(qualname)
                await get_log_service().a_exception(
                    'event_listener_failed',
                    event_name=event_name,
                    event_id=str(event.event_id),
                    listener=listener_name,
                )
                if self._raise_on_error:
                    raise

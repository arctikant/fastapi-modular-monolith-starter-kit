from collections.abc import Callable

from app.core.configs import app_config
from app.core.services.events.base_event import BaseEvent
from app.core.services.events.base_service import EventHandler, EventsServiceInterface
from app.core.services.events.providers.in_process import InProcessEventsService

_events_service = InProcessEventsService(raise_on_error=app_config.ENVIRONMENT == 'testing')


def get_events_service() -> EventsServiceInterface:
    return _events_service


def listener[E: BaseEvent](event_type: type[E]) -> Callable[[EventHandler[E]], EventHandler[E]]:
    """Register an async listener for ``event_type`` on the default in-process event bus."""
    return _events_service.listener(event_type)

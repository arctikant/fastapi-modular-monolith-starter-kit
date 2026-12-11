from unittest.mock import Mock, patch

from fastapi_events.handlers.local import LocalHandler

from app.core.services.events import ListenedEvent
from app.core.services.events.base_event import BaseEvent
from app.core.services.events.providers.fastapi_events.decorators import (
    LocalListenerDecorator,
)


class StubEvent(BaseEvent):
    __event_name__ = 'stub_event'


class TestLocalListenerDecorator:
    @patch('app.core.services.events.providers.fastapi_events.decorators.local_handler')
    def test_call(self, mock_local_handler: Mock) -> None:
        listener = LocalListenerDecorator()

        @listener(StubEvent)
        def test_function() -> None:
            pass

        # Check if register was called with the wrapper
        mock_local_handler.register.assert_called_once()
        call_args = mock_local_handler.register.call_args

        assert call_args.kwargs['event_name'] == 'stub_event'
        assert call_args.kwargs['_func'] is test_function
        assert call_args.kwargs['_func'].__name__ == 'test_function'

    async def test_async_listener_execution(self) -> None:
        handler = LocalHandler()
        received: list[ListenedEvent] = []
        listener = LocalListenerDecorator()

        with patch('app.core.services.events.providers.fastapi_events.decorators.local_handler', handler):

            @listener(StubEvent)
            async def async_listener(event: ListenedEvent) -> None:
                received.append(event)

        await handler.handle(('stub_event', {'id': 1}))

        assert received == [ListenedEvent(name='stub_event', data={'id': 1})]

    async def test_sync_listener_execution(self) -> None:
        handler = LocalHandler()
        received: list[ListenedEvent] = []
        listener = LocalListenerDecorator()

        with patch('app.core.services.events.providers.fastapi_events.decorators.local_handler', handler):

            @listener(StubEvent)
            def sync_listener(event: ListenedEvent) -> None:
                received.append(event)

        await handler.handle(('stub_event', {'id': 2}))

        assert received == [ListenedEvent(name='stub_event', data={'id': 2})]

import asyncio
import functools
import re
from abc import ABC
from datetime import UTC, datetime
from typing import Any, ClassVar, cast
from unittest.mock import AsyncMock, MagicMock, patch
from uuid import UUID

import pytest
import structlog
from pydantic import ValidationError

from app.core.deps import EventsServiceDep, logger
from app.core.services.events import BaseEvent, EventsServiceInterface, get_events_service, listener
from app.core.services.events.providers.in_process import InProcessEventsService


class SampleCreated(BaseEvent):
    __event_name__: ClassVar[str] = 'sample_created'

    item_id: int
    label: str = 'default'


class SampleUpdated(BaseEvent):
    __event_name__: ClassVar[str] = 'sample_updated'

    item_id: int


class AbstractDomainEvent(BaseEvent, ABC):
    actor_id: int


class NamedAbstractEvent(BaseEvent, ABC):
    __event_name__: ClassVar[str] = 'named_abstract'


class ConcreteChildEvent(AbstractDomainEvent):
    __event_name__: ClassVar[str] = 'concrete_child_event'


class CollidingSampleCreated(BaseEvent):
    __event_name__: ClassVar[str] = 'sample_created'

    item_id: int


class TestBaseEvent:
    def test_metadata_defaults_and_immutability(self) -> None:
        event = SampleCreated(item_id=42, label='alpha')

        assert isinstance(event.event_id, UUID)
        assert isinstance(event.occurred_at, datetime)
        assert event.occurred_at.tzinfo == UTC
        assert event.get_name() == 'sample_created'
        assert SampleCreated.get_name() == 'sample_created'

        with pytest.raises(ValidationError):
            cast(Any, event).label = 'mutated'

    def test_abstract_subclass_allowed_and_concrete_subclass_validates_event_name(self) -> None:
        child = ConcreteChildEvent(actor_id=7)
        assert child.get_name() == 'concrete_child_event'

        with pytest.raises(TypeError, match='does not define a valid "__event_name__"'):
            BaseEvent.get_name()

        with pytest.raises(TypeError, match='does not define a valid "__event_name__"'):
            AbstractDomainEvent.get_name()

        with pytest.raises(TypeError, match='does not define a valid "__event_name__"'):
            NamedAbstractEvent.get_name()

    def test_missing_or_blank_event_name_raises_type_error_on_subclass_definition(self) -> None:
        with pytest.raises(TypeError, match='__event_name__'):

            class MissingNameEvent(BaseEvent):
                item_id: int

        for invalid_name in ('   ', ' sample_created ', 'sample created'):
            with pytest.raises(TypeError, match='__event_name__'):

                class InvalidWhitespaceEvent(BaseEvent):
                    __event_name__: ClassVar[str] = invalid_name

                    item_id: int

        with pytest.raises(TypeError, match='__event_name__'):

            class InheritedWithoutOverride(SampleCreated):
                extra: str


class TestInProcessEventsService:
    async def test_dispatch_delivers_typed_event_in_registration_order(self) -> None:
        bus = InProcessEventsService()
        calls: list[tuple[str, SampleCreated]] = []

        @bus.listener(SampleCreated)
        async def first_listener(event: SampleCreated) -> None:
            calls.append(('first', event))

        @bus.listener(SampleCreated)
        async def second_listener(event: SampleCreated) -> None:
            calls.append(('second', event))

        @bus.listener(SampleUpdated)
        async def other_listener(event: SampleUpdated) -> None:
            raise AssertionError(f'Unexpected call for {event}')

        dispatched = SampleCreated(item_id=10, label='ok')
        await bus.dispatch(dispatched)

        assert len(calls) == 2
        assert calls[0] == ('first', dispatched)
        assert calls[1] == ('second', dispatched)
        assert bus.resolve_event_type('sample_created') is SampleCreated

    async def test_dispatch_with_no_listeners_is_noop(self) -> None:
        bus = InProcessEventsService()
        await bus.dispatch(SampleCreated(item_id=1))

    async def test_successful_dispatch_skips_logger_lookup(self) -> None:
        bus = InProcessEventsService()

        @bus.listener(SampleCreated)
        async def ok_listener(_event: SampleCreated) -> None:
            pass

        with patch('app.core.services.events.providers.in_process.service.get_log_service') as mock_get_logger:
            await bus.dispatch(SampleCreated(item_id=1))

        mock_get_logger.assert_not_called()

    async def test_listener_error_isolation_logs_and_continues(self) -> None:
        bus = InProcessEventsService()
        calls: list[int] = []
        mock_logger = MagicMock()
        mock_logger.a_exception = AsyncMock()

        @bus.listener(SampleCreated)
        async def failing_listener(event: SampleCreated) -> None:
            calls.append(event.item_id)
            raise RuntimeError('boom')

        @bus.listener(SampleCreated)
        async def healthy_listener(event: SampleCreated) -> None:
            calls.append(event.item_id + 1)

        dispatched = SampleCreated(item_id=5)
        with patch('app.core.services.events.providers.in_process.service.get_log_service', return_value=mock_logger):
            await bus.dispatch(dispatched)

        assert calls == [5, 6]
        mock_logger.a_exception.assert_awaited_once_with(
            'event_listener_failed',
            event_name='sample_created',
            event_id=str(dispatched.event_id),
            listener=f'{failing_listener.__module__}.{failing_listener.__qualname__}',
        )

    async def test_raise_on_error_logs_and_propagates(self) -> None:
        bus = InProcessEventsService(raise_on_error=True)
        second_called = False
        mock_logger = MagicMock()
        mock_logger.a_exception = AsyncMock()

        @bus.listener(SampleCreated)
        async def failing_listener(_event: SampleCreated) -> None:
            raise ValueError('strict failure')

        @bus.listener(SampleCreated)
        async def second_listener(_event: SampleCreated) -> None:
            nonlocal second_called
            second_called = True

        dispatched = SampleCreated(item_id=8)
        with (
            patch('app.core.services.events.providers.in_process.service.get_log_service', return_value=mock_logger),
            pytest.raises(ValueError, match='strict failure'),
        ):
            await bus.dispatch(dispatched)

        assert not second_called
        mock_logger.a_exception.assert_awaited_once()

    async def test_partial_listener_failure_does_not_leak_bound_args(self) -> None:
        bus = InProcessEventsService()
        mock_logger = MagicMock()
        mock_logger.a_exception = AsyncMock()

        async def base_handler(_event: SampleCreated, *, api_secret: str) -> None:  # noqa: ARG001
            raise RuntimeError('partial boom')

        partial_handler = functools.partial(base_handler, api_secret='super-secret-value')
        bus.register(SampleCreated, partial_handler)

        dispatched = SampleCreated(item_id=12)
        with patch('app.core.services.events.providers.in_process.service.get_log_service', return_value=mock_logger):
            await bus.dispatch(dispatched)

        mock_logger.a_exception.assert_awaited_once_with(
            'event_listener_failed',
            event_name='sample_created',
            event_id=str(dispatched.event_id),
            listener='functools.partial',
        )

    async def test_cancelled_error_is_never_swallowed(self) -> None:
        bus = InProcessEventsService()
        mock_logger = MagicMock()
        mock_logger.a_exception = AsyncMock()

        @bus.listener(SampleCreated)
        async def cancelling_listener(_event: SampleCreated) -> None:
            raise asyncio.CancelledError

        with (
            patch('app.core.services.events.providers.in_process.service.get_log_service', return_value=mock_logger),
            pytest.raises(asyncio.CancelledError),
        ):
            await bus.dispatch(SampleCreated(item_id=9))

        mock_logger.a_exception.assert_not_awaited()

    async def test_registration_validation_and_collision_detection(self) -> None:
        bus = InProcessEventsService()

        def sync_handler(_event: SampleCreated) -> None:
            pass

        with pytest.raises(TypeError, match='async function'):
            bus.register(SampleCreated, cast(Any, sync_handler))

        with pytest.raises(TypeError, match='concrete BaseEvent subclass'):
            bus.listener(BaseEvent)

        with pytest.raises(TypeError, match='concrete BaseEvent subclass'):
            bus.listener(AbstractDomainEvent)

        with pytest.raises(TypeError, match='concrete BaseEvent subclass'):
            bus.listener(cast(Any, str))

        async def valid_handler(_event: SampleCreated) -> None:
            pass

        async def colliding_handler(_event: CollidingSampleCreated) -> None:
            pass

        bus.register(SampleCreated, valid_handler)

        expected_collision = (
            f'already registered for {SampleCreated.__module__}.{SampleCreated.__qualname__}, '
            f'cannot also register for {CollidingSampleCreated.__module__}.{CollidingSampleCreated.__qualname__}'
        )
        with pytest.raises(ValueError, match=re.escape(expected_collision)):
            bus.register(CollidingSampleCreated, colliding_handler)

        expected_mismatch = (
            f'expects instance of {SampleCreated.__module__}.{SampleCreated.__qualname__}, '
            f'got {CollidingSampleCreated.__module__}.{CollidingSampleCreated.__qualname__}'
        )
        with pytest.raises(TypeError, match=re.escape(expected_mismatch)):
            await bus.dispatch(CollidingSampleCreated(item_id=1))

        with pytest.raises(TypeError, match='does not define a valid "__event_name__"'):
            await bus.dispatch(NamedAbstractEvent())

        with pytest.raises(TypeError, match='Expected a BaseEvent instance'):
            await bus.dispatch(cast(Any, 'not-an-event'))

    async def test_idempotent_register_unregister_and_clear(self) -> None:
        bus = InProcessEventsService()
        calls: list[int] = []

        async def handler(event: SampleCreated) -> None:
            calls.append(event.item_id)

        returned = bus.register(SampleCreated, handler)
        assert returned is handler
        bus.register(SampleCreated, handler)

        await bus.dispatch(SampleCreated(item_id=1))
        assert calls == [1]

        bus.unregister(SampleCreated, handler)
        assert bus.resolve_event_type('sample_created') is None

        # Unregistering again is a safe no-op
        bus.unregister(SampleCreated, handler)
        await bus.dispatch(SampleCreated(item_id=2))
        assert calls == [1]

        bus.register(SampleCreated, handler)
        assert bus.resolve_event_type('sample_created') is SampleCreated
        bus.clear()
        assert bus.resolve_event_type('sample_created') is None

        await bus.dispatch(SampleCreated(item_id=3))
        assert calls == [1]

        # Cross-class unregister with a colliding __event_name__ must not remove SampleCreated's handler
        bus.register(SampleCreated, handler)
        bus.unregister(CollidingSampleCreated, cast(Any, handler))
        assert bus.resolve_event_type('sample_created') is SampleCreated
        await bus.dispatch(SampleCreated(item_id=4))
        assert calls == [1, 4]

    async def test_structlog_context_propagates_to_listeners(self) -> None:
        bus = InProcessEventsService()
        observed_context: dict[str, Any] = {}

        @bus.listener(SampleCreated)
        async def capture_context(_event: SampleCreated) -> None:
            observed_context.update(structlog.contextvars.get_contextvars())

        with logger.bind_context(request_id='req-events-123'):
            await bus.dispatch(SampleCreated(item_id=11))

        assert observed_context.get('request_id') == 'req-events-123'

    async def test_default_singleton_decorator_and_di_provider(self) -> None:
        bus = get_events_service()
        assert isinstance(bus, EventsServiceInterface)
        assert isinstance(bus, InProcessEventsService)
        assert EventsServiceDep is not None

        received: list[int] = []

        @listener(SampleCreated)
        async def on_created(event: SampleCreated) -> None:
            received.append(event.item_id)

        try:
            await bus.dispatch(SampleCreated(item_id=99))
            assert received == [99]
        finally:
            bus.unregister(SampleCreated, on_created)

    async def test_default_singleton_raises_on_listener_error_in_testing(self) -> None:
        bus = get_events_service()
        assert isinstance(bus, InProcessEventsService)
        mock_logger = MagicMock()
        mock_logger.a_exception = AsyncMock()

        @listener(SampleCreated)
        async def broken_listener(_event: SampleCreated) -> None:
            raise RuntimeError('singleton failure')

        try:
            with (
                patch(
                    'app.core.services.events.providers.in_process.service.get_log_service', return_value=mock_logger
                ),
                pytest.raises(RuntimeError, match='singleton failure'),
            ):
                await bus.dispatch(SampleCreated(item_id=100))
        finally:
            bus.unregister(SampleCreated, broken_listener)

        mock_logger.a_exception.assert_awaited_once()

from abc import ABC
from datetime import UTC, datetime
from typing import ClassVar, Unpack
from uuid import UUID, uuid4

from pydantic import BaseModel, ConfigDict, Field


class BaseEvent(BaseModel):
    """Immutable base class for typed domain events."""

    model_config = ConfigDict(frozen=True)

    __event_name__: ClassVar[str]

    event_id: UUID = Field(default_factory=uuid4)
    occurred_at: datetime = Field(default_factory=lambda: datetime.now(UTC))

    def __init_subclass__(cls, **kwargs: Unpack[ConfigDict]) -> None:
        super().__init_subclass__(**kwargs)
        if ABC in cls.__bases__:
            return

        event_name = cls.__dict__.get('__event_name__')
        if not isinstance(event_name, str) or not event_name or any(ch.isspace() for ch in event_name):
            raise TypeError(
                f'Event class {cls.__name__} must define a non-empty "__event_name__" ClassVar[str] without whitespace'
            )

    @classmethod
    def get_name(cls) -> str:
        event_name = cls.__dict__.get('__event_name__')
        if (
            ABC in cls.__bases__
            or not isinstance(event_name, str)
            or not event_name
            or any(ch.isspace() for ch in event_name)
        ):
            raise TypeError(f'Event class {cls.__name__} does not define a valid "__event_name__"')

        return event_name

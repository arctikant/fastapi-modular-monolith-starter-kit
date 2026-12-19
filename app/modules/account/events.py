from typing import ClassVar

from pydantic import EmailStr

from app.core.services.events import BaseEvent


class UserCreated(BaseEvent):
    __event_name__: ClassVar[str] = 'user_created'

    id: int
    email: EmailStr
    username: str


class UserDeleted(BaseEvent):
    __event_name__: ClassVar[str] = 'user_deleted'

    id: int

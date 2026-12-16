from abc import ABC, abstractmethod
from collections.abc import Awaitable
from dataclasses import dataclass
from typing import Any, Protocol

from app.core.services.mail.base_template import BaseTemplate


@dataclass
class EmailData:
    subject: str
    recipient: str
    sender_address: str | None = None
    sender_name: str | None = None


class EnqueueEmailFn(Protocol):
    def __call__(self, *, content: str, email_data: EmailData) -> Awaitable[Any]: ...


class MailServiceInterface(ABC):
    @abstractmethod
    async def send(self, template: BaseTemplate, email_data: EmailData) -> None:
        raise NotImplementedError

    @abstractmethod
    async def queue(self, template: BaseTemplate, email_data: EmailData) -> None:
        raise NotImplementedError

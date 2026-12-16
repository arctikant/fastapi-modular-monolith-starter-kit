from email.headerregistry import Address
from email.message import EmailMessage

import aiosmtplib

from app.core.configs import app_config
from app.core.services.mail.base_service import EmailData, EnqueueEmailFn, MailServiceInterface
from app.core.services.mail.base_template import BaseTemplate
from app.core.services.mail.providers.aiosmtplib.setup import smtp_config


class AioSmtpLibMailService(MailServiceInterface):
    def __init__(self, enqueue: EnqueueEmailFn) -> None:
        self._ensure_configured()

        self._enqueue = enqueue

    @staticmethod
    def _ensure_configured() -> None:
        if not app_config.emails_configured:
            raise RuntimeError('Required Email configuration parameters are not set')

    @staticmethod
    def _build_message(content: str, email_data: EmailData) -> EmailMessage:
        sender_name = email_data.sender_name or app_config.EMAIL_SENDER_NAME or ''
        sender_address = email_data.sender_address or app_config.EMAIL_SENDER_ADDRESS
        if not sender_address:
            raise RuntimeError('Email sender address is not configured')

        message = EmailMessage()
        message['From'] = Address(display_name=sender_name, addr_spec=sender_address)
        message['To'] = email_data.recipient
        message['Subject'] = f'{app_config.PROJECT_NAME} | {email_data.subject}'
        message.add_alternative(content, subtype='html')
        return message

    @classmethod
    async def send_raw(cls, content: str, email_data: EmailData) -> None:
        cls._ensure_configured()
        message = cls._build_message(content=content, email_data=email_data)
        await aiosmtplib.send(message, **smtp_config)

    async def send(self, template: BaseTemplate, email_data: EmailData) -> None:
        await self.send_raw(content=template.render(), email_data=email_data)

    async def queue(self, template: BaseTemplate, email_data: EmailData) -> None:
        await self._enqueue(content=template.render(), email_data=email_data)

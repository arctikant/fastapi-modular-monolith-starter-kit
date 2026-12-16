from email.message import EmailMessage
from pathlib import Path
from unittest.mock import AsyncMock, patch

import pytest

from app.core.configs import app_config
from app.core.services.mail import BaseTemplate, EmailData, get_mail_service
from app.core.services.mail.providers.aiosmtplib.service import AioSmtpLibMailService
from app.core.services.mail.providers.aiosmtplib.setup import smtp_config
from app.core.services.mail.providers.aiosmtplib.tasks import send_email_task


class TestTemplate(BaseTemplate):
    def _get_dir(self) -> Path:
        return Path('app/some_path')

    def _get_name(self) -> str:
        return 'test_template.html'

    def render(self) -> str:
        return 'test_render'


class TestEmailsMailService:
    @patch('app.core.services.mail.providers.aiosmtplib.service.aiosmtplib', new_callable=AsyncMock)
    async def test_send(self, mock_aiosmtplib: AsyncMock) -> None:
        mail_service = AioSmtpLibMailService(enqueue=AsyncMock())
        template = TestTemplate()
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
        )

        await mail_service.send(template=template, email_data=email_data)

        mock_aiosmtplib.send.assert_called_once()
        args, kwargs = mock_aiosmtplib.send.call_args

        # Check the message contents
        sent_message = args[0]
        assert isinstance(sent_message, EmailMessage)
        assert sent_message['From'] == f'{app_config.EMAIL_SENDER_NAME} <{app_config.EMAIL_SENDER_ADDRESS}>'
        assert sent_message['To'] == email_data.recipient
        assert sent_message['Subject'] == f'{app_config.PROJECT_NAME} | {email_data.subject}'

        # Check the message body
        html_content = None
        for part in sent_message.walk():
            if part.get_content_type() == 'text/html':
                payload = part.get_payload(decode=True)
                if isinstance(payload, bytes):
                    html_content = payload.decode()
                elif isinstance(payload, str):
                    html_content = payload

        assert html_content == 'test_render\n'

        # Check the SMTP config
        assert kwargs == smtp_config

        # Check custom sender data
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
            sender_address='sender@example.com',
            sender_name='test_sender_name',
        )

        mock_aiosmtplib.reset_mock()
        await mail_service.send(template=template, email_data=email_data)

        mock_aiosmtplib.send.assert_called_once()
        args, kwargs = mock_aiosmtplib.send.call_args

        assert args[0]['From'] == 'test_sender_name <sender@example.com>'

    async def test_queue(self) -> None:
        mock_enqueue = AsyncMock()
        mail_service = AioSmtpLibMailService(enqueue=mock_enqueue)
        template = TestTemplate()
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
        )

        await mail_service.queue(template=template, email_data=email_data)

        mock_enqueue.assert_awaited_once_with(
            content='test_render',
            email_data=email_data,
        )

    def test_build_message_quotes_sender_name_special_characters(self) -> None:
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
            sender_address='sender@example.com',
            sender_name='Acme, Inc.',
        )

        message = AioSmtpLibMailService._build_message(content='test_render', email_data=email_data)

        assert message['From'] == '"Acme, Inc." <sender@example.com>'

    def test_build_message_raises_when_sender_address_missing(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(app_config, 'EMAIL_SENDER_ADDRESS', None)
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
        )

        with pytest.raises(RuntimeError, match='Email sender address is not configured'):
            AioSmtpLibMailService._build_message(content='test_render', email_data=email_data)

    async def test_send_raw_raises_when_not_configured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(app_config, 'EMAIL_SENDER_ADDRESS', None)
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
        )

        with pytest.raises(RuntimeError, match='Required Email configuration parameters are not set'):
            await send_email_task(content='test_render', email_data=email_data)

    @patch('app.core.services.mail.providers.aiosmtplib.service.aiosmtplib', new_callable=AsyncMock)
    async def test_send_email_task_executes_via_service(self, mock_aiosmtplib: AsyncMock) -> None:
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
        )

        assert send_email_task.task_name == 'mail.send'
        await send_email_task(content='test_render', email_data=email_data)

        mock_aiosmtplib.send.assert_called_once()
        args, kwargs = mock_aiosmtplib.send.call_args
        sent_message = args[0]
        assert isinstance(sent_message, EmailMessage)
        assert sent_message['From'] == f'{app_config.EMAIL_SENDER_NAME} <{app_config.EMAIL_SENDER_ADDRESS}>'
        assert sent_message['To'] == email_data.recipient
        assert sent_message['Subject'] == f'{app_config.PROJECT_NAME} | {email_data.subject}'
        assert kwargs == smtp_config

    async def test_get_mail_service_wires_send_email_task(self) -> None:
        template = TestTemplate()
        email_data = EmailData(
            subject='test_subject',
            recipient='test_recipient',
        )

        with patch(
            'app.core.services.mail.providers.aiosmtplib.tasks.send_email_task.kiq',
            new_callable=AsyncMock,
        ) as mock_kiq:
            mail_service = get_mail_service()
            await mail_service.queue(template=template, email_data=email_data)

        mock_kiq.assert_awaited_once_with(
            content='test_render',
            email_data=email_data,
        )

    def test_init_raises_runtime_error_when_not_configured(self, monkeypatch: pytest.MonkeyPatch) -> None:
        monkeypatch.setattr(app_config, 'EMAIL_SENDER_ADDRESS', None)

        with pytest.raises(RuntimeError, match='Required Email configuration parameters are not set'):
            AioSmtpLibMailService(enqueue=AsyncMock())

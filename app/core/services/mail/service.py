from app.core.services.mail.base_service import MailServiceInterface
from app.core.services.mail.providers.aiosmtplib.service import AioSmtpLibMailService
from app.core.services.mail.providers.aiosmtplib.tasks import send_email_task


def get_mail_service() -> MailServiceInterface:
    return AioSmtpLibMailService(enqueue=send_email_task.kiq)

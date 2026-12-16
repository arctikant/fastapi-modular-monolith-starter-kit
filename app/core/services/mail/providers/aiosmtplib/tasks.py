from app.core.queue import broker
from app.core.services.mail.base_service import EmailData
from app.core.services.mail.providers.aiosmtplib.service import AioSmtpLibMailService


@broker.task(task_name='mail.send')
async def send_email_task(content: str, email_data: EmailData) -> None:
    await AioSmtpLibMailService.send_raw(content=content, email_data=email_data)

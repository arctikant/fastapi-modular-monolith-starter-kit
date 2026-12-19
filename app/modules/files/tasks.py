from app.core.db.session import async_session
from app.core.queue import broker
from app.modules.files.deps import build_file_service


@broker.task(
    task_name='files.cleanup_expired_files',
    schedule=[{'cron': '0 3 * * *'}],
)
async def cleanup_expired_files(batch_size: int = 500) -> int:
    async with async_session() as session:
        file_service = build_file_service(session)
        return await file_service.cleanup_expired_and_lost(batch_size=batch_size)

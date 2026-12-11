from typing import Any, ClassVar

from app.core.db.session import async_session
from app.core.files.deps import build_file_service
from app.core.services.queue import BaseTask, get_queued_decorator

queued = get_queued_decorator()


@queued
class CleanupExpiredFilesTask(BaseTask):
    __task_name__ = 'core.cleanup_expired_files'
    __schedule__: ClassVar[list[dict[str, Any]]] = [{'cron': '0 3 * * *'}]

    async def run(self, batch_size: int = 500) -> int:
        async with async_session() as session:
            file_service = build_file_service(session)
            return await file_service.cleanup_expired_and_lost(batch_size=batch_size)

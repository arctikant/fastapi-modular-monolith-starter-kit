from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db.session import get_session
from app.core.services.cache import CacheServiceInterface, get_cache_service
from app.core.services.events import (
    EventsServiceInterface,
    get_events_service,
    get_listener_decorator,
)
from app.core.services.log import get_log_service
from app.core.services.mail import MailServiceInterface, get_mail_service
from app.core.services.storage import StorageServiceInterface, get_storage_service

# Singleton

logger = get_log_service()

# Dependencies

DBSessionDep = Annotated[AsyncSession, Depends(get_session)]
MailServiceDep = Annotated[MailServiceInterface, Depends(get_mail_service)]
CacheServiceDep = Annotated[CacheServiceInterface, Depends(get_cache_service)]
EventsServiceDep = Annotated[EventsServiceInterface, Depends(get_events_service)]
StorageServiceDep = Annotated[StorageServiceInterface, Depends(get_storage_service)]

# Decorators

listener = get_listener_decorator()

from typing import Annotated

from fastapi import Depends
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.deps import DBSessionDep, StorageServiceDep
from app.core.files.models import StorageFile
from app.core.files.repository import FileRepository
from app.core.files.service import FileService
from app.core.services.storage import get_storage_service


def get_file_repository(db: DBSessionDep) -> FileRepository:
    return FileRepository(db=db, model=StorageFile)


FileRepositoryDep = Annotated[FileRepository, Depends(get_file_repository)]


def get_file_service(
    file_repo: FileRepositoryDep,
    storage_service: StorageServiceDep,
) -> FileService:
    return FileService(
        file_repo=file_repo,
        storage_service=storage_service,
    )


FileServiceDep = Annotated[FileService, Depends(get_file_service)]


def build_file_service(session: AsyncSession) -> FileService:
    repo = FileRepository(db=session, model=StorageFile)
    return FileService(
        file_repo=repo,
        storage_service=get_storage_service(),
    )

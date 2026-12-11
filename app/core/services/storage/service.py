from app.core.services.storage.base_service import StorageServiceInterface
from app.core.services.storage.providers.s3.service import S3StorageService
from app.core.services.storage.providers.s3.setup import s3_session


def get_storage_service() -> StorageServiceInterface:
    return S3StorageService(session=s3_session)

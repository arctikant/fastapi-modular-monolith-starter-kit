from app.core.services.storage.base_service import StorageServiceInterface
from app.core.services.storage.providers.s3.service import S3StorageService
from app.core.services.storage.providers.s3.setup import s3_session

# Process-wide singleton: pooled clients are opened lazily and released via close_storage_service().
_storage_service = S3StorageService(session=s3_session)


def get_storage_service() -> StorageServiceInterface:
    return _storage_service


async def close_storage_service() -> None:
    await _storage_service.close()

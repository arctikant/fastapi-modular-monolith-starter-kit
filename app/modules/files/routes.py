from uuid import UUID

from fastapi import APIRouter, Depends
from fastapi import status as http_status

from app.core.api import ConfigurableRateLimiter, RateLimitPreset, problem_responses
from app.modules.account import ActiveUser
from app.modules.files.deps import FileServiceDep
from app.modules.files.schemas import (
    PresignedUploadRequest,
    PresignedUploadResponse,
    StorageFileResponse,
)

router = APIRouter(
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.WRITE))],
    responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED, http_status.HTTP_429_TOO_MANY_REQUESTS),
)


@router.post(
    '/upload-url',
    status_code=http_status.HTTP_201_CREATED,
    responses=problem_responses(http_status.HTTP_403_FORBIDDEN, http_status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def create_presigned_upload_url(
    request: PresignedUploadRequest,
    user: ActiveUser,
    file_service: FileServiceDep,
) -> PresignedUploadResponse:
    return await file_service.create_presigned_upload(user=user, request=request)


@router.post(
    '/files/{external_id}/finish',
    responses=problem_responses(http_status.HTTP_404_NOT_FOUND, http_status.HTTP_422_UNPROCESSABLE_CONTENT),
)
async def finish_file_upload(
    external_id: UUID,
    user: ActiveUser,
    file_service: FileServiceDep,
) -> StorageFileResponse:
    storage_file = await file_service.finish_upload(external_id=external_id, user_id=user.id)
    return StorageFileResponse.model_validate(storage_file)

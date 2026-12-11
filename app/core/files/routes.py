from uuid import UUID

from fastapi import APIRouter

from app.account import ActiveUser
from app.core.api import Response
from app.core.files.deps import FileServiceDep
from app.core.files.schemas import (
    PresignedUploadRequest,
    PresignedUploadResponse,
    StorageFileResponse,
)

router = APIRouter()


@router.post('/upload-url')
async def create_presigned_upload_url(
    request: PresignedUploadRequest,
    user: ActiveUser,
    file_service: FileServiceDep,
) -> Response[PresignedUploadResponse]:
    upload = await file_service.create_presigned_upload(user=user, request=request)
    return Response(data=upload)


@router.post('/files/{external_id}/finish')
async def finish_file_upload(
    external_id: UUID,
    user: ActiveUser,
    file_service: FileServiceDep,
) -> Response[StorageFileResponse]:
    storage_file = await file_service.finish_upload(external_id=external_id, user_id=user.id)
    return Response(data=StorageFileResponse.model_validate(storage_file))

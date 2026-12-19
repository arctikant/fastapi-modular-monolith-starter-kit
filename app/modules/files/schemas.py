from datetime import datetime
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field

from app.modules.files.enums import FileStatus


class StorageFileCreate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    user_id: int
    bucket: str
    path: str
    original_name: str
    content_type: str
    size_bytes: int
    type_id: int
    status_id: FileStatus = FileStatus.INIT
    expires_at: datetime | None = None


class StorageFileUpdate(BaseModel):
    model_config = ConfigDict(use_enum_values=True)

    size_bytes: int | None = None
    status_id: FileStatus | None = None
    expires_at: datetime | None = None


class PresignedUploadRequest(BaseModel):
    upload_type: str = Field(min_length=1, max_length=100)
    file_name: str = Field(min_length=1, max_length=255)
    content_type: str = Field(default='application/octet-stream', max_length=127)
    file_size: int = Field(ge=1)


class PresignedUploadResponse(BaseModel):
    external_id: UUID
    upload_url: str
    expires_in: int
    headers: dict[str, str] = Field(default_factory=dict)


class StorageFileResponse(BaseModel):
    model_config = ConfigDict(use_enum_values=True, from_attributes=True)

    external_id: UUID
    original_name: str
    content_type: str
    size_bytes: int
    type_id: int
    status_id: FileStatus
    expires_at: datetime | None = None
    created_at: datetime

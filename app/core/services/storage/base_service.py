from abc import ABC, abstractmethod

from pydantic import BaseModel, Field


class PresignedUploadURL(BaseModel):
    upload_url: str
    expires_in: int
    headers: dict[str, str] = Field(default_factory=dict)


class PresignedDownloadURL(BaseModel):
    download_url: str
    expires_in: int


class StorageObjectMeta(BaseModel):
    content_length: int
    content_type: str | None = None
    etag: str | None = None


class StorageServiceInterface(ABC):
    async def close(self) -> None:
        """Release pooled resources (connections/clients). Safe to call multiple times."""
        return None

    @abstractmethod
    async def generate_presigned_put_url(
        self,
        *,
        bucket: str,
        key: str,
        content_type: str,
        content_length: int,
        expires_in: int,
    ) -> PresignedUploadURL:
        raise NotImplementedError

    @abstractmethod
    async def generate_presigned_get_url(
        self,
        *,
        bucket: str,
        key: str,
        expires_in: int,
        download_filename: str | None = None,
    ) -> PresignedDownloadURL:
        raise NotImplementedError

    @abstractmethod
    async def head_object(self, *, bucket: str, key: str) -> StorageObjectMeta | None:
        raise NotImplementedError

    @abstractmethod
    async def put_object(
        self,
        *,
        bucket: str,
        key: str,
        body: bytes,
        content_type: str,
    ) -> None:
        raise NotImplementedError

    @abstractmethod
    async def get_object_bytes(self, *, bucket: str, key: str) -> bytes:
        raise NotImplementedError

    @abstractmethod
    async def delete_object(self, *, bucket: str, key: str) -> None:
        raise NotImplementedError

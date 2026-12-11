from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import PurePosixPath
from typing import TYPE_CHECKING

from app.core.configs import app_config

if TYPE_CHECKING:
    from app.account.models.user import User
    from app.account.schemas.user import UserDTO
    from app.core.files.schemas import PresignedUploadRequest


PreSignGuard = Callable[['User | UserDTO', 'UploadPolicy', 'PresignedUploadRequest'], Awaitable[None]]


@dataclass(frozen=True, slots=True)
class UploadPolicy:
    upload_type: str
    file_type: int
    bucket_attr: str
    key_prefix: str
    allowed_extensions: frozenset[str]
    allowed_content_types: frozenset[str]
    extension_content_types: dict[str, str]
    max_size_bytes: int
    ttl: timedelta | None
    url_expires_in_seconds: int = 300
    pre_sign_guard: PreSignGuard | None = None

    @property
    def bucket(self) -> str:
        return str(getattr(app_config, self.bucket_attr))


UPLOAD_POLICY_REGISTRY: dict[str, UploadPolicy] = {}
FILE_TYPE_POLICY_REGISTRY: dict[int, UploadPolicy] = {}


def register_upload_policy(policy: UploadPolicy) -> UploadPolicy:
    """Register an upload policy by its upload_type and file_type."""
    UPLOAD_POLICY_REGISTRY[policy.upload_type] = policy
    FILE_TYPE_POLICY_REGISTRY[int(policy.file_type)] = policy
    return policy


def unregister_upload_policy(upload_type: str) -> None:
    """Remove a registered upload policy by its upload_type."""
    policy = UPLOAD_POLICY_REGISTRY.pop(upload_type, None)
    if policy is not None:
        file_type_id = int(policy.file_type)
        if FILE_TYPE_POLICY_REGISTRY.get(file_type_id) is policy:
            FILE_TYPE_POLICY_REGISTRY.pop(file_type_id, None)


def get_upload_policy(upload_type: str) -> UploadPolicy | None:
    return UPLOAD_POLICY_REGISTRY.get(upload_type)


def get_policy_for_file_type(file_type: int) -> UploadPolicy | None:
    return FILE_TYPE_POLICY_REGISTRY.get(int(file_type))


def sanitize_filename(file_name: str) -> str:
    """Strip path segments and control characters while preserving extension up to 255 chars."""
    raw_name = PurePosixPath(file_name.replace('\\', '/')).name
    cleaned = ''.join(ch for ch in raw_name if ch.isprintable()).strip()
    if not cleaned:
        return 'upload'
    if len(cleaned) <= 255:
        return cleaned
    stem = PurePosixPath(cleaned).stem
    suffix = PurePosixPath(cleaned).suffix
    max_stem_len = max(1, 255 - len(suffix))
    return f'{stem[:max_stem_len]}{suffix}'[:255]

from datetime import datetime

from pydantic import BaseModel, ConfigDict, EmailStr, Field

from app.account.enums import UserStatus
from app.core.api import ListQuery


class UserBase(BaseModel):
    model_config = ConfigDict(use_enum_values=True, from_attributes=True)

    username: str | None = Field(min_length=3, max_length=50)
    email: EmailStr | None
    pending_email: EmailStr | None = None
    status_id: UserStatus | None = None


# Requests


class UserCreateRequest(BaseModel):
    model_config = ConfigDict(use_enum_values=True, from_attributes=True)

    username: str = Field(min_length=3, max_length=50)
    email: EmailStr
    password: str = Field(min_length=8)


class UserUpdateRequest(BaseModel):
    model_config = ConfigDict(use_enum_values=True, from_attributes=True)

    username: str | None = Field(default=None, min_length=3, max_length=50)
    email: EmailStr | None = None
    cancel_pending_email: bool | None = None
    current_password: str | None = None
    password: str | None = Field(default=None, min_length=8)


class PasswordRestoreRequest(BaseModel):
    email: EmailStr


class PasswordResetRequest(BaseModel):
    token: str
    password: str


class UserListQuery(ListQuery):
    _sortable_fields = frozenset({'id', 'username', 'status_id', 'created_at'})

    id: list[int] | None = Field(default=None, description='Filter by user IDs')
    username: str | None = Field(default=None, description='Filter by username')
    status_id: list[UserStatus] | None = Field(default=None, description='Filter by status IDs')


# Responses


class UserResponse(UserBase):
    id: int


# Repository DTOs


class UserCreate(UserCreateRequest):
    status_id: UserStatus | None = None
    password: str | None = Field(default=None, min_length=8)  # type: ignore
    password_hash: str | None = None


class UserUpdate(UserUpdateRequest):
    pending_email: EmailStr | None = None
    status_id: UserStatus | None = None
    password_hash: str | None = None


# User DTO


class UserDTO(UserBase):
    id: int
    created_at: datetime
    updated_at: datetime

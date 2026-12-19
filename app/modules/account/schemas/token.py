from datetime import datetime
from typing import Literal, Self

from pydantic import BaseModel, ConfigDict, Field

from app.modules.account.enums import TokenType


class AccessToken(BaseModel):
    sub: int | None = None
    exp: int | None = None


class TokenBase(BaseModel):
    token: str = Field(min_length=48, max_length=48)
    user_id: int
    type_id: TokenType
    expires_at: datetime


class TokenGroup(BaseModel):
    access_token: str
    expires_in: int
    refresh_token: TokenBase


# Requests


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


# Responses


class TokenResponse(BaseModel):
    """RFC 6749 §5.1 compliant OAuth2 bearer token response."""

    model_config = ConfigDict(json_schema_serialization_defaults_required=True)

    access_token: str
    token_type: Literal['bearer'] = 'bearer'
    expires_in: int
    refresh_token: str
    refresh_token_expires_at: datetime

    @classmethod
    def from_token_group(cls, token_group: TokenGroup) -> Self:
        return cls(
            access_token=token_group.access_token,
            expires_in=token_group.expires_in,
            refresh_token=token_group.refresh_token.token,
            refresh_token_expires_at=token_group.refresh_token.expires_at,
        )


# Repository DTOs


class TokenCreate(TokenBase):
    token: str = Field(min_length=24, max_length=24)
    hash: str = Field(max_length=255)


class TokenUpdate(TokenCreate):
    user_id: int | None = None  # type: ignore

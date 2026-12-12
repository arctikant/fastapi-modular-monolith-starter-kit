from datetime import datetime

from pydantic import BaseModel, Field

from app.account.enums import TokenType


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
    refresh_token: TokenBase


# Requests


class RefreshTokenRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


class LogoutRequest(BaseModel):
    refresh_token: str = Field(min_length=1)


# Responses


class RefreshTokenResponse(BaseModel):
    token: str = Field(min_length=48, max_length=48)
    expires_at: datetime


class TokenGroupResponse(TokenGroup):
    refresh_token: RefreshTokenResponse  # type: ignore
    token_type: str


# Repository DTOs


class TokenCreate(TokenBase):
    token: str = Field(min_length=24, max_length=24)
    hash: str = Field(max_length=255)


class TokenUpdate(TokenCreate):
    user_id: int | None = None  # type: ignore

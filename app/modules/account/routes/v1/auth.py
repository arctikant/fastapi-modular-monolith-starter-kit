from typing import Annotated

from fastapi import APIRouter, Depends, Response
from fastapi import status as http_status
from fastapi.security import OAuth2PasswordRequestForm

from app.core.api import ConfigurableRateLimiter, MessageResponse, RateLimitPreset, problem_responses
from app.modules.account.dependencies.services import AuthServiceDep
from app.modules.account.schemas.token import LogoutRequest, RefreshTokenRequest, TokenResponse
from app.modules.account.schemas.user import (
    PasswordResetRequest,
    PasswordRestoreRequest,
    UserCreateRequest,
    UserResponse,
    VerifyEmailRequest,
)

router = APIRouter(
    responses=problem_responses(http_status.HTTP_429_TOO_MANY_REQUESTS),
)


@router.post(
    '/login',
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.AUTH))],
    responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED),
)
async def login(
    response: Response,
    auth_service: AuthServiceDep,
    request: Annotated[OAuth2PasswordRequestForm, Depends()],
) -> TokenResponse:
    token_group = await auth_service.get_access_token(email=request.username, password=request.password)
    response.headers['Cache-Control'] = 'no-store'

    return TokenResponse.from_token_group(token_group)


@router.post(
    '/refresh-token',
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.AUTH))],
    responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED),
)
async def refresh_token(
    response: Response,
    request: RefreshTokenRequest,
    auth_service: AuthServiceDep,
) -> TokenResponse:
    token_group = await auth_service.refresh_token(token=request.refresh_token)
    response.headers['Cache-Control'] = 'no-store'

    return TokenResponse.from_token_group(token_group)


@router.post(
    '/logout',
    status_code=http_status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.AUTH))],
)
async def logout(request: LogoutRequest, auth_service: AuthServiceDep) -> None:
    await auth_service.logout(token=request.refresh_token)


@router.post(
    '/register',
    status_code=http_status.HTTP_201_CREATED,
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.STRICT))],
    responses=problem_responses(http_status.HTTP_403_FORBIDDEN, http_status.HTTP_409_CONFLICT),
)
async def register(request: UserCreateRequest, auth_service: AuthServiceDep) -> UserResponse:
    user = await auth_service.register(request)

    return UserResponse.model_validate(user)


@router.post(
    '/verify-email',
    status_code=http_status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.STRICT))],
    responses=problem_responses(http_status.HTTP_400_BAD_REQUEST, http_status.HTTP_409_CONFLICT),
)
async def verify_email(request: VerifyEmailRequest, auth_service: AuthServiceDep) -> None:
    await auth_service.verify_email(token=request.token)


@router.post(
    '/resend-verification-email',
    status_code=http_status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.STRICT))],
)
async def resend_verification_email(request: PasswordRestoreRequest, auth_service: AuthServiceDep) -> MessageResponse:
    await auth_service.resend_verification_email(email=request.email)

    return MessageResponse(message='If an eligible account exists, a verification email has been sent')


@router.post(
    '/restore-password',
    status_code=http_status.HTTP_202_ACCEPTED,
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.STRICT))],
)
async def restore_password(request: PasswordRestoreRequest, auth_service: AuthServiceDep) -> MessageResponse:
    await auth_service.restore_password(request.email)

    return MessageResponse(message='If an eligible account exists, a password recovery email has been sent')


@router.post(
    '/reset-password',
    status_code=http_status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.STRICT))],
    responses=problem_responses(http_status.HTTP_400_BAD_REQUEST),
)
async def reset_password(request: PasswordResetRequest, auth_service: AuthServiceDep) -> None:
    await auth_service.reset_password(request.token, request.password)

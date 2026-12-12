from typing import Annotated

from fastapi import APIRouter, Depends
from fastapi.security import OAuth2PasswordRequestForm

from app.account.dependencies.services import AuthServiceDep
from app.account.schemas.token import LogoutRequest, RefreshTokenRequest, TokenGroupResponse
from app.account.schemas.user import (
    PasswordResetRequest,
    PasswordRestoreRequest,
    UserCreateRequest,
    UserResponse,
    VerifyEmailRequest,
)
from app.core.api import ConfigurableRateLimiter, Response

router = APIRouter(dependencies=[Depends(ConfigurableRateLimiter(times=3, seconds=60))])


@router.post('/login')
async def login(
    auth_service: AuthServiceDep, request: Annotated[OAuth2PasswordRequestForm, Depends()]
) -> Response[TokenGroupResponse]:
    token_group = await auth_service.get_access_token(email=request.username, password=request.password)

    return Response(data=TokenGroupResponse(**token_group.model_dump(exclude_unset=True), token_type='bearer'))


@router.post('/refresh-token')
async def refresh_token(request: RefreshTokenRequest, auth_service: AuthServiceDep) -> Response[TokenGroupResponse]:
    token_group = await auth_service.refresh_token(token=request.refresh_token)

    return Response(data=TokenGroupResponse(**token_group.model_dump(exclude_unset=True), token_type='bearer'))


@router.post('/logout')
async def logout(request: LogoutRequest, auth_service: AuthServiceDep) -> Response:
    await auth_service.logout(token=request.refresh_token)

    return Response(message='Successfully logged out')


@router.post('/register')
async def register(request: UserCreateRequest, auth_service: AuthServiceDep) -> Response[UserResponse]:
    user = await auth_service.register(request)

    return Response(data=user)


@router.post('/verify-email')
async def verify_email(request: VerifyEmailRequest, auth_service: AuthServiceDep) -> Response:
    await auth_service.verify_email(token=request.token)

    return Response(message='Email successfully verified')


@router.post('/resend-verification-email')
async def resend_verification_email(request: PasswordRestoreRequest, auth_service: AuthServiceDep) -> Response:
    await auth_service.resend_verification_email(email=request.email)

    return Response(message='If an eligible account exists, a verification email has been sent')


@router.post('/restore-password')
async def restore_password(request: PasswordRestoreRequest, auth_service: AuthServiceDep) -> Response:
    await auth_service.restore_password(request.email)

    return Response(message='If an eligible account exists, a password recovery email has been sent')


@router.post('/reset-password')
async def reset_password(request: PasswordResetRequest, auth_service: AuthServiceDep) -> Response:
    await auth_service.reset_password(request.token, request.password)

    return Response(message='Password successfully reset')

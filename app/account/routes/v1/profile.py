from fastapi import APIRouter, Depends

from app.account.dependencies.services import ActiveUserDep, UserServiceDep
from app.account.schemas.user import UserResponse, UserUpdate, UserUpdateRequest
from app.core.api import ConfigurableRateLimiter, Response

router = APIRouter(dependencies=[Depends(ConfigurableRateLimiter(times=3, seconds=60))])


@router.get('')
async def get(user: ActiveUserDep) -> Response[UserResponse]:
    return Response(data=user)


@router.patch('')
async def update(
    request: UserUpdateRequest, user: ActiveUserDep, user_service: UserServiceDep
) -> Response[UserResponse]:
    updated_user = await user_service.update(
        user=user, user_data=UserUpdate(**request.model_dump(exclude_none=True, exclude_unset=True))
    )

    return Response(data=updated_user)


@router.post('/resend-verification')
async def resend_verification(
    user: ActiveUserDep,
    user_service: UserServiceDep,
) -> Response:
    await user_service.resend_email_verification(user)

    return Response(message='Verification email successfully sent')


@router.delete('')
async def delete(user: ActiveUserDep, user_service: UserServiceDep) -> Response:
    await user_service.delete(user=user)

    return Response(message='User was successfully deleted')

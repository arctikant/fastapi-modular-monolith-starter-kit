from fastapi import APIRouter, Depends
from fastapi import status as http_status

from app.account.dependencies.services import ActiveUserDep, UserServiceDep
from app.account.schemas.user import UserResponse, UserUpdateRequest
from app.core.api import ConfigurableRateLimiter, MessageResponse, problem_responses

router = APIRouter(
    dependencies=[Depends(ConfigurableRateLimiter(times=3, seconds=60))],
    responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED, http_status.HTTP_429_TOO_MANY_REQUESTS),
)


@router.get('')
async def get(user: ActiveUserDep) -> UserResponse:
    return UserResponse.model_validate(user)


@router.patch(
    '',
    responses=problem_responses(http_status.HTTP_400_BAD_REQUEST, http_status.HTTP_409_CONFLICT),
)
async def update(
    request: UserUpdateRequest,
    user: ActiveUserDep,
    user_service: UserServiceDep,
) -> UserResponse:
    updated_user = await user_service.update(user=user, user_data=request)

    return UserResponse.model_validate(updated_user)


@router.post(
    '/resend-verification',
    status_code=http_status.HTTP_202_ACCEPTED,
    responses=problem_responses(http_status.HTTP_400_BAD_REQUEST),
)
async def resend_verification(
    user: ActiveUserDep,
    user_service: UserServiceDep,
) -> MessageResponse:
    await user_service.resend_email_verification(user)

    return MessageResponse(message='Verification email has been queued')


@router.delete('', status_code=http_status.HTTP_204_NO_CONTENT)
async def delete(user: ActiveUserDep, user_service: UserServiceDep) -> None:
    await user_service.delete(user=user)

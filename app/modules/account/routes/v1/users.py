from typing import Annotated

from fastapi import APIRouter, Depends, Query
from fastapi import status as http_status

from app.core.api import (
    ConfigurableRateLimiter,
    NotFoundException,
    PaginatedResponse,
    RateLimitPreset,
    problem_responses,
)
from app.modules.account.dependencies.services import UserServiceDep, get_active_user
from app.modules.account.enums import AccountErrorKey
from app.modules.account.schemas.user import PublicUserResponse, UserListQuery

router = APIRouter(
    dependencies=[
        Depends(ConfigurableRateLimiter.from_preset(RateLimitPreset.READ)),
        Depends(get_active_user),
    ],
    responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED, http_status.HTTP_429_TOO_MANY_REQUESTS),
)


@router.get('')
async def get_list(
    user_service: UserServiceDep,
    query: Annotated[UserListQuery, Query()],
) -> PaginatedResponse[PublicUserResponse]:
    users = await user_service.get_list(query.to_list_params())

    return PaginatedResponse[PublicUserResponse](
        items=[PublicUserResponse.model_validate(user) for user in users.items],
        pagination=users.pagination,
    )


@router.get('/{user_id}', responses=problem_responses(http_status.HTTP_404_NOT_FOUND))
async def get(user_id: int, user_service: UserServiceDep) -> PublicUserResponse:
    user = await user_service.get(user_id)

    if user is None:
        raise NotFoundException('User not found', error_key=AccountErrorKey.USER_NOT_FOUND)

    return PublicUserResponse.model_validate(user)

from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.account.dependencies.services import UserServiceDep, get_active_user
from app.account.enums import AccountErrorKey
from app.account.schemas.user import PublicUserResponse, UserListQuery
from app.core.api import (
    ConfigurableRateLimiter,
    NotFoundException,
    PaginatedResponse,
    Response,
    ResponseMeta,
)

router = APIRouter(
    dependencies=[
        Depends(ConfigurableRateLimiter(times=3, seconds=60)),
        Depends(get_active_user),
    ]
)


@router.get('')
async def get_list(
    user_service: UserServiceDep,
    query: Annotated[UserListQuery, Query()],
) -> PaginatedResponse[list[PublicUserResponse]]:
    users = (await user_service.get_list(query.to_list_params())).to_schema(PublicUserResponse)

    return PaginatedResponse(data=users.items, meta=ResponseMeta(pagination=users.pagination))


@router.get('/{user_id}')
async def get(user_id: int, user_service: UserServiceDep) -> Response[PublicUserResponse]:
    user = await user_service.get(user_id)

    if user is None:
        raise NotFoundException('User not found', error_key=AccountErrorKey.USER_NOT_FOUND)

    return Response(data=user)

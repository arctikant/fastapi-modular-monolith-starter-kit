from fastapi import APIRouter, Depends

from app.account.dependencies.services import ActiveUserGetter, UserServiceDep
from app.account.schemas.user import (
    UserFilterParam,
    UserListParams,
    UserResponse,
    UserSortParam,
)
from app.core.api import (
    ConfigurableRateLimiter,
    ErrorKey,
    ListParamsBuilder,
    NotFoundException,
    PaginatedResponse,
    Response,
    ResponseMeta,
)

router = APIRouter(
    dependencies=[
        Depends(ConfigurableRateLimiter(times=3, seconds=60)),
        Depends(ActiveUserGetter()),
    ]
)

list_params_builder = ListParamsBuilder(UserListParams, UserSortParam, UserFilterParam)


@router.get('')
async def get_list(
    user_service: UserServiceDep, request: UserListParams = Depends(list_params_builder)
) -> PaginatedResponse[list[UserResponse]]:
    users = await user_service.get_list(request, UserResponse)

    return PaginatedResponse(data=users.items, meta=ResponseMeta(pagination=users.pagination))


@router.get('/{user_id}')
async def get(user_id: int, user_service: UserServiceDep) -> Response[UserResponse]:
    user = await user_service.get(user_id)

    if user is None:
        raise NotFoundException('User not found', error_key=ErrorKey.AUTH_USER_NOT_FOUND)

    return Response(data=user)

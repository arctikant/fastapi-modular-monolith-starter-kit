from typing import Annotated

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer

from app.core.api import InvalidInput, NotAuthorizedException
from app.core.configs import app_config
from app.core.deps import EventsServiceDep, MailServiceDep
from app.modules.account.dependencies.repositories import TokenRepoDep, UserRepoDep
from app.modules.account.enums import AccountErrorKey
from app.modules.account.gateway import AccountGateway as AccountGatewayClass
from app.modules.account.gateway import AccountGatewayInterface
from app.modules.account.models.user import User
from app.modules.account.schemas.user import UserDTO
from app.modules.account.services.auth import AuthService as AuthServiceClass
from app.modules.account.services.user import UserService as UserServiceClass

reusable_oauth2 = OAuth2PasswordBearer(tokenUrl=f'{app_config.API_V1_STR}/account/auth/login')


async def get_auth_service(
    user_repo: UserRepoDep,
    token_repo: TokenRepoDep,
    mail: MailServiceDep,
    events: EventsServiceDep,
) -> AuthServiceClass:
    return AuthServiceClass(user_repo=user_repo, token_repo=token_repo, mail=mail, events=events)


async def get_user_service(
    user_repo: UserRepoDep,
    token_repo: TokenRepoDep,
    events: EventsServiceDep,
    auth_service: Annotated[AuthServiceClass, Depends(get_auth_service)],
) -> UserServiceClass:
    return UserServiceClass(user_repo=user_repo, token_repo=token_repo, events=events, auth_service=auth_service)


async def get_gateway(user_service: Annotated[UserServiceClass, Depends(get_user_service)]) -> AccountGatewayInterface:
    return AccountGatewayClass(user_service=user_service)


async def get_current_user(
    auth_service: Annotated[AuthServiceClass, Depends(get_auth_service)],
    token: Annotated[str, Depends(reusable_oauth2)],
) -> User:
    try:
        return await auth_service.get_user_by_access_token(token, require_active=False)
    except (InvalidInput, NotAuthorizedException):
        raise NotAuthorizedException('Invalid credentials', error_key=AccountErrorKey.INVALID_ACCESS_TOKEN)


async def get_active_user(user: Annotated[User, Depends(get_current_user)]) -> User:
    if not user.is_active():
        raise NotAuthorizedException('Invalid credentials', error_key=AccountErrorKey.INVALID_ACCESS_TOKEN)

    return user


async def get_current_user_dto(user: Annotated[User, Depends(get_current_user)]) -> UserDTO:
    return UserDTO.model_validate(user)


async def get_active_user_dto(user: Annotated[User, Depends(get_active_user)]) -> UserDTO:
    return UserDTO.model_validate(user)


AuthServiceDep = Annotated[AuthServiceClass, Depends(get_auth_service)]
UserServiceDep = Annotated[UserServiceClass, Depends(get_user_service)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
ActiveUserDep = Annotated[User, Depends(get_active_user)]

# External

CurrentUser = Annotated[UserDTO, Depends(get_current_user_dto)]
ActiveUser = Annotated[UserDTO, Depends(get_active_user_dto)]
AccountGateway = Annotated[AccountGatewayInterface, Depends(get_gateway)]

from typing import Annotated

from fastapi import Depends
from fastapi.security import OAuth2PasswordBearer
from pydantic import BaseModel

from app.account.dependencies.repositories import TokenRepoDep, UserRepoDep
from app.account.exceptions import InvalidInput
from app.account.gateway import AccountGateway as AccountGatewayClass
from app.account.gateway import AccountGatewayInterface
from app.account.models.user import User
from app.account.schemas.user import UserDTO
from app.account.services.auth import AuthService as AuthServiceClass
from app.account.services.user import UserService as UserServiceClass
from app.core.api import ErrorKey, NotAuthorizedException
from app.core.configs import app_config
from app.core.deps import EventsServiceDep, MailServiceDep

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


class CurrentUserGetter:
    def __init__(self, schema: type[BaseModel] | None = None):
        self._schema = schema

    async def __call__(
        self,
        auth_service: Annotated[AuthServiceClass, Depends(get_auth_service)],
        token: Annotated[str, Depends(reusable_oauth2)],
    ) -> User | BaseModel:
        try:
            user = await auth_service.get_user_by_access_token(token)
        except (InvalidInput, NotAuthorizedException):
            raise NotAuthorizedException('Invalid credentials', error_key=ErrorKey.AUTH_INVALID_ACCESS_TOKEN)

        return self._schema(**user.to_dict()) if self._schema else user


class ActiveUserGetter:
    def __init__(self, schema: type[BaseModel] | None = None):
        self._schema = schema

    async def __call__(self, user: Annotated[User, Depends(CurrentUserGetter())]) -> User | BaseModel:
        if not user.is_active():
            raise NotAuthorizedException('Invalid credentials', error_key=ErrorKey.AUTH_INVALID_ACCESS_TOKEN)

        return self._schema(**user.to_dict()) if self._schema else user


AuthServiceDep = Annotated[AuthServiceClass, Depends(get_auth_service)]
UserServiceDep = Annotated[UserServiceClass, Depends(get_user_service)]
CurrentUserDep = Annotated[User, Depends(CurrentUserGetter())]
ActiveUserDep = Annotated[User, Depends(ActiveUserGetter())]

# External

CurrentUser = Annotated[User, Depends(CurrentUserGetter(UserDTO))]
ActiveUser = Annotated[User, Depends(ActiveUserGetter(UserDTO))]
AccountGateway = Annotated[AccountGatewayInterface, Depends(get_gateway)]

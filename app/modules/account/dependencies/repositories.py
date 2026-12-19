from typing import Annotated

from fastapi import Depends

from app.core.deps import DBSessionDep
from app.modules.account.models.token import Token
from app.modules.account.models.user import User
from app.modules.account.repositories.token import TokenRepository
from app.modules.account.repositories.user import UserRepository


def get_user_repository(db: DBSessionDep) -> UserRepository:
    return UserRepository(db=db, model=User)


def get_token_repository(db: DBSessionDep) -> TokenRepository:
    return TokenRepository(db=db, model=Token)


UserRepoDep = Annotated[UserRepository, Depends(get_user_repository)]
TokenRepoDep = Annotated[TokenRepository, Depends(get_token_repository)]

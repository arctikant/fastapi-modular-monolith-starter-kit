from datetime import UTC, datetime, timedelta

import factory

from app.account.enums import TokenType
from app.account.models.token import Token
from app.account.security import generate_token, hash_token
from tests.factories.async_alchemy_factory import AsyncSQLAlchemyModelFactory


class TokenFactory(AsyncSQLAlchemyModelFactory):
    class Meta:
        model = Token

    token = factory.LazyFunction(lambda: generate_token(12))
    hash = factory.LazyAttribute(lambda obj: hash_token(obj.token))
    expires_at = factory.LazyFunction(lambda: datetime.now(UTC) + timedelta(days=1))
    type_id = TokenType.REFRESH

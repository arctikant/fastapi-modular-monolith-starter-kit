import factory

from app.modules.account.models.user import User, UserStatus
from app.modules.account.security import pwd_context
from tests.factories.async_alchemy_factory import AsyncSQLAlchemyModelFactory

_DEFAULT_PASSWORD_HASH = pwd_context.hash('1234567890')


class UserFactory(AsyncSQLAlchemyModelFactory):
    class Meta:
        model = User

    @staticmethod
    def get_password():
        return '1234567890'

    username = factory.Faker('user_name')
    email = factory.Faker('email')
    password_hash = _DEFAULT_PASSWORD_HASH
    status_id = UserStatus.ACTIVE.value

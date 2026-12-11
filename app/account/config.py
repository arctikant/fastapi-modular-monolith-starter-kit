from typing import ClassVar

from app.core.configs import BaseConfig


class AccountConfig(BaseConfig):
    _default_secrets: ClassVar[list[str]] = ['JWT_SECRET_KEY']

    USER_REGISTRATION_ALLOWED: bool = False

    FIRST_USER_EMAIL: str = ''
    FIRST_USER_PASSWORD: str = ''

    EMAIL_RESET_TOKEN_EXPIRE_MINUTES: int = 15
    ACCESS_TOKEN_EXPIRE_MINUTES: int = 30
    REFRESH_TOKEN_EXPIRE_DAYS: int = 7
    VERIFICATION_TOKEN_EXPIRE_HOURS: int = 1
    VERIFICATION_TOKEN_RATE_MINUTES: int = 5

    JWT_SECRET_KEY: str = ''
    JWT_ALGORITHM: str = 'HS256'


account_config = AccountConfig()

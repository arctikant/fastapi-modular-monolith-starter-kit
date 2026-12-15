from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    AnyUrl,
    BeforeValidator,
    Field,
    computed_field,
    model_validator,
)
from pydantic_core import MultiHostUrl

from app.core.configs.base_config import BaseConfig


class AppConfig(BaseConfig):
    _default_secrets: ClassVar[list[str]] = [
        'POSTGRES_PASSWORD',
        'SMTP_USER',
        'SMTP_PASSWORD',
        'EMAIL_SENDER_ADDRESS',
        'EMAIL_SENDER_NAME',
        'S3_SECRET_KEY',
    ]

    ENVIRONMENT: Literal['local', 'staging', 'production', 'testing'] = 'local'
    PROJECT_NAME: str = 'FastAPI Modular Monolith Starter Kit'
    DOMAIN: str = 'localhost'
    HOST: str = '0.0.0.0'
    PORT: int = 80

    @computed_field  # type: ignore[prop-decorator]
    @property
    def app_url(self) -> str:
        if self.ENVIRONMENT in ['local', 'testing']:
            return f'http://{self.DOMAIN}'
        return f'https://{self.DOMAIN}'

    API_V1_STR: str = '/api/v1'
    BACKEND_CORS_ORIGINS: Annotated[list[AnyUrl] | str, BeforeValidator(BaseConfig._parse_list)] = []
    RATE_LIMITER_ENABLED: bool = True

    FRONTEND_VERIFY_EMAIL_URL: str = 'http://localhost:3000/verify-email'

    POSTGRES_SERVER: str = ''
    POSTGRES_PORT: int = 5432
    POSTGRES_USER: str = ''
    POSTGRES_PASSWORD: str = ''
    POSTGRES_DB: str = ''
    SQL_ECHO: bool = False

    @computed_field  # type: ignore[misc]
    @property
    def postgres_url(self) -> MultiHostUrl:
        return MultiHostUrl.build(
            scheme='postgresql+psycopg',
            username=self.POSTGRES_USER,
            password=self.POSTGRES_PASSWORD,
            host=self.POSTGRES_SERVER,
            port=self.POSTGRES_PORT,
            path=self.POSTGRES_DB,
        )

    REDIS_HOST: str = ''
    REDIS_PORT: int = 6379
    REDIS_SOCKET_TIMEOUT: float = Field(default=2.0, gt=0)

    CACHE_ENABLED: bool = True
    CACHE_KEY_PREFIX: str = 'cache'

    @computed_field  # type: ignore[misc]
    @property
    def redis_url(self) -> str:
        return f'redis://{self.REDIS_HOST}:{self.REDIS_PORT}'

    SMTP_TLS: bool = True
    SMTP_SSL: bool = False
    SMTP_PORT: int = 587
    SMTP_HOST: str | None = None
    SMTP_USER: str | None = None
    SMTP_PASSWORD: str | None = None

    EMAIL_SENDER_ADDRESS: str | None = None
    EMAIL_SENDER_NAME: str | None = None

    @model_validator(mode='after')
    def _set_default_email_sender_name(self) -> Self:
        if not self.EMAIL_SENDER_NAME:
            self.EMAIL_SENDER_NAME = self.PROJECT_NAME
        return self

    @computed_field  # type: ignore[misc]
    @property
    def emails_configured(self) -> bool:
        return bool(self.SMTP_HOST and self.EMAIL_SENDER_ADDRESS)

    QUEUE_REDIS_BROKER_URL: str = ''
    QUEUE_REDIS_RESULT_BACKEND: str = ''

    LOG_LEVEL: str = 'INFO'
    LOG_DIR: str = 'logs'
    LOG_HANDLERS: Annotated[list[Literal['stream', 'file']] | str, BeforeValidator(BaseConfig._parse_list)] = ['stream']

    S3_ENDPOINT_URL: str = 'http://rustfs:9000'
    S3_PUBLIC_ENDPOINT_URL: str = 'http://localhost:9000'
    S3_ACCESS_KEY: str = 'rustfsadmin'
    S3_SECRET_KEY: str = 'rustfsadmin'
    S3_REGION: str = 'us-east-1'
    S3_ADDRESSING_STYLE: Literal['auto', 'virtual', 'path'] = 'path'
    S3_MAX_POOL_CONNECTIONS: int = Field(default=10, ge=1)
    S3_TEMP_BUCKET: str = 'temp-upload'
    S3_MAIN_BUCKET: str = 'main-storage'


app_config = AppConfig()

from typing import Annotated, ClassVar, Literal, Self

from pydantic import (
    AnyHttpUrl,
    AnyUrl,
    BeforeValidator,
    Field,
    RedisDsn,
    TypeAdapter,
    computed_field,
    field_validator,
    model_validator,
)
from pydantic_core import MultiHostUrl

from app.core.configs.base_config import BaseConfig

_FRONTEND_URL_ADAPTER = TypeAdapter(AnyHttpUrl)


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
    PORT: int = 8000

    @computed_field  # type: ignore[prop-decorator]
    @property
    def app_url(self) -> str:
        domain = self.DOMAIN.strip().rstrip('/')
        if self.ENVIRONMENT in ('local', 'testing'):
            if ':' in domain or self.PORT == 80:
                return f'http://{domain}'
            return f'http://{domain}:{self.PORT}'
        return f'https://{domain}'

    API_V1_STR: str = '/api/v1'
    BACKEND_CORS_ORIGINS: Annotated[list[AnyUrl] | str, BeforeValidator(BaseConfig._parse_list)] = []
    RATE_LIMITER_ENABLED: bool = True

    FRONTEND_URL: str = 'http://localhost:5173'

    @field_validator('FRONTEND_URL', mode='after')
    @classmethod
    def _validate_frontend_url(cls, value: str) -> str:
        stripped = value.strip().rstrip('/')
        parsed = _FRONTEND_URL_ADAPTER.validate_python(stripped)
        if parsed.query or parsed.fragment:
            raise ValueError('FRONTEND_URL must not include a query string or fragment.')
        return stripped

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

    REDIS_URL: RedisDsn = RedisDsn('redis://localhost:6379/0')
    REDIS_SOCKET_TIMEOUT: float = Field(default=2.0, gt=0)

    CACHE_ENABLED: bool = True
    CACHE_KEY_PREFIX: str = 'cache'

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

    QUEUE_REDIS_BROKER_URL: RedisDsn = RedisDsn('redis://localhost:6379/1')
    QUEUE_REDIS_RESULT_BACKEND: RedisDsn = RedisDsn('redis://localhost:6379/1')

    @field_validator('REDIS_URL', 'QUEUE_REDIS_BROKER_URL', 'QUEUE_REDIS_RESULT_BACKEND', mode='after')
    @classmethod
    def _reject_default_redis_password(cls, value: RedisDsn) -> RedisDsn:
        if value.password is not None and value.password.strip().lower() == 'changethis':
            raise ValueError("The Redis password is 'changethis', for security reasons, please change it.")
        return value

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

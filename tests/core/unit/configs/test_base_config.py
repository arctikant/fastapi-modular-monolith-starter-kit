from typing import Any, ClassVar

import pytest
from pydantic import ValidationError

from app.core.configs import BaseConfig
from app.core.configs.app import AppConfig
from app.modules.account.config import AccountConfig


class OptionalSecretConfig(BaseConfig):
    _default_secrets: ClassVar[list[str]] = ['OPTIONAL_SECRET']

    OPTIONAL_SECRET: str | None = None


class RequiredSecretConfig(BaseConfig):
    _default_secrets: ClassVar[list[str]] = ['REQUIRED_SECRET']

    REQUIRED_SECRET: str = ''


class TestBaseConfig:
    @pytest.mark.parametrize('value', ['', '   ', 'changethis', 'CHANGETHIS', '  ChangeThis  '])
    def test_optional_secret_rejects_empty_and_changethis(self, value: str) -> None:
        with pytest.raises(ValidationError):
            OptionalSecretConfig(OPTIONAL_SECRET=value)

    @pytest.mark.parametrize('value', [None, 'real-secret'])
    def test_optional_secret_allows_none_and_valid_value(self, value: str | None) -> None:
        cfg = OptionalSecretConfig(OPTIONAL_SECRET=value)
        assert cfg.OPTIONAL_SECRET == value

    @pytest.mark.parametrize('value', [None, '', '   ', 'changethis', 'CHANGETHIS'])
    def test_required_secret_rejects_none_empty_and_changethis(self, value: str | None) -> None:
        with pytest.raises(ValidationError):
            RequiredSecretConfig.model_validate({'REQUIRED_SECRET': value})

    def test_required_secret_allows_valid_value(self) -> None:
        cfg = RequiredSecretConfig(REQUIRED_SECRET='super-secret-value')
        assert cfg.REQUIRED_SECRET == 'super-secret-value'

    def test_account_config_rejects_empty_jwt_secret(self) -> None:
        with pytest.raises(ValidationError, match='JWT_SECRET_KEY'):
            AccountConfig(JWT_SECRET_KEY='')


def _build_app_config(**overrides: Any) -> AppConfig:
    defaults: dict[str, Any] = {
        'POSTGRES_PASSWORD': 'test-password',
        'S3_SECRET_KEY': 'test-s3-secret',
        'SMTP_USER': None,
        'SMTP_PASSWORD': None,
        'EMAIL_SENDER_ADDRESS': None,
        'EMAIL_SENDER_NAME': None,
    }
    defaults.update(overrides)
    return AppConfig(_env_file=None, **defaults)


class TestAppConfig:
    def test_port_defaults_to_8000(self) -> None:
        assert AppConfig.model_fields['PORT'].default == 8000

    @pytest.mark.parametrize(
        ('environment', 'domain', 'port', 'expected_url'),
        [
            ('local', 'localhost', 8000, 'http://localhost:8000'),
            ('local', 'localhost', 80, 'http://localhost'),
            ('local', 'localhost', 9000, 'http://localhost:9000'),
            ('local', 'localhost:8080', 8000, 'http://localhost:8080'),
            ('testing', 'localhost', 8000, 'http://localhost:8000'),
            ('staging', 'staging.example.com', 8000, 'https://staging.example.com'),
            ('production', 'api.example.com/', 8000, 'https://api.example.com'),
        ],
    )
    def test_app_url_formatting(
        self,
        environment: str,
        domain: str,
        port: int,
        expected_url: str,
    ) -> None:
        cfg = _build_app_config(ENVIRONMENT=environment, DOMAIN=domain, PORT=port)
        assert cfg.app_url == expected_url

    def test_frontend_url_strips_trailing_slash_and_defaults_cleanly(self) -> None:
        default_cfg = _build_app_config()
        assert default_cfg.FRONTEND_URL == 'http://localhost:5173'

        custom_cfg = _build_app_config(FRONTEND_URL='  https://app.example.com/subpath/  ')
        assert custom_cfg.FRONTEND_URL == 'https://app.example.com/subpath'

    @pytest.mark.parametrize(
        'invalid_url',
        [
            '',
            'not-a-url',
            'ftp://example.com',
            'https://app.example.com?foo=bar',
            'https://app.example.com#section',
        ],
    )
    def test_frontend_url_rejects_invalid_http_urls(self, invalid_url: str) -> None:
        with pytest.raises(ValidationError):
            _build_app_config(FRONTEND_URL=invalid_url)

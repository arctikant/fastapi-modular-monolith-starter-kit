from typing import ClassVar

import pytest
from pydantic import ValidationError

from app.account.config import AccountConfig
from app.core.configs import BaseConfig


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

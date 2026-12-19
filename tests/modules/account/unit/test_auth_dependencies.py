from datetime import UTC, datetime
from typing import get_args
from unittest.mock import AsyncMock, MagicMock

import pytest

from app.core.api import InvalidInput, NotAuthorizedException
from app.modules.account import ActiveUser, CurrentUser, UserDTO
from app.modules.account.dependencies.services import (
    get_active_user,
    get_active_user_dto,
    get_current_user,
    get_current_user_dto,
)
from app.modules.account.enums import AccountErrorKey, UserStatus
from app.modules.account.models.user import User


def _build_user(user_id: int = 1, status_id: UserStatus = UserStatus.ACTIVE) -> User:
    now = datetime.now(UTC)
    return User(
        id=user_id,
        username='alice',
        email='alice@example.com',
        status_id=status_id.value,
        created_at=now,
        updated_at=now,
    )


class TestAuthDependencies:
    def test_external_user_annotations_expose_user_dto(self) -> None:
        assert get_args(CurrentUser)[0] is UserDTO
        assert get_args(ActiveUser)[0] is UserDTO

    async def test_get_current_user_allows_non_active_user_and_normalizes_errors(self) -> None:
        unverified = _build_user(user_id=7, status_id=UserStatus.NOT_VERIFIED)
        auth_service = MagicMock()
        auth_service.get_user_by_access_token = AsyncMock(return_value=unverified)

        resolved = await get_current_user(auth_service=auth_service, token='valid-token')
        assert resolved is unverified
        auth_service.get_user_by_access_token.assert_awaited_once_with('valid-token', require_active=False)

        auth_service.get_user_by_access_token = AsyncMock(side_effect=InvalidInput('Invalid access token'))
        with pytest.raises(NotAuthorizedException) as exc_info:
            await get_current_user(auth_service=auth_service, token='bad-token')
        assert exc_info.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

    async def test_get_active_user_and_dto_wrappers(self) -> None:
        unverified = _build_user(user_id=8, status_id=UserStatus.NOT_VERIFIED)
        with pytest.raises(NotAuthorizedException) as exc_info:
            await get_active_user(unverified)
        assert exc_info.value.error_key == AccountErrorKey.INVALID_ACCESS_TOKEN.value

        unverified_dto = await get_current_user_dto(unverified)
        assert isinstance(unverified_dto, UserDTO)
        assert unverified_dto.id == 8
        assert unverified_dto.status_id == UserStatus.NOT_VERIFIED.value

        active = _build_user(user_id=9, status_id=UserStatus.ACTIVE)
        assert await get_active_user(active) is active

        active_dto = await get_active_user_dto(active)
        assert isinstance(active_dto, UserDTO)
        assert active_dto.id == 9
        assert active_dto.status_id == UserStatus.ACTIVE.value

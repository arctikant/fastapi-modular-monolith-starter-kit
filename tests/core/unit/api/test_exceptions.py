from enum import StrEnum

import pytest
from fastapi import status as http_status
from starlette.requests import Request
from starlette.responses import Response as StarletteResponse

from app.core.api import (
    ActionNotAllowed,
    ConflictException,
    ErrorKey,
    GeneralException,
    InvalidInput,
    NotAuthorizedException,
    NotFoundException,
    RateLimitExceededException,
)
from app.core.api.controlled_rate_limiter import default_rate_limit_callback


class CustomErrorKey(StrEnum):
    CUSTOM_FAILURE = 'custom.failure'


class TestApiExceptions:
    def test_general_exception_defaults_and_error_key_normalization(self) -> None:
        exc = GeneralException(message='boom', status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR)
        assert exc.message == 'boom'
        assert exc.status_code == http_status.HTTP_500_INTERNAL_SERVER_ERROR
        assert exc.title == 'Internal Server Error'
        assert exc.error_key is None
        assert exc.error_params is None
        assert exc.headers is None

        with_core_key = GeneralException(
            message='core error',
            status_code=http_status.HTTP_400_BAD_REQUEST,
            error_key=ErrorKey.COMMON_VALIDATION_ERROR,
            error_params={'field': 'email'},
            title='Custom Title',
        )
        assert with_core_key.title == 'Custom Title'
        assert with_core_key.error_key == 'common.validation_error'
        assert type(with_core_key.error_key) is str
        assert with_core_key.error_params == {'field': 'email'}

        with_custom_enum = GeneralException(
            message='custom error',
            status_code=http_status.HTTP_400_BAD_REQUEST,
            error_key=CustomErrorKey.CUSTOM_FAILURE,
        )
        assert with_custom_enum.error_key == 'custom.failure'
        assert type(with_custom_enum.error_key) is str

        with_plain_str = GeneralException(
            message='str error',
            status_code=http_status.HTTP_400_BAD_REQUEST,
            error_key='module.plain_key',
        )
        assert with_plain_str.error_key == 'module.plain_key'

        unknown_status = GeneralException(message='weird', status_code=599)
        assert unknown_status.title == 'Error'

    def test_invalid_input_defaults_and_error_metadata(self) -> None:
        exc = InvalidInput('bad input')
        assert exc.status_code == http_status.HTTP_400_BAD_REQUEST
        assert exc.title == 'Bad Request'
        assert exc.error_key is None
        assert exc.error_params is None

        with_meta = InvalidInput(
            'too short',
            status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
            error_key=CustomErrorKey.CUSTOM_FAILURE,
            error_params={'min_len': 8},
            headers={'X-Reason': 'validation'},
            title='Invalid Field',
        )
        assert with_meta.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert with_meta.title == 'Invalid Field'
        assert with_meta.error_key == 'custom.failure'
        assert with_meta.error_params == {'min_len': 8}
        assert with_meta.headers == {'X-Reason': 'validation'}

    def test_not_found_exception_defaults(self) -> None:
        exc = NotFoundException()
        assert exc.message == 'The requested resource was not found.'
        assert exc.status_code == http_status.HTTP_404_NOT_FOUND
        assert exc.title == 'Not Found'
        assert exc.error_key == ErrorKey.COMMON_NOT_FOUND.value
        assert exc.error_params is None

        custom = NotFoundException(
            message='Missing item',
            error_key='item.not_found',
            error_params={'id': 42},
            title='Item Missing',
        )
        assert custom.title == 'Item Missing'
        assert custom.error_key == 'item.not_found'
        assert custom.error_params == {'id': 42}

    def test_not_authorized_exception_defaults(self) -> None:
        exc = NotAuthorizedException()
        assert exc.message == 'Not authorized'
        assert exc.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert exc.title == 'Unauthorized'
        assert exc.error_key == ErrorKey.COMMON_NOT_AUTHORIZED.value
        assert exc.headers == {'WWW-Authenticate': 'Bearer'}

        merged = NotAuthorizedException(headers={'X-Custom': '1'})
        assert merged.headers == {'X-Custom': '1', 'WWW-Authenticate': 'Bearer'}

        preserved = NotAuthorizedException(headers={'www-authenticate': 'Bearer realm="api"', 'X-Custom': '1'})
        assert preserved.headers == {'www-authenticate': 'Bearer realm="api"', 'X-Custom': '1'}

    def test_conflict_exception_defaults(self) -> None:
        exc = ConflictException()
        assert exc.message == 'The request conflicts with the current state of the resource.'
        assert exc.status_code == http_status.HTTP_409_CONFLICT
        assert exc.title == 'Conflict'
        assert exc.error_key == ErrorKey.COMMON_CONFLICT.value
        assert exc.error_params is None

        custom = ConflictException(
            message='Email is already in use',
            error_key=CustomErrorKey.CUSTOM_FAILURE,
            error_params={'field': 'email'},
            headers={'X-Conflict': 'email'},
            title='Duplicate Resource',
        )
        assert custom.title == 'Duplicate Resource'
        assert custom.error_key == 'custom.failure'
        assert custom.error_params == {'field': 'email'}
        assert custom.headers == {'X-Conflict': 'email'}

    def test_action_not_allowed_defaults(self) -> None:
        exc = ActionNotAllowed('Forbidden')
        assert exc.status_code == http_status.HTTP_403_FORBIDDEN
        assert exc.title == 'Forbidden'
        assert exc.error_key == ErrorKey.PERMISSION_ACTION_NOT_ALLOWED.value
        assert exc.error_params is None

        custom = ActionNotAllowed(
            'Denied',
            error_key=CustomErrorKey.CUSTOM_FAILURE,
            error_params={'limit': 5},
            title='Policy Denied',
        )
        assert custom.title == 'Policy Denied'
        assert custom.error_key == 'custom.failure'
        assert custom.error_params == {'limit': 5}

    def test_rate_limit_exceeded_exception_defaults_and_retry_after(self) -> None:
        exc = RateLimitExceededException()
        assert exc.message == 'Too many requests. Please try again later.'
        assert exc.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert exc.title == 'Too Many Requests'
        assert exc.error_key == ErrorKey.COMMON_RATE_LIMITED.value
        assert exc.headers is None
        assert exc.retry_after_seconds is None

        caller_headers = {'X-RateLimit-Remaining': '0'}
        with_retry = RateLimitExceededException(
            retry_after_seconds=30,
            headers=caller_headers,
            error_params={'seconds': 30},
        )
        assert caller_headers == {'X-RateLimit-Remaining': '0'}
        assert with_retry.headers == {
            'X-RateLimit-Remaining': '0',
            'Retry-After': '30',
        }
        assert with_retry.retry_after_seconds == 30
        assert with_retry.error_params == {'seconds': 30}

        clamped_zero = RateLimitExceededException(retry_after_seconds=0)
        assert clamped_zero.headers == {'Retry-After': '1'}

        clamped_negative = RateLimitExceededException(retry_after_seconds=-5)
        assert clamped_negative.headers == {'Retry-After': '1'}

    async def test_default_rate_limit_callback_raises_rate_limit_exceeded(self) -> None:
        request = Request({'type': 'http', 'method': 'GET', 'path': '/test', 'headers': []})
        response = StarletteResponse()

        with pytest.raises(RateLimitExceededException) as exc_info:
            await default_rate_limit_callback(request, response)

        assert exc_info.value.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert exc_info.value.title == 'Too Many Requests'
        assert exc_info.value.error_key == ErrorKey.COMMON_RATE_LIMITED.value

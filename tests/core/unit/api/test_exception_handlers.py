import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import status as http_status
from fastapi.exceptions import RequestValidationError
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app.core.api import (
    ErrorKey,
    GeneralException,
    InvalidInput,
    RateLimitExceededException,
    ResponseStatus,
)
from app.core.exception_handlers import ExceptionHandlers


class _SamplePayload(BaseModel):
    count: int


class TestExceptionHandlers:
    @pytest.fixture
    def request_obj(self) -> Request:
        return Request({'type': 'http', 'method': 'GET', 'path': '/test', 'headers': []})

    async def test_general_api_exception_handler_serialization(self, request_obj: Request) -> None:
        minimal_exc = InvalidInput('Invalid field')
        minimal_resp = await ExceptionHandlers.general_api_exception_handler(request_obj, minimal_exc)
        minimal_body: dict[str, Any] = json.loads(bytes(minimal_resp.body))

        assert minimal_resp.status_code == http_status.HTTP_400_BAD_REQUEST
        assert minimal_body == {
            'code': ResponseStatus.INVALID_INPUT.value,
            'message': 'Invalid field',
        }
        assert 'error_key' not in minimal_body
        assert 'error_params' not in minimal_body

        detailed_exc = GeneralException(
            message='Too many attempts',
            status_code=http_status.HTTP_429_TOO_MANY_REQUESTS,
            status=ResponseStatus.RATE_LIMITED,
            error_key=ErrorKey.COMMON_RATE_LIMITED,
            error_params={'minutes': 5},
            headers={'X-Custom': 'value'},
        )
        detailed_resp = await ExceptionHandlers.general_api_exception_handler(request_obj, detailed_exc)
        detailed_body: dict[str, Any] = json.loads(bytes(detailed_resp.body))

        assert detailed_resp.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert detailed_resp.headers['X-Custom'] == 'value'
        assert detailed_body == {
            'code': ResponseStatus.RATE_LIMITED.value,
            'message': 'Too many attempts',
            'error_key': ErrorKey.COMMON_RATE_LIMITED.value,
            'error_params': {'minutes': 5},
        }

    async def test_general_api_exception_handler_rate_limit_retry_after(self, request_obj: Request) -> None:
        exc = RateLimitExceededException(retry_after_seconds=45)
        resp = await ExceptionHandlers.general_api_exception_handler(request_obj, exc)
        body: dict[str, Any] = json.loads(bytes(resp.body))

        assert resp.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert resp.headers['Retry-After'] == '45'
        assert body == {
            'code': ResponseStatus.RATE_LIMITED.value,
            'message': 'Too many requests. Please try again later.',
            'error_key': ErrorKey.COMMON_RATE_LIMITED.value,
        }

    async def test_validation_exception_handler_request_validation_error(self, request_obj: Request) -> None:
        exc = RequestValidationError([{'loc': ('body', 'email'), 'msg': 'Field required', 'type': 'missing'}])
        resp = await ExceptionHandlers.validation_exception_handler(request_obj, exc)
        body: dict[str, Any] = json.loads(bytes(resp.body))

        assert resp.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert body['code'] == ResponseStatus.VALIDATION_ERROR.value
        assert body['message'] == 'Validation error'
        assert body['error_key'] == ErrorKey.COMMON_VALIDATION_ERROR.value
        assert isinstance(body['details'], list)
        assert len(body['details']) == 1

    async def test_validation_exception_handler_pydantic_validation_error(self, request_obj: Request) -> None:
        with pytest.raises(ValidationError) as exc_info:
            _SamplePayload.model_validate({'count': 'not-an-int'})

        resp = await ExceptionHandlers.validation_exception_handler(request_obj, exc_info.value)
        body: dict[str, Any] = json.loads(bytes(resp.body))

        assert resp.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert body['code'] == ResponseStatus.VALIDATION_ERROR.value
        assert body['message'] == 'Validation error'
        assert body['error_key'] == ErrorKey.COMMON_VALIDATION_ERROR.value
        assert isinstance(body['details'], list)
        assert len(body['details']) == 1

    async def test_general_exception_handler_logs_and_returns_internal_error(self, request_obj: Request) -> None:
        with patch('app.core.exception_handlers.logger.a_exception', new_callable=AsyncMock) as mock_log:
            resp = await ExceptionHandlers.general_exception_handler(request_obj, RuntimeError('boom'))

        mock_log.assert_awaited_once_with('unhandled_exception')
        body: dict[str, Any] = json.loads(bytes(resp.body))
        assert resp.status_code == http_status.HTTP_500_INTERNAL_SERVER_ERROR
        assert body == {
            'code': ResponseStatus.ERROR.value,
            'message': 'An internal server error occurred. Please try again later.',
            'error_key': ErrorKey.COMMON_INTERNAL_ERROR.value,
        }

    async def test_general_exception_handler_propagates_request_id(self, request_obj: Request) -> None:
        request_obj.state.request_id = 'req-500-xyz'

        with patch('app.core.exception_handlers.logger.a_exception', new_callable=AsyncMock) as mock_log:
            resp = await ExceptionHandlers.general_exception_handler(request_obj, RuntimeError('boom'))

        mock_log.assert_awaited_once_with('unhandled_exception', request_id='req-500-xyz')
        assert resp.status_code == http_status.HTTP_500_INTERNAL_SERVER_ERROR
        assert resp.headers['X-Request-ID'] == 'req-500-xyz'

    async def test_http_exception_handler_routing(self, request_obj: Request) -> None:
        unauth_exc = StarletteHTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            headers={'WWW-Authenticate': 'Bearer'},
        )
        unauth_resp = await ExceptionHandlers.http_exception_handler(request_obj, unauth_exc)
        unauth_body: dict[str, Any] = json.loads(bytes(unauth_resp.body))
        assert unauth_resp.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert unauth_resp.headers['WWW-Authenticate'] == 'Bearer'
        assert unauth_body == {
            'code': ResponseStatus.NOT_AUTHORIZED.value,
            'message': 'Not authorized',
            'error_key': ErrorKey.COMMON_NOT_AUTHORIZED.value,
        }

        not_found_exc = StarletteHTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail='Endpoint missing',
        )
        not_found_resp = await ExceptionHandlers.http_exception_handler(request_obj, not_found_exc)
        not_found_body: dict[str, Any] = json.loads(bytes(not_found_resp.body))
        assert not_found_resp.status_code == http_status.HTTP_404_NOT_FOUND
        assert not_found_body == {
            'code': ResponseStatus.NOT_FOUND_ERROR.value,
            'message': 'Endpoint missing',
            'error_key': ErrorKey.COMMON_NOT_FOUND.value,
        }

        other_exc = StarletteHTTPException(
            status_code=http_status.HTTP_405_METHOD_NOT_ALLOWED,
            detail='Method Not Allowed',
        )
        other_resp = await ExceptionHandlers.http_exception_handler(request_obj, other_exc)
        other_body: dict[str, Any] = json.loads(bytes(other_resp.body))
        assert other_resp.status_code == http_status.HTTP_405_METHOD_NOT_ALLOWED
        assert other_body == {
            'code': ResponseStatus.ERROR.value,
            'message': 'Method Not Allowed',
        }
        assert 'error_key' not in other_body

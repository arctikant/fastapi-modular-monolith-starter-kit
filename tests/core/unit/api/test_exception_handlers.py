import json
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from fastapi import FastAPI
from fastapi import status as http_status
from fastapi.exceptions import RequestValidationError
from httpx import ASGITransport, AsyncClient
from pydantic import BaseModel, ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.requests import Request

from app.core.api import (
    PROBLEM_MEDIA_TYPE,
    ErrorKey,
    GeneralException,
    InvalidInput,
    ProblemDetail,
    RateLimitExceededException,
)
from app.core.api.schemas import http_status_title
from app.core.exception_handlers import ExceptionHandlers


class _SamplePayload(BaseModel):
    count: int


class TestExceptionHandlers:
    @pytest.fixture
    def request_obj(self) -> Request:
        return Request({'type': 'http', 'method': 'GET', 'path': '/test', 'headers': []})

    def test_get_handlers_does_not_intercept_server_validation_error(self) -> None:
        handlers = ExceptionHandlers.get_handlers()
        assert RequestValidationError in handlers
        assert ValidationError not in handlers

    async def test_general_api_exception_handler_serialization(self, request_obj: Request) -> None:
        minimal_exc = InvalidInput('Invalid field')
        minimal_resp = await ExceptionHandlers.general_api_exception_handler(request_obj, minimal_exc)
        minimal_body: dict[str, Any] = json.loads(bytes(minimal_resp.body))

        assert minimal_resp.status_code == http_status.HTTP_400_BAD_REQUEST
        assert minimal_resp.media_type == PROBLEM_MEDIA_TYPE
        parsed_minimal = ProblemDetail.model_validate(minimal_body, extra='forbid')
        assert parsed_minimal.type == 'about:blank'
        assert parsed_minimal.title == 'Bad Request'
        assert parsed_minimal.status == http_status.HTTP_400_BAD_REQUEST
        assert parsed_minimal.detail == 'Invalid field'
        assert parsed_minimal.instance == '/test'
        assert 'error_key' not in minimal_body
        assert 'error_params' not in minimal_body
        assert 'errors' not in minimal_body

        detailed_exc = GeneralException(
            message='Too many attempts',
            status_code=http_status.HTTP_429_TOO_MANY_REQUESTS,
            error_key=ErrorKey.COMMON_RATE_LIMITED,
            error_params={'minutes': 5},
            headers={'X-Custom': 'value'},
            title='Rate Limit Reached',
        )
        detailed_resp = await ExceptionHandlers.general_api_exception_handler(request_obj, detailed_exc)
        detailed_body: dict[str, Any] = json.loads(bytes(detailed_resp.body))

        assert detailed_resp.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert detailed_resp.media_type == PROBLEM_MEDIA_TYPE
        assert detailed_resp.headers['X-Custom'] == 'value'
        parsed_detailed = ProblemDetail.model_validate(detailed_body, extra='forbid')
        assert parsed_detailed.type == f'urn:problem:{ErrorKey.COMMON_RATE_LIMITED.value}'
        assert parsed_detailed.title == 'Rate Limit Reached'
        assert parsed_detailed.status == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert parsed_detailed.detail == 'Too many attempts'
        assert parsed_detailed.instance == '/test'
        assert parsed_detailed.error_key == ErrorKey.COMMON_RATE_LIMITED.value
        assert parsed_detailed.error_params == {'minutes': 5}

    async def test_general_api_exception_handler_rate_limit_retry_after(self, request_obj: Request) -> None:
        exc = RateLimitExceededException(retry_after_seconds=45)
        resp = await ExceptionHandlers.general_api_exception_handler(request_obj, exc)
        body: dict[str, Any] = json.loads(bytes(resp.body))

        assert resp.status_code == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert resp.media_type == PROBLEM_MEDIA_TYPE
        assert resp.headers['Retry-After'] == '45'
        parsed = ProblemDetail.model_validate(body, extra='forbid')
        assert parsed.type == f'urn:problem:{ErrorKey.COMMON_RATE_LIMITED.value}'
        assert parsed.title == 'Too Many Requests'
        assert parsed.status == http_status.HTTP_429_TOO_MANY_REQUESTS
        assert parsed.detail == 'Too many requests. Please try again later.'
        assert parsed.error_key == ErrorKey.COMMON_RATE_LIMITED.value

    async def test_validation_exception_handler_request_validation_error(self, request_obj: Request) -> None:
        exc = RequestValidationError(
            [
                {
                    'loc': ('body', 'password'),
                    'msg': 'Field required',
                    'type': 'missing',
                    'input': 'super-secret-input',
                    'ctx': {'error': ValueError('unserializable context')},
                }
            ]
        )
        resp = await ExceptionHandlers.validation_exception_handler(request_obj, exc)
        raw_text = bytes(resp.body).decode()
        body: dict[str, Any] = json.loads(raw_text)

        assert resp.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert resp.media_type == PROBLEM_MEDIA_TYPE
        parsed = ProblemDetail.model_validate(body, extra='forbid')
        assert parsed.type == f'urn:problem:{ErrorKey.COMMON_VALIDATION_ERROR.value}'
        assert parsed.title == http_status_title(http_status.HTTP_422_UNPROCESSABLE_CONTENT)
        assert parsed.status == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert parsed.detail == 'Validation error'
        assert parsed.error_key == ErrorKey.COMMON_VALIDATION_ERROR.value
        assert parsed.errors is not None
        assert len(parsed.errors) == 1
        assert parsed.errors[0].loc == ['body', 'password']
        assert parsed.errors[0].msg == 'Field required'
        assert parsed.errors[0].type == 'missing'
        assert 'super-secret-input' not in raw_text
        assert 'unserializable context' not in raw_text
        assert 'input' not in body['errors'][0]

    async def test_server_side_validation_error_maps_to_logged_500(self) -> None:
        test_app = FastAPI()
        for exc_class, handler in ExceptionHandlers.get_handlers().items():
            test_app.add_exception_handler(exc_class, handler)

        @test_app.get('/broken-serialization')
        async def broken_serialization() -> dict[str, int]:
            validated = _SamplePayload.model_validate({'count': 'not-an-int'})
            return {'count': validated.count}

        with patch('app.core.exception_handlers.logger.a_exception', new_callable=AsyncMock) as mock_log:
            async with AsyncClient(
                transport=ASGITransport(app=test_app, raise_app_exceptions=False),
                base_url='http://test',
            ) as client:
                resp = await client.get('/broken-serialization')

        mock_log.assert_awaited_once_with('unhandled_exception')
        assert resp.status_code == http_status.HTTP_500_INTERNAL_SERVER_ERROR
        assert resp.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(resp.json(), extra='forbid')
        assert problem.type == f'urn:problem:{ErrorKey.COMMON_INTERNAL_ERROR.value}'
        assert problem.error_key == ErrorKey.COMMON_INTERNAL_ERROR.value
        assert problem.errors is None

    async def test_general_exception_handler_logs_and_returns_internal_error(self, request_obj: Request) -> None:
        with patch('app.core.exception_handlers.logger.a_exception', new_callable=AsyncMock) as mock_log:
            resp = await ExceptionHandlers.general_exception_handler(request_obj, RuntimeError('boom'))

        mock_log.assert_awaited_once_with('unhandled_exception')
        body: dict[str, Any] = json.loads(bytes(resp.body))
        assert resp.status_code == http_status.HTTP_500_INTERNAL_SERVER_ERROR
        assert resp.media_type == PROBLEM_MEDIA_TYPE
        parsed = ProblemDetail.model_validate(body, extra='forbid')
        assert parsed.type == f'urn:problem:{ErrorKey.COMMON_INTERNAL_ERROR.value}'
        assert parsed.title == 'Internal Server Error'
        assert parsed.status == http_status.HTTP_500_INTERNAL_SERVER_ERROR
        assert parsed.detail == 'An internal server error occurred. Please try again later.'
        assert parsed.error_key == ErrorKey.COMMON_INTERNAL_ERROR.value

    async def test_general_exception_handler_propagates_request_id(self, request_obj: Request) -> None:
        request_obj.state.request_id = 'req-500-xyz'

        with patch('app.core.exception_handlers.logger.a_exception', new_callable=AsyncMock) as mock_log:
            resp = await ExceptionHandlers.general_exception_handler(request_obj, RuntimeError('boom'))

        mock_log.assert_awaited_once_with('unhandled_exception', request_id='req-500-xyz')
        assert resp.status_code == http_status.HTTP_500_INTERNAL_SERVER_ERROR
        assert resp.media_type == PROBLEM_MEDIA_TYPE
        assert resp.headers['X-Request-ID'] == 'req-500-xyz'

    async def test_http_exception_handler_routing(self, request_obj: Request) -> None:
        # 401 without headers still falls back to WWW-Authenticate: Bearer
        unauth_no_headers = StarletteHTTPException(status_code=http_status.HTTP_401_UNAUTHORIZED)
        unauth_fallback_resp = await ExceptionHandlers.http_exception_handler(request_obj, unauth_no_headers)
        assert unauth_fallback_resp.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert unauth_fallback_resp.media_type == PROBLEM_MEDIA_TYPE
        assert unauth_fallback_resp.headers['WWW-Authenticate'] == 'Bearer'

        # 401 with custom WWW-Authenticate preserves caller's header
        unauth_exc = StarletteHTTPException(
            status_code=http_status.HTTP_401_UNAUTHORIZED,
            headers={'WWW-Authenticate': 'Bearer realm="api"', 'X-Auth-Source': 'proxy'},
        )
        unauth_resp = await ExceptionHandlers.http_exception_handler(request_obj, unauth_exc)
        unauth_body: dict[str, Any] = json.loads(bytes(unauth_resp.body))
        assert unauth_resp.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert unauth_resp.media_type == PROBLEM_MEDIA_TYPE
        assert unauth_resp.headers['WWW-Authenticate'] == 'Bearer realm="api"'
        assert unauth_resp.headers['X-Auth-Source'] == 'proxy'
        parsed_unauth = ProblemDetail.model_validate(unauth_body, extra='forbid')
        assert parsed_unauth.type == f'urn:problem:{ErrorKey.COMMON_NOT_AUTHORIZED.value}'
        assert parsed_unauth.title == 'Unauthorized'
        assert parsed_unauth.detail == 'Not authorized'
        assert parsed_unauth.error_key == ErrorKey.COMMON_NOT_AUTHORIZED.value

        not_found_exc = StarletteHTTPException(
            status_code=http_status.HTTP_404_NOT_FOUND,
            detail='Endpoint missing',
        )
        not_found_resp = await ExceptionHandlers.http_exception_handler(request_obj, not_found_exc)
        not_found_body: dict[str, Any] = json.loads(bytes(not_found_resp.body))
        assert not_found_resp.status_code == http_status.HTTP_404_NOT_FOUND
        assert not_found_resp.media_type == PROBLEM_MEDIA_TYPE
        parsed_not_found = ProblemDetail.model_validate(not_found_body, extra='forbid')
        assert parsed_not_found.type == f'urn:problem:{ErrorKey.COMMON_NOT_FOUND.value}'
        assert parsed_not_found.title == 'Not Found'
        assert parsed_not_found.detail == 'Endpoint missing'
        assert parsed_not_found.error_key == ErrorKey.COMMON_NOT_FOUND.value

        other_exc = StarletteHTTPException(
            status_code=http_status.HTTP_405_METHOD_NOT_ALLOWED,
            detail='Method Not Allowed',
        )
        other_resp = await ExceptionHandlers.http_exception_handler(request_obj, other_exc)
        other_body: dict[str, Any] = json.loads(bytes(other_resp.body))
        assert other_resp.status_code == http_status.HTTP_405_METHOD_NOT_ALLOWED
        assert other_resp.media_type == PROBLEM_MEDIA_TYPE
        parsed_other = ProblemDetail.model_validate(other_body, extra='forbid')
        assert parsed_other.type == 'about:blank'
        assert parsed_other.title == 'Method Not Allowed'
        assert parsed_other.detail == 'Method Not Allowed'
        assert 'error_key' not in other_body

    @pytest.mark.parametrize('status_code', [http_status.HTTP_304_NOT_MODIFIED, http_status.HTTP_204_NO_CONTENT])
    async def test_http_exception_handler_bodyless_statuses(self, request_obj: Request, status_code: int) -> None:
        exc = StarletteHTTPException(status_code=status_code, headers={'ETag': '"v1"'})
        resp = await ExceptionHandlers.http_exception_handler(request_obj, exc)

        assert resp.status_code == status_code
        assert bytes(resp.body) == b''
        assert resp.headers['ETag'] == '"v1"'

    async def test_instance_uses_scope_path_without_root_path_duplication_or_query_leak(self) -> None:
        req = Request(
            {
                'type': 'http',
                'method': 'GET',
                'root_path': '/api',
                'path': '/api/v1/items',
                'query_string': b'token=secret-token',
                'headers': [],
            }
        )
        resp = await ExceptionHandlers.general_api_exception_handler(req, InvalidInput('Bad input'))
        body: dict[str, Any] = json.loads(bytes(resp.body))

        parsed = ProblemDetail.model_validate(body, extra='forbid')
        assert parsed.instance == '/api/v1/items'
        assert 'secret-token' not in parsed.instance

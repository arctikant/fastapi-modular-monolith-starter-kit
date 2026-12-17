from collections.abc import Mapping

from fastapi import Request
from fastapi import status as http_status
from fastapi.exceptions import RequestValidationError
from fastapi.utils import is_body_allowed_for_status_code
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import Response

from app.core.api import (
    PROBLEM_MEDIA_TYPE,
    ErrorKey,
    GeneralException,
    ProblemDetail,
    ValidationErrorDetail,
)
from app.core.api.schemas import http_status_title, problem_type_uri
from app.core.deps import logger
from app.core.middlewares import REQUEST_ID_HEADER


def _request_instance(request: Request) -> str | None:
    path = request.scope.get('path')
    return str(path) if path else None


def _format_validation_errors(exc: RequestValidationError) -> list[ValidationErrorDetail]:
    # Emit only loc, msg, and type so raw input values (e.g., passwords) and non-JSON ctx objects never leak.
    return [
        ValidationErrorDetail(
            loc=list(err['loc']),
            msg=str(err['msg']),
            type=str(err['type']),
        )
        for err in exc.errors()
    ]


def _problem_response(
    request: Request,
    *,
    status_code: int,
    detail: str,
    title: str | None = None,
    error_key: str | None = None,
    error_params: dict[str, str | int] | None = None,
    errors: list[ValidationErrorDetail] | None = None,
    headers: Mapping[str, str] | None = None,
) -> Response:
    problem = ProblemDetail(
        type=problem_type_uri(error_key),
        title=title or http_status_title(status_code),
        status=status_code,
        detail=detail,
        instance=_request_instance(request),
        error_key=error_key,
        error_params=error_params,
        errors=errors,
    )
    return Response(
        content=problem.model_dump_json(exclude_none=True),
        status_code=status_code,
        headers=headers,
        media_type=PROBLEM_MEDIA_TYPE,
    )


class ExceptionHandlers:
    @staticmethod
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        return _problem_response(
            request,
            status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail='Validation error',
            error_key=ErrorKey.COMMON_VALIDATION_ERROR.value,
            errors=_format_validation_errors(exc),
        )

    @staticmethod
    async def general_api_exception_handler(request: Request, exc: GeneralException):
        return _problem_response(
            request,
            status_code=exc.status_code,
            title=exc.title,
            detail=exc.message,
            error_key=exc.error_key,
            error_params=exc.error_params,
            headers=exc.headers,
        )

    @staticmethod
    async def general_exception_handler(request: Request, exc: Exception):
        request_id = getattr(request.state, 'request_id', None)
        if request_id:
            await logger.a_exception('unhandled_exception', request_id=request_id)
            headers = {REQUEST_ID_HEADER: str(request_id)}
        else:
            await logger.a_exception('unhandled_exception')
            headers = None

        return _problem_response(
            request,
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail='An internal server error occurred. Please try again later.',
            error_key=ErrorKey.COMMON_INTERNAL_ERROR.value,
            headers=headers,
        )

    @staticmethod
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if not is_body_allowed_for_status_code(exc.status_code):
            return Response(status_code=exc.status_code, headers=exc.headers)

        if exc.status_code == http_status.HTTP_404_NOT_FOUND:
            return await ExceptionHandlers.not_found_exception_handler(request, exc)
        if exc.status_code == http_status.HTTP_401_UNAUTHORIZED:
            return await ExceptionHandlers.unauthorized_exception_handler(request, exc)

        return _problem_response(
            request,
            status_code=exc.status_code,
            detail=str(exc.detail) if exc.detail else http_status_title(exc.status_code),
            headers=exc.headers,
        )

    @staticmethod
    async def unauthorized_exception_handler(request: Request, exc: StarletteHTTPException):
        resolved_headers = dict(exc.headers) if exc.headers else {}
        if not any(key.lower() == 'www-authenticate' for key in resolved_headers):
            resolved_headers['WWW-Authenticate'] = 'Bearer'

        return _problem_response(
            request,
            status_code=exc.status_code,
            detail='Not authorized',
            error_key=ErrorKey.COMMON_NOT_AUTHORIZED.value,
            headers=resolved_headers,
        )

    @staticmethod
    async def not_found_exception_handler(request: Request, exc: StarletteHTTPException):
        return _problem_response(
            request,
            status_code=exc.status_code,
            detail=str(exc.detail) if exc.detail else 'The requested resource was not found.',
            error_key=ErrorKey.COMMON_NOT_FOUND.value,
            headers=exc.headers,
        )

    @staticmethod
    def get_handlers():
        return {
            RequestValidationError: ExceptionHandlers.validation_exception_handler,
            StarletteHTTPException: ExceptionHandlers.http_exception_handler,
            GeneralException: ExceptionHandlers.general_api_exception_handler,
            Exception: ExceptionHandlers.general_exception_handler,
        }

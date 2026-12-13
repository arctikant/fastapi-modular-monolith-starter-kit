from typing import Any

from fastapi import Request
from fastapi import status as http_status
from fastapi.encoders import jsonable_encoder
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from pydantic import ValidationError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.core.api import ErrorKey, GeneralException, ResponseStatus
from app.core.deps import logger
from app.core.middlewares import REQUEST_ID_HEADER


class ExceptionHandlers:
    @staticmethod
    async def validation_exception_handler(request: Request, exc: RequestValidationError | ValidationError):
        return JSONResponse(
            status_code=http_status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                'code': ResponseStatus.VALIDATION_ERROR.value,
                'message': 'Validation error',
                'error_key': ErrorKey.COMMON_VALIDATION_ERROR.value,
                'details': exc.errors() if isinstance(exc, ValidationError) else jsonable_encoder(exc.errors()),
            },
        )

    @staticmethod
    async def general_api_exception_handler(request: Request, exc: GeneralException):
        content: dict[str, Any] = {
            'code': exc.status.value,
            'message': exc.message,
        }
        if exc.error_key is not None:
            content['error_key'] = str(exc.error_key)
        if exc.error_params is not None:
            content['error_params'] = exc.error_params

        return JSONResponse(
            status_code=exc.status_code,
            content=content,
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

        return JSONResponse(
            status_code=http_status.HTTP_500_INTERNAL_SERVER_ERROR,
            content={
                'code': ResponseStatus.ERROR.value,
                'message': 'An internal server error occurred. Please try again later.',
                'error_key': ErrorKey.COMMON_INTERNAL_ERROR.value,
            },
            headers=headers,
        )

    @staticmethod
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if exc.status_code == http_status.HTTP_404_NOT_FOUND:
            return await ExceptionHandlers.not_found_exception_handler(request, exc)
        elif exc.status_code == http_status.HTTP_401_UNAUTHORIZED:
            return await ExceptionHandlers.unauthorized_exception_handler(request, exc)

        # Handle other HTTP exceptions here or return a default response
        return JSONResponse(
            status_code=exc.status_code,
            content={
                'code': ResponseStatus.ERROR.value,
                'message': str(exc.detail),
            },
            headers=exc.headers,
        )

    @staticmethod
    async def unauthorized_exception_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                'code': ResponseStatus.NOT_AUTHORIZED.value,
                'message': 'Not authorized',
                'error_key': ErrorKey.COMMON_NOT_AUTHORIZED.value,
            },
            headers=exc.headers,
        )

    @staticmethod
    async def not_found_exception_handler(request: Request, exc: StarletteHTTPException):
        return JSONResponse(
            status_code=exc.status_code,
            content={
                'code': ResponseStatus.NOT_FOUND_ERROR.value,
                'message': exc.detail or 'The requested resource was not found.',
                'error_key': ErrorKey.COMMON_NOT_FOUND.value,
            },
            headers=exc.headers,
        )

    @staticmethod
    def get_handlers():
        return {
            RequestValidationError: ExceptionHandlers.validation_exception_handler,
            ValidationError: ExceptionHandlers.validation_exception_handler,
            StarletteHTTPException: ExceptionHandlers.http_exception_handler,
            GeneralException: ExceptionHandlers.general_api_exception_handler,
            Exception: ExceptionHandlers.general_exception_handler,
        }

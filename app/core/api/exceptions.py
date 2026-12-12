from enum import StrEnum

from fastapi import status as http_status

from app.core.api.error_keys import ErrorKey
from app.core.api.schemas import ResponseStatus


class GeneralException(Exception):
    def __init__(
        self,
        message: str,
        status_code: int,
        status: ResponseStatus = ResponseStatus.ERROR,
        error_key: StrEnum | str | None = None,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.status = status
        self.error_key: str | None = error_key.value if isinstance(error_key, StrEnum) else error_key
        self.error_params = error_params
        self.headers = headers


class InvalidInput(GeneralException):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_key: StrEnum | str | None = None,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=(status_code or http_status.HTTP_400_BAD_REQUEST),
            status=ResponseStatus.INVALID_INPUT,
            error_key=error_key,
            error_params=error_params,
            headers=headers,
        )


class NotFoundException(GeneralException):
    def __init__(
        self,
        message: str = 'The requested resource was not found.',
        status_code: int = http_status.HTTP_404_NOT_FOUND,
        error_key: StrEnum | str | None = ErrorKey.COMMON_NOT_FOUND,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            status=ResponseStatus.NOT_FOUND_ERROR,
            error_key=error_key,
            error_params=error_params,
            headers=headers,
        )


class NotAuthorizedException(GeneralException):
    def __init__(
        self,
        message: str = 'Not authorized',
        status_code: int = http_status.HTTP_401_UNAUTHORIZED,
        error_key: StrEnum | str | None = ErrorKey.COMMON_NOT_AUTHORIZED,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            status=ResponseStatus.NOT_AUTHORIZED,
            error_key=error_key,
            error_params=error_params,
            headers=headers if headers is not None else {'WWW-Authenticate': 'Bearer'},
        )


class RateLimitExceededException(GeneralException):
    def __init__(
        self,
        message: str = 'Too many requests. Please try again later.',
        status_code: int = http_status.HTTP_429_TOO_MANY_REQUESTS,
        error_key: StrEnum | str | None = ErrorKey.COMMON_RATE_LIMITED,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        retry_after_seconds: int | None = None,
    ) -> None:
        resolved_headers = dict(headers) if headers else {}
        if retry_after_seconds is not None:
            resolved_headers['Retry-After'] = str(max(1, retry_after_seconds))
        super().__init__(
            message=message,
            status_code=status_code,
            status=ResponseStatus.RATE_LIMITED,
            error_key=error_key,
            error_params=error_params,
            headers=resolved_headers or None,
        )
        self.retry_after_seconds = retry_after_seconds


class ActionNotAllowed(GeneralException):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_key: StrEnum | str | None = ErrorKey.PERMISSION_ACTION_NOT_ALLOWED,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=(status_code or http_status.HTTP_403_FORBIDDEN),
            status=ResponseStatus.ACTION_NOT_ALLOWED,
            error_key=error_key,
            error_params=error_params,
            headers=headers,
        )

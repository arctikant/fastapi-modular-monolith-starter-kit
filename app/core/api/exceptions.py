from enum import StrEnum

from fastapi import status as http_status

from app.core.api.error_keys import ErrorKey
from app.core.api.schemas import http_status_title


class GeneralException(Exception):
    """Base API exception mapped to an RFC 9457 `ProblemDetail` response."""

    def __init__(
        self,
        message: str,
        status_code: int,
        error_key: StrEnum | str | None = None,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        title: str | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.title = title or http_status_title(status_code)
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
        title: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=(status_code or http_status.HTTP_400_BAD_REQUEST),
            error_key=error_key,
            error_params=error_params,
            headers=headers,
            title=title,
        )


class NotFoundException(GeneralException):
    def __init__(
        self,
        message: str = 'The requested resource was not found.',
        status_code: int = http_status.HTTP_404_NOT_FOUND,
        error_key: StrEnum | str | None = ErrorKey.COMMON_NOT_FOUND,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        title: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_key=error_key,
            error_params=error_params,
            headers=headers,
            title=title,
        )


class NotAuthorizedException(GeneralException):
    def __init__(
        self,
        message: str = 'Not authorized',
        status_code: int = http_status.HTTP_401_UNAUTHORIZED,
        error_key: StrEnum | str | None = ErrorKey.COMMON_NOT_AUTHORIZED,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        title: str | None = None,
    ) -> None:
        resolved_headers = dict(headers) if headers else {}
        if not any(key.lower() == 'www-authenticate' for key in resolved_headers):
            resolved_headers['WWW-Authenticate'] = 'Bearer'
        super().__init__(
            message=message,
            status_code=status_code,
            error_key=error_key,
            error_params=error_params,
            headers=resolved_headers,
            title=title,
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
        title: str | None = None,
    ) -> None:
        resolved_headers = dict(headers) if headers else {}
        if retry_after_seconds is not None:
            resolved_headers['Retry-After'] = str(max(1, retry_after_seconds))
        super().__init__(
            message=message,
            status_code=status_code,
            error_key=error_key,
            error_params=error_params,
            headers=resolved_headers or None,
            title=title,
        )
        self.retry_after_seconds = retry_after_seconds


class ConflictException(GeneralException):
    def __init__(
        self,
        message: str = 'The request conflicts with the current state of the resource.',
        status_code: int = http_status.HTTP_409_CONFLICT,
        error_key: StrEnum | str | None = ErrorKey.COMMON_CONFLICT,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        title: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            error_key=error_key,
            error_params=error_params,
            headers=headers,
            title=title,
        )


class ActionNotAllowed(GeneralException):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        error_key: StrEnum | str | None = ErrorKey.PERMISSION_ACTION_NOT_ALLOWED,
        error_params: dict[str, str | int] | None = None,
        headers: dict[str, str] | None = None,
        title: str | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=(status_code or http_status.HTTP_403_FORBIDDEN),
            error_key=error_key,
            error_params=error_params,
            headers=headers,
            title=title,
        )

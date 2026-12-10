from fastapi import status as http_status

from app.core.api.schemas import ResponseStatus


class GeneralException(Exception):
    def __init__(
        self,
        message: str,
        status_code: int,
        status: ResponseStatus = ResponseStatus.ERROR,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.status_code = status_code
        self.status = status
        self.headers = headers


class InvalidInput(GeneralException):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=(status_code or http_status.HTTP_400_BAD_REQUEST),
            status=ResponseStatus.INVALID_INPUT,
            headers=headers,
        )


class NotFoundException(GeneralException):
    def __init__(
        self,
        message: str = 'The requested resource was not found.',
        status_code: int = http_status.HTTP_404_NOT_FOUND,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            status=ResponseStatus.NOT_FOUND_ERROR,
            headers=headers,
        )


class NotAuthorizedException(GeneralException):
    def __init__(
        self,
        message: str = 'Not authorized',
        status_code: int = http_status.HTTP_401_UNAUTHORIZED,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=status_code,
            status=ResponseStatus.NOT_AUTHORIZED,
            headers=headers if headers is not None else {'WWW-Authenticate': 'Bearer'},
        )

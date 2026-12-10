from fastapi import status as http_status

from app.core.api import GeneralException, InvalidInput, ResponseStatus

__all__ = [
    'ActionNotAllowed',
    'InvalidInput',
]


class ActionNotAllowed(GeneralException):
    def __init__(
        self,
        message: str,
        status_code: int | None = None,
        headers: dict[str, str] | None = None,
    ) -> None:
        super().__init__(
            message=message,
            status_code=(status_code or http_status.HTTP_403_FORBIDDEN),
            status=ResponseStatus.ACTION_NOT_ALLOWED,
            headers=headers,
        )

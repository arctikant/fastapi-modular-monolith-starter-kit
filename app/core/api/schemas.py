from http import HTTPStatus
from typing import Any

from pydantic import BaseModel

from app.core.db import Pagination

PROBLEM_MEDIA_TYPE = 'application/problem+json'
PROBLEM_TYPE_PREFIX = 'urn:problem:'


def http_status_title(status_code: int) -> str:
    """Return the standard HTTP reason phrase for a status code, falling back to `'Error'`."""
    try:
        return HTTPStatus(status_code).phrase
    except ValueError:
        return 'Error'


def problem_type_uri(error_key: str | None) -> str:
    """Build an RFC 9457 `type` URI from an optional machine-readable `error_key`."""
    return f'{PROBLEM_TYPE_PREFIX}{error_key}' if error_key else 'about:blank'


class ValidationErrorDetail(BaseModel):
    """Sanitized field-level validation error entry (omits raw `input` values)."""

    loc: list[str | int]
    msg: str
    type: str


class ProblemDetail(BaseModel):
    """RFC 9457 Problem Details payload for HTTP API error responses."""

    type: str
    title: str
    status: int
    detail: str
    instance: str | None = None
    error_key: str | None = None
    error_params: dict[str, str | int] | None = None
    errors: list[ValidationErrorDetail] | None = None


class MessageResponse(BaseModel):
    """Status message response for asynchronous or accepted operations."""

    message: str


class PaginatedResponse[T](BaseModel):
    """Direct paginated collection response containing typed items and pagination metadata."""

    items: list[T]
    pagination: Pagination


def problem_responses(*status_codes: int) -> dict[int | str, dict[str, Any]]:
    """Build OpenAPI `responses=` mappings documenting `application/problem+json` `ProblemDetail` errors.

    Emits `$ref: '#/components/schemas/ProblemDetail'` and expects `configure_problem_openapi(app)`
    to register `ProblemDetail` in `components.schemas`.
    """
    return {
        code: {
            'description': http_status_title(code),
            'content': {
                PROBLEM_MEDIA_TYPE: {
                    'schema': {'$ref': '#/components/schemas/ProblemDetail'},
                },
            },
        }
        for code in status_codes
    }

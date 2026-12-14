from dataclasses import dataclass
from enum import Enum
from typing import Annotated, Self

from pydantic import BaseModel, model_serializer, model_validator

from app.core.db import Pagination


@dataclass
class OmitIfNone:
    pass


class ResponseStatus(Enum):
    SUCCESS = 0
    ERROR = 1000
    INVALID_INPUT = 1010
    VALIDATION_ERROR = 1011
    NOT_FOUND_ERROR = 1020
    NOT_AUTHORIZED = 1030
    ACTION_NOT_ALLOWED = 1031
    RATE_LIMITED = 1032


class ResponseMeta(BaseModel):
    pagination: Pagination


class Response[T](BaseModel):
    code: ResponseStatus = ResponseStatus.SUCCESS
    message: str | None = None
    data: Annotated[T | None, OmitIfNone()] = None

    @model_validator(mode='after')
    def _set_default_message(self) -> Self:
        if self.message is None:
            self.message = self.code.name.lower().replace('_', ' ')
        return self

    @model_serializer
    def _serialize(self):
        omit_if_none_fields = {
            k for k, v in type(self).model_fields.items() if any(isinstance(m, OmitIfNone) for m in v.metadata)
        }

        return {k: v for k, v in self if k not in omit_if_none_fields or v is not None}


class PaginatedResponse[T](Response[T]):
    meta: Annotated[ResponseMeta | None, OmitIfNone()] = None

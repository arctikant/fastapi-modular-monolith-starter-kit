from collections.abc import Sequence
from enum import StrEnum
from typing import Any

from pydantic import BaseModel as BaseSchema
from pydantic import ConfigDict, Field
from sqlalchemy import Select, func, select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.base import ExecutableOption


class SortOrder(StrEnum):
    asc = 'asc'
    desc = 'desc'


class SortParam(BaseSchema):
    field: str
    order: SortOrder = SortOrder.asc


class FilterParam(BaseSchema):
    field: str
    value: Any


class ListParams(BaseSchema):
    sort: list[SortParam] | None = Field(None, description='Sorting parameters')
    filters: list[FilterParam] | None = Field(None, description='Filtering parameters')
    search: str | None = Field(None, description='Search query')
    page: int = Field(1, ge=1, description='Page number')
    per_page: int = Field(10, ge=1, le=100, description='Items per page')


class Pagination(BaseSchema):
    total: int
    page: int
    per_page: int


class PaginatedResult[T](BaseSchema):
    model_config = ConfigDict(arbitrary_types_allowed=True)

    items: list[T]
    pagination: Pagination

    def to_schema[U: BaseSchema](self, schema: type[U]) -> 'PaginatedResult[U]':
        """Convert paginated items to the given Pydantic schema."""
        return PaginatedResult(
            items=[schema.model_validate(item) for item in self.items],
            pagination=self.pagination,
        )


async def paginate[T](
    db: AsyncSession,
    query: Select[T],
    params: ListParams,
    *,
    order_by: Sequence[Any] | None = None,
    options: Sequence[ExecutableOption] | None = None,
    unique: bool = False,
) -> PaginatedResult[T]:
    """Execute a paginated query and return typed items with pagination metadata."""
    total = await db.scalar(select(func.count()).select_from(query.subquery())) or 0
    pagination = Pagination(total=total, page=params.page, per_page=params.per_page)
    if total == 0:
        return PaginatedResult(items=[], pagination=pagination)

    page_query = query
    if options:
        page_query = page_query.options(*options)
    if order_by:
        page_query = page_query.order_by(*order_by)
    page_query = page_query.offset((params.page - 1) * params.per_page).limit(params.per_page)

    result = await db.execute(page_query)
    if unique:
        result = result.unique()

    return PaginatedResult(items=list(result.scalars().all()), pagination=pagination)

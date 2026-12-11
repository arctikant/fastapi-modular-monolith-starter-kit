from collections.abc import Set as AbstractSet
from typing import Any, ClassVar

from pydantic import BaseModel, ConfigDict, Field, field_validator

from app.core.db import FilterParam, ListParams, SortOrder, SortParam


class ListQuery(BaseModel):
    """Base FastAPI query model converting typed query params into `ListParams`."""

    model_config = ConfigDict(use_enum_values=True, extra='forbid')

    _base_fields: ClassVar[set[str]] = {'sort', 'search', 'page', 'per_page'}
    _excluded_filter_fields: ClassVar[AbstractSet[str]] = frozenset()
    _sortable_fields: ClassVar[AbstractSet[str]] = frozenset()

    sort: list[str] | None = Field(default=None, description='Sort fields (e.g. id:desc,username:asc)')
    search: str | None = Field(default=None, max_length=100, description='Search query')
    page: int = Field(default=1, ge=1, description='Page number')
    per_page: int = Field(default=10, ge=1, le=100, description='Items per page')

    @field_validator('search')
    @classmethod
    def _strip_search(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator('sort', mode='before')
    @classmethod
    def _validate_sort(cls, value: Any) -> Any:
        if value is None:
            return None

        if isinstance(value, str):
            if not value.strip():
                return None
            raw_values = [value]
        elif isinstance(value, list):
            if not all(isinstance(item, str) for item in value):
                return value
            raw_values = value
        else:
            return value

        items = [item.strip() for raw in raw_values for item in raw.split(',') if item.strip()]
        if not items:
            return None

        if not cls._sortable_fields:
            raise ValueError('Sorting is not supported on this endpoint')

        allowed = ', '.join(sorted(cls._sortable_fields))
        normalized: list[str] = []
        seen_fields: set[str] = set()
        for item in items:
            parts = item.split(':')
            if len(parts) > 2:
                raise ValueError('Invalid sort parameter format; expected "field" or "field:asc|desc"')

            field = parts[0].strip()
            if not field or field not in cls._sortable_fields:
                raise ValueError(f'Invalid sort field "{field}". Allowed fields: {allowed}')

            if field in seen_fields:
                raise ValueError(f'Duplicate sort field "{field}"')
            seen_fields.add(field)

            if len(parts) == 2:
                raw_order = parts[1].strip().lower()
                try:
                    order = SortOrder(raw_order)
                except ValueError as exc:
                    raise ValueError(f'Invalid sort order "{parts[1].strip()}". Expected "asc" or "desc"') from exc
            else:
                order = SortOrder.asc

            normalized.append(f'{field}:{order.value}')

        return normalized

    def to_list_params(self) -> ListParams:
        """Convert validated query parameters into repository-level `ListParams`."""
        sort_params = (
            [SortParam(field=field, order=SortOrder(order)) for field, order in (item.split(':') for item in self.sort)]
            if self.sort
            else None
        )
        excluded_fields = self._base_fields | set(self._excluded_filter_fields)
        filters: list[FilterParam] = []
        for name, value in self.model_dump(exclude=excluded_fields, exclude_none=True).items():
            if isinstance(value, list) and not value:
                continue
            filters.append(FilterParam(field=name, value=value))

        return ListParams(
            sort=sort_params,
            filters=filters or None,
            search=self.search,
            page=self.page,
            per_page=self.per_page,
        )

from enum import StrEnum
from typing import Any, Literal

from pydantic import BaseModel as BaseSchema
from pydantic import ConfigDict, Field
from sqlalchemy import Select, delete, exists, func, or_, select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import joinedload, selectinload, subqueryload, with_expression

from app.core.db.base_model import BaseModel, SoftDeleteMixin
from app.core.db.exceptions import DatabaseException
from app.core.services.log import get_log_service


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


class BaseRepository[ModelType: BaseModel, CreateSchemaType: BaseSchema, UpdateSchemaType: BaseSchema]:
    search_fields: tuple[str, ...] = ()

    def __init__(self, db: AsyncSession, model: type[ModelType]):
        self._db = db
        self._model = model

    async def get(
        self,
        model_id: str | int,
        with_deleted: bool = False,
        filters: dict[str, Any] | None = None,
        relations: dict[Literal['select', 'joined', 'subquery'], list[str]] | None = None,
    ) -> ModelType | None:
        query = self._base_select(with_deleted=with_deleted).where(self._model.id == model_id)  # type: ignore

        query = self._filter(query=query, filters=filters)
        query = self._load_relations(query=query, relations=relations)
        result = await self._db.execute(query)

        return result.scalars().first()

    async def first(
        self,
        with_deleted: bool = False,
        filters: dict[str, Any] | None = None,
        relations: dict[Literal['select', 'joined', 'subquery'], list[str]] | None = None,
    ) -> ModelType | None:
        query = self._base_select(with_deleted=with_deleted)
        query = self._filter(query=query, filters=filters)
        query = self._load_relations(query=query, relations=relations).limit(1)

        result = await self._db.execute(query)
        if relations and 'joined' in relations:
            result = result.unique()

        return result.scalars().first()

    async def exists(self, with_deleted: bool = False, filters: dict[str, Any] | None = None) -> bool | None:
        query = self._base_select(with_deleted=with_deleted)

        if filters:
            query = self._filter(query=query, filters=filters)

        return await self._db.scalar(exists(query).select())

    async def count(self, with_deleted: bool = False, filters: dict[str, Any] | None = None) -> int:
        query = self._base_select(with_deleted=with_deleted)

        if filters:
            query = self._filter(query=query, filters=filters)

        return await self._db.scalar(select(func.count()).select_from(query.subquery())) or 0

    async def get_paginated_list(
        self,
        params: ListParams,
        schema: type[BaseSchema] | None = None,
        with_deleted: bool = False,
        filters: dict[str, Any] | None = None,
        relations: dict[Literal['select', 'joined', 'subquery'], list[str]] | None = None,
        expressions: list[tuple[Any, Any]] | None = None,
    ) -> PaginatedResult:
        base_query = self._base_select(with_deleted=with_deleted)

        merged_filters = self._convert_params_to_filters(params) | (filters or {})
        if merged_filters:
            base_query = self._filter(query=base_query, filters=merged_filters)

        base_query = self._apply_search(query=base_query, search=params.search)

        return await self._paginate(
            base_query=base_query,
            params=params,
            schema=schema,
            relations=relations,
            expressions=expressions,
        )

    async def get_list(
        self,
        with_deleted: bool = False,
        filters: dict[str, Any] | None = None,
        relations: dict[Literal['select', 'joined', 'subquery'], list[str]] | None = None,
    ) -> list[ModelType]:
        query = self._base_select(with_deleted=with_deleted)

        if filters:
            query = self._filter(query=query, filters=filters)

        query = self._load_relations(query=query, relations=relations)

        result = await self._db.execute(query)

        if relations and 'joined' in relations:
            result = result.unique()

        return list(result.scalars().all())

    def create(self, data: CreateSchemaType) -> ModelType:
        model = self._model(**data.model_dump(exclude_unset=True, exclude_none=True))
        self._db.add(model)

        return model

    def update(self, model: ModelType, data: UpdateSchemaType) -> ModelType:
        update_data = data if isinstance(data, dict) else data.model_dump(exclude_unset=True, exclude_none=True)
        model.update(update_data)
        self._db.add(model)

        return model

    def save(self, model: ModelType) -> ModelType:
        self._db.add(model)

        return model

    async def delete(self, model_id: int | None = None, model: ModelType | None = None, is_soft: bool = True) -> None:
        if model is None and model_id is not None:
            model = await self.get(model_id, not is_soft)

        if not model:
            return None

        if is_soft and self._is_soft_deletable():
            model.soft_delete()  # type: ignore
        else:
            await self._db.delete(model)

    async def delete_all(self, model_ids: list[int]) -> None:
        await self._db.execute(delete(self._model).where(self._model.id.in_(model_ids)))  # type: ignore

    async def refresh(self, model: ModelType, attribute_names: list[str] | None = None) -> None:
        await self._db.refresh(model, attribute_names=attribute_names)

    async def flush(self) -> None:
        await self._db.flush()

    async def commit(self) -> None:
        try:
            await self._db.commit()
        except SQLAlchemyError:
            await self._db.rollback()
            await get_log_service().a_exception('database_error')
            raise DatabaseException('Database error occurred')

    def _base_select(self, with_deleted: bool = False) -> Select:
        if self._is_soft_deletable() and not with_deleted:
            return self._model.select_not_deleted()  # type: ignore
        return select(self._model)

    def _filter(self, query: Select, filters: dict[str, Any] | None = None) -> Select:
        if filters:
            for field, value in filters.items():
                column = getattr(self._model, field)
                if value is None:
                    query = query.where(column.is_(None))
                elif isinstance(value, list):
                    query = query.where(column.in_(value))
                else:
                    query = query.where(column == value)

        return query

    def _apply_search(self, query: Select, search: str | None) -> Select:
        if not search or not self.search_fields:
            return query

        escaped = search.replace('\\', '\\\\').replace('%', '\\%').replace('_', '\\_')
        conditions = [
            getattr(self._model, field).ilike(f'%{escaped}%', escape='\\')
            for field in self.search_fields
            if hasattr(self._model, field)
        ]
        if conditions:
            query = query.where(or_(*conditions))

        return query

    def _convert_params_to_filters(self, params: ListParams) -> dict[str, Any]:
        return {item.field: item.value for item in params.filters} if params.filters else {}

    def _apply_sort_params(self, query: Select, params: ListParams) -> Select:
        if params.sort:
            for item in params.sort:
                column = getattr(self._model, item.field)
                query = query.order_by(column.desc() if item.order == SortOrder.desc else column)

        return query

    def _apply_expressions(self, query: Select, expressions: list[tuple[Any, Any]] | None) -> Select:
        if expressions:
            for attr, expr in expressions:
                query = query.options(with_expression(attr, expr))
        return query

    async def _paginate(
        self,
        base_query: Select,
        params: ListParams,
        schema: type[BaseSchema] | None = None,
        relations: dict[Literal['select', 'joined', 'subquery'], list[str]] | None = None,
        expressions: list[tuple[Any, Any]] | None = None,
    ) -> PaginatedResult:
        total = await self._db.scalar(select(func.count()).select_from(base_query.subquery())) or 0
        pagination = Pagination(total=total, page=params.page, per_page=params.per_page)
        if total == 0:
            return PaginatedResult(items=[], pagination=pagination)

        page_query = self._load_relations(query=base_query, relations=relations)
        page_query = self._apply_expressions(query=page_query, expressions=expressions)
        page_query = self._apply_sort_params(query=page_query, params=params)
        page_query = page_query.offset((params.page - 1) * params.per_page).limit(params.per_page)

        result = await self._db.execute(page_query)
        if relations and 'joined' in relations:
            result = result.unique()

        items: list[Any] = list(result.scalars().all())
        if schema:
            items = [schema.model_validate(item) for item in items]

        return PaginatedResult(items=items, pagination=pagination)

    def _is_soft_deletable(self) -> bool:
        return issubclass(self._model, SoftDeleteMixin)

    def _load_relations(
        self,
        query: Select,
        relations: dict[Literal['select', 'joined', 'subquery'], list[str]] | None = None,
    ) -> Select:
        if relations:
            for strategy, rels in relations.items():
                for relation_name in rels:
                    if strategy == 'joined':
                        loader = joinedload(getattr(self._model, relation_name))
                    elif strategy == 'subquery':
                        loader = subqueryload(getattr(self._model, relation_name))
                    else:
                        loader = selectinload(getattr(self._model, relation_name))

                    query = query.options(loader)

        return query

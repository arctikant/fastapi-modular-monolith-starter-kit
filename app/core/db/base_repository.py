from collections.abc import Sequence
from typing import Any

from pydantic import BaseModel as BaseSchema
from sqlalchemy import Select, delete, exists, func, or_, select
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.sql.base import ExecutableOption

from app.core.db.base_model import BaseModel, SoftDeleteMixin
from app.core.db.exceptions import DatabaseException, DatabaseIntegrityException
from app.core.db.pagination import ListParams, PaginatedResult, SortOrder, paginate
from app.core.services.log import get_log_service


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
        options: Sequence[ExecutableOption] | None = None,
        unique: bool = False,
    ) -> ModelType | None:
        query = self._base_select(with_deleted=with_deleted).where(self._model.id == model_id)  # type: ignore

        query = self._filter(query=query, filters=filters)
        if options:
            query = query.options(*options)

        result = await self._db.execute(query)
        if unique:
            result = result.unique()

        return result.scalars().first()

    async def first(
        self,
        with_deleted: bool = False,
        filters: dict[str, Any] | None = None,
        options: Sequence[ExecutableOption] | None = None,
        unique: bool = False,
    ) -> ModelType | None:
        query = self._base_select(with_deleted=with_deleted)
        query = self._filter(query=query, filters=filters)
        if options:
            query = query.options(*options)
        query = query.limit(1)

        result = await self._db.execute(query)
        if unique:
            result = result.unique()

        return result.scalars().first()

    async def exists(self, with_deleted: bool = False, filters: dict[str, Any] | None = None) -> bool:
        query = self._base_select(with_deleted=with_deleted)

        if filters:
            query = self._filter(query=query, filters=filters)

        return bool(await self._db.scalar(exists(query).select()))

    async def count(self, with_deleted: bool = False, filters: dict[str, Any] | None = None) -> int:
        query = self._base_select(with_deleted=with_deleted)

        if filters:
            query = self._filter(query=query, filters=filters)

        return await self._db.scalar(select(func.count()).select_from(query.subquery())) or 0

    async def get_paginated_list(
        self,
        params: ListParams,
        with_deleted: bool = False,
        filters: dict[str, Any] | None = None,
        options: Sequence[ExecutableOption] | None = None,
        unique: bool = False,
    ) -> PaginatedResult[ModelType]:
        base_query = self._base_select(with_deleted=with_deleted)

        merged_filters = self._convert_params_to_filters(params) | (filters or {})
        if merged_filters:
            base_query = self._filter(query=base_query, filters=merged_filters)

        base_query = self._apply_search(query=base_query, search=params.search)
        order_by = self._build_order_by(params)

        return await paginate(
            self._db,
            base_query,
            params,
            order_by=order_by,
            options=options,
            unique=unique,
        )

    async def get_list(
        self,
        with_deleted: bool = False,
        filters: dict[str, Any] | None = None,
        options: Sequence[ExecutableOption] | None = None,
        unique: bool = False,
    ) -> list[ModelType]:
        query = self._base_select(with_deleted=with_deleted)

        if filters:
            query = self._filter(query=query, filters=filters)

        if options:
            query = query.options(*options)

        result = await self._db.execute(query)

        if unique:
            result = result.unique()

        return list(result.scalars().all())

    def create(self, data: CreateSchemaType) -> ModelType:
        model = self._model(**data.model_dump(exclude_unset=True))
        self._db.add(model)

        return model

    def update(self, model: ModelType, data: UpdateSchemaType | dict[str, Any]) -> ModelType:
        update_data = data if isinstance(data, dict) else data.model_dump(exclude_unset=True)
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
        except IntegrityError as exc:
            await self._db.rollback()
            await get_log_service().a_exception('database_integrity_error')
            raise DatabaseIntegrityException('Database integrity error occurred') from exc
        except SQLAlchemyError as exc:
            await self._db.rollback()
            await get_log_service().a_exception('database_error')
            raise DatabaseException('Database error occurred') from exc

    def _base_select(self, with_deleted: bool = False) -> Select[ModelType]:
        if self._is_soft_deletable() and not with_deleted:
            return self._model.select_not_deleted()  # type: ignore
        return select(self._model)

    def _filter(self, query: Select[ModelType], filters: dict[str, Any] | None = None) -> Select[ModelType]:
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

    def _apply_search(self, query: Select[ModelType], search: str | None) -> Select[ModelType]:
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

    def _build_order_by(self, params: ListParams) -> list[Any]:
        if not params.sort:
            return []

        order_by: list[Any] = []
        for item in params.sort:
            column = getattr(self._model, item.field)
            order_by.append(column.desc() if item.order == SortOrder.desc else column)

        return order_by

    def _is_soft_deletable(self) -> bool:
        return issubclass(self._model, SoftDeleteMixin)

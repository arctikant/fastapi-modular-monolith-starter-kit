from enum import IntEnum
from typing import Annotated

import pytest
from fastapi import FastAPI, Query
from fastapi import status as http_status
from httpx import ASGITransport, AsyncClient
from pydantic import Field, ValidationError

from app.core.api import PROBLEM_MEDIA_TYPE, ErrorKey, ListQuery
from app.core.db import FilterParam, ListParams, SortOrder, SortParam
from app.core.exception_handlers import ExceptionHandlers


class SampleStatus(IntEnum):
    ACTIVE = 1
    INACTIVE = 2


class SampleListQuery(ListQuery):
    _sortable_fields = frozenset({'id', 'name', 'status_id'})

    id: list[int] | None = Field(default=None, description='Filter by IDs')
    name: str | None = Field(default=None, description='Filter by name')
    status_id: list[SampleStatus] | None = Field(default=None, description='Filter by status IDs')


class UnsortableListQuery(ListQuery):
    name: str | None = Field(default=None, description='Filter by name')


class ExcludedFilterListQuery(ListQuery):
    _sortable_fields = frozenset({'id'})
    _excluded_filter_fields = frozenset({'include_archived'})

    id: list[int] | None = Field(default=None, description='Filter by IDs')
    include_archived: bool = Field(default=False, description='Custom flag handled outside BaseRepository')


def _build_test_app() -> FastAPI:
    test_app = FastAPI()
    for exc_class, handler in ExceptionHandlers.get_handlers().items():
        test_app.add_exception_handler(exc_class, handler)

    @test_app.get('/items')
    async def list_items(query: Annotated[SampleListQuery, Query()]) -> dict:
        return query.to_list_params().model_dump(mode='json')

    @test_app.get('/unsortable')
    async def list_unsortable(query: Annotated[UnsortableListQuery, Query()]) -> dict:
        return query.to_list_params().model_dump(mode='json')

    return test_app


class TestListQuery:
    def test_to_list_params_defaults_and_conversion(self) -> None:
        query = SampleListQuery(
            sort=['id:desc,name'],
            id=[1, 2],
            name='alice',
            status_id=[SampleStatus.ACTIVE],
            search='  hello  ',
            page=3,
            per_page=25,
        )

        params = query.to_list_params()

        assert isinstance(params, ListParams)
        assert params.sort == [
            SortParam(field='id', order=SortOrder.desc),
            SortParam(field='name', order=SortOrder.asc),
        ]
        assert params.filters == [
            FilterParam(field='id', value=[1, 2]),
            FilterParam(field='name', value='alice'),
            FilterParam(field='status_id', value=[1]),
        ]
        assert params.search == 'hello'
        assert params.page == 3
        assert params.per_page == 25

    def test_search_whitespace_and_defaults(self) -> None:
        default_query = SampleListQuery()
        default_params = default_query.to_list_params()
        assert default_params.sort is None
        assert default_params.filters is None
        assert default_params.search is None
        assert default_params.page == 1
        assert default_params.per_page == 10

        assert SampleListQuery(search='   ').search is None
        assert SampleListQuery(search='').search is None
        assert SampleListQuery(sort=[' , ']).sort is None

    def test_direct_validation_rejects_unknown_sort_field(self) -> None:
        with pytest.raises(ValidationError):
            SampleListQuery(sort=['secret:asc'])

    def test_bare_string_and_case_insensitive_sort(self) -> None:
        query = SampleListQuery(sort='id:DESC,name')

        params = query.to_list_params()
        assert params.sort == [
            SortParam(field='id', order=SortOrder.desc),
            SortParam(field='name', order=SortOrder.asc),
        ]
        assert SampleListQuery(sort='   ').sort is None

    def test_excluded_filter_fields_and_empty_list_omitted(self) -> None:
        query = ExcludedFilterListQuery(id=[], include_archived=True)
        params = query.to_list_params()

        assert params.filters is None

        with_id = ExcludedFilterListQuery(id=[1], include_archived=True)
        assert with_id.to_list_params().filters == [FilterParam(field='id', value=[1])]

    async def test_fastapi_query_parsing_filters_and_sort(self) -> None:
        test_app = _build_test_app()
        async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
            single_filter = await client.get(
                '/items',
                params={'status_id': 1, 'name': '12345', 'sort': 'id:DESC,name:ASC', 'page': 2, 'per_page': 20},
            )
            multi_params = await client.get('/items?id=10&id=20&status_id=1&status_id=2&sort=id:desc&sort=name')

        assert single_filter.status_code == http_status.HTTP_200_OK
        assert single_filter.json() == {
            'sort': [{'field': 'id', 'order': 'desc'}, {'field': 'name', 'order': 'asc'}],
            'filters': [
                {'field': 'name', 'value': '12345'},
                {'field': 'status_id', 'value': [1]},
            ],
            'search': None,
            'page': 2,
            'per_page': 20,
        }

        assert multi_params.status_code == http_status.HTTP_200_OK
        assert multi_params.json() == {
            'sort': [{'field': 'id', 'order': 'desc'}, {'field': 'name', 'order': 'asc'}],
            'filters': [
                {'field': 'id', 'value': [10, 20]},
                {'field': 'status_id', 'value': [1, 2]},
            ],
            'search': None,
            'page': 1,
            'per_page': 10,
        }

    @pytest.mark.parametrize(
        ('path', 'query_string'),
        [
            ('/items', 'sort=secret:asc'),
            ('/items', 'sort=id:sideways'),
            ('/items', 'sort=id:asc:extra'),
            ('/items', 'sort=:asc'),
            ('/items', 'sort=id:asc,id:desc'),
            ('/items', 'sort=id:asc&sort=id'),
            ('/unsortable', 'sort=name'),
            ('/items', 'id=abc'),
            ('/items', 'status_id=999'),
            ('/items', 'unknown=1'),
        ],
    )
    async def test_invalid_query_params_return_422(self, path: str, query_string: str) -> None:
        test_app = _build_test_app()
        async with AsyncClient(transport=ASGITransport(app=test_app), base_url='http://test') as client:
            response = await client.get(f'{path}?{query_string}')

        body = response.json()
        assert response.status_code == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        assert body['status'] == http_status.HTTP_422_UNPROCESSABLE_CONTENT
        assert body['type'] == f'urn:problem:{ErrorKey.COMMON_VALIDATION_ERROR.value}'
        assert body['error_key'] == ErrorKey.COMMON_VALIDATION_ERROR.value
        assert isinstance(body['errors'], list)

    def test_openapi_exposes_typed_query_parameters(self) -> None:
        test_app = _build_test_app()
        parameters = test_app.openapi()['paths']['/items']['get']['parameters']
        param_names = [param['name'] for param in parameters]

        assert param_names == ['sort', 'search', 'page', 'per_page', 'id', 'name', 'status_id']

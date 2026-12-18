from fastapi import FastAPI
from fastapi import status as http_status
from pydantic import BaseModel

from app.core.api import PROBLEM_MEDIA_TYPE, configure_problem_openapi, problem_responses
from app.core.configs import app_config
from app.main import app


class TestOpenAPISchema:
    def test_app_openapi_uses_problem_detail_and_direct_schemas(self) -> None:
        spec = app.openapi()
        schemas = spec['components']['schemas']
        paths = spec['paths']

        assert 'ProblemDetail' in schemas
        assert 'ValidationErrorDetail' in schemas
        assert 'HTTPValidationError' not in schemas
        assert 'ValidationError' not in schemas
        assert {'type', 'title', 'status', 'detail'}.issubset(set(schemas['ProblemDetail']['required']))

        oauth_scheme = spec['components']['securitySchemes']['OAuth2PasswordBearer']
        assert oauth_scheme['flows']['password']['tokenUrl'] == f'{app_config.API_V1_STR}/account/auth/login'

        # Login returns flat RFC 6749 TokenResponse without publishing internal refresh_token length
        login_op = paths[f'{app_config.API_V1_STR}/account/auth/login']['post']
        login_200 = login_op['responses']['200']['content']['application/json']['schema']
        assert login_200['$ref'] == '#/components/schemas/TokenResponse'

        token_schema = schemas['TokenResponse']
        assert {
            'access_token',
            'token_type',
            'expires_in',
            'refresh_token',
            'refresh_token_expires_at',
        }.issubset(set(token_schema['required']))
        token_type_prop = token_schema['properties']['token_type']
        assert token_type_prop.get('const') == 'bearer' or token_type_prop.get('enum') == ['bearer']
        refresh_prop = token_schema['properties']['refresh_token']
        assert 'minLength' not in refresh_prop
        assert 'maxLength' not in refresh_prop

        # UserResponse non-nullable columns are required and non-nullable in OpenAPI
        user_schema = schemas['UserResponse']
        assert {'id', 'username', 'email', 'status_id'}.issubset(set(user_schema['required']))
        for required_field in ('id', 'username', 'email', 'status_id'):
            assert 'anyOf' not in user_schema['properties'][required_field]
        assert 'anyOf' in user_schema['properties']['pending_email']

        # Register documents 201 UserResponse, 403/409 ProblemDetail, and 422 ProblemDetail (no application/json 422)
        register_op = paths[f'{app_config.API_V1_STR}/account/auth/register']['post']
        register_201 = register_op['responses']['201']['content']['application/json']['schema']
        assert register_201['$ref'] == '#/components/schemas/UserResponse'
        assert register_op['responses']['403']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }
        assert register_op['responses']['409']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }
        assert register_op['responses']['422']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }

        # Reference routes document 401/404/429 error responses via problem_responses(...)
        profile_get_op = paths[f'{app_config.API_V1_STR}/account/profile']['get']
        assert profile_get_op['responses']['401']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }
        assert profile_get_op['responses']['429']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }

        user_get_op = paths[f'{app_config.API_V1_STR}/account/users/{{user_id}}']['get']
        assert user_get_op['responses']['404']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }

        job_get_op = paths[f'{app_config.API_V1_STR}/jobs/{{external_id}}']['get']
        assert job_get_op['responses']['404']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }

        # 204 No Content endpoints
        logout_op = paths[f'{app_config.API_V1_STR}/account/auth/logout']['post']
        assert '204' in logout_op['responses']
        profile_delete_op = paths[f'{app_config.API_V1_STR}/account/profile']['delete']
        assert '204' in profile_delete_op['responses']

        # 202 Accepted MessageResponse endpoint
        restore_op = paths[f'{app_config.API_V1_STR}/account/auth/restore-password']['post']
        restore_202 = restore_op['responses']['202']['content']['application/json']['schema']
        assert restore_202['$ref'] == '#/components/schemas/MessageResponse'

        # Health and readiness probes at root
        health_op = paths['/health']['get']
        assert health_op['responses']['200']['content']['application/json']['schema'] == {
            '$ref': '#/components/schemas/HealthResponse'
        }
        ready_op = paths['/ready']['get']
        assert ready_op['responses']['200']['content']['application/json']['schema'] == {
            '$ref': '#/components/schemas/ReadinessResponse'
        }
        assert ready_op['responses']['503']['content']['application/json']['schema'] == {
            '$ref': '#/components/schemas/ReadinessResponse'
        }

        # Paginated endpoint exposes non-nullable items & pagination directly
        users_op = paths[f'{app_config.API_V1_STR}/account/users']['get']
        users_200_ref = users_op['responses']['200']['content']['application/json']['schema']['$ref']
        paginated_name = users_200_ref.removeprefix('#/components/schemas/')
        paginated_schema = schemas[paginated_name]
        assert set(paginated_schema['required']) == {'items', 'pagination'}
        assert paginated_schema['properties']['items']['type'] == 'array'

        # Rate-limit 429 ProblemDetail responses documented across peer modules
        storage_upload_op = paths[f'{app_config.API_V1_STR}/storage/upload-url']['post']
        assert storage_upload_op['responses']['429']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }
        assert job_get_op['responses']['429']['content'] == {
            PROBLEM_MEDIA_TYPE: {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        }

    def test_problem_responses_helper_and_custom_422_media_type_preservation(self) -> None:
        test_app = FastAPI()
        configure_problem_openapi(test_app)

        class _Payload(BaseModel):
            name: str

        @test_app.post(
            '/widgets/{widget_id}',
            responses=problem_responses(http_status.HTTP_401_UNAUTHORIZED, http_status.HTTP_404_NOT_FOUND),
        )
        async def update_widget(widget_id: int, payload: _Payload) -> dict[str, int | str]:
            return {'id': widget_id, 'name': payload.name}

        @test_app.post(
            '/widgets/{widget_id}/custom-422',
            responses={
                http_status.HTTP_422_UNPROCESSABLE_CONTENT: {
                    'content': {
                        'application/json': {'schema': {'$ref': '#/components/schemas/HTTPValidationError'}},
                        'application/vnd.custom+json': {'schema': {'type': 'object'}},
                    },
                },
            },
        )
        async def custom_widget(widget_id: int, payload: _Payload) -> dict[str, int | str]:
            return {'id': widget_id, 'name': payload.name}

        spec = test_app.openapi()
        responses = spec['paths']['/widgets/{widget_id}']['post']['responses']

        for code_str in ('401', '404', '422'):
            content = responses[code_str]['content']
            assert list(content.keys()) == [PROBLEM_MEDIA_TYPE]
            assert content[PROBLEM_MEDIA_TYPE]['schema'] == {'$ref': '#/components/schemas/ProblemDetail'}

        custom_422 = spec['paths']['/widgets/{widget_id}/custom-422']['post']['responses']['422']['content']
        assert 'application/json' not in custom_422
        assert custom_422[PROBLEM_MEDIA_TYPE] == {'schema': {'$ref': '#/components/schemas/ProblemDetail'}}
        assert custom_422['application/vnd.custom+json'] == {'schema': {'type': 'object'}}

from uuid import uuid4

import pytest
from fastapi import status as http_status
from httpx import AsyncClient
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.api import PROBLEM_MEDIA_TYPE, ProblemDetail
from app.core.configs import app_config
from app.main import app
from app.modules.jobs.enums import JobErrorKey, JobStatus
from app.modules.jobs.schemas import JobResponse
from tests.factories.job import JobFactory
from tests.factories.user import UserFactory
from tests.utils import login_user


class TestJobsRouter:
    @pytest.fixture(autouse=True)
    def init_factories(self, db: AsyncSession) -> None:
        UserFactory._meta.sqlalchemy_session = db
        JobFactory._meta.sqlalchemy_session = db

    async def test_user_can_get_own_job(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        job = await JobFactory.create(
            user_id=user.id,
            type_id=1,
            status_id=JobStatus.RUNNING.value,
            meta={'resource_id': 12, 'total': 20, 'processed': 5},
        )

        response = await client.get(
            f'{app_config.API_V1_STR}/jobs/{job.external_id}',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )
        assert response.status_code == http_status.HTTP_200_OK

        parsed = JobResponse.model_validate(response.json(), extra='forbid')
        assert parsed.external_id == job.external_id
        assert parsed.type_id == 1
        assert parsed.status_id == JobStatus.RUNNING.value
        assert parsed.meta == {'resource_id': 12, 'total': 20, 'processed': 5}

    async def test_user_cannot_get_another_users_job(self, client: AsyncClient) -> None:
        user1 = await UserFactory.create()
        user2 = await UserFactory.create()
        tokens1 = await login_user(client=client, user=user1)

        job_user2 = await JobFactory.create(
            user_id=user2.id,
            type_id=1,
            status_id=JobStatus.PENDING.value,
        )

        response = await client.get(
            f'{app_config.API_V1_STR}/jobs/{job_user2.external_id}',
            headers={'Authorization': f'Bearer {tokens1["access_token"]}'},
        )
        assert response.status_code == http_status.HTTP_404_NOT_FOUND
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(response.json(), extra='forbid')
        assert problem.type == f'urn:problem:{JobErrorKey.NOT_FOUND.value}'
        assert problem.error_key == JobErrorKey.NOT_FOUND.value

    async def test_get_nonexistent_job_returns_404(self, client: AsyncClient) -> None:
        user = await UserFactory.create()
        tokens = await login_user(client=client, user=user)

        response = await client.get(
            f'{app_config.API_V1_STR}/jobs/{uuid4()}',
            headers={'Authorization': f'Bearer {tokens["access_token"]}'},
        )
        assert response.status_code == http_status.HTTP_404_NOT_FOUND
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        problem = ProblemDetail.model_validate(response.json(), extra='forbid')
        assert problem.type == f'urn:problem:{JobErrorKey.NOT_FOUND.value}'
        assert problem.error_key == JobErrorKey.NOT_FOUND.value

    async def test_unauthorized_user_cannot_get_job(self, client: AsyncClient) -> None:
        response = await client.get(
            f'{app_config.API_V1_STR}/jobs/{uuid4()}',
            headers={'Authorization': 'Bearer invalid_token'},
        )
        assert response.status_code == http_status.HTTP_401_UNAUTHORIZED
        assert response.headers['content-type'] == PROBLEM_MEDIA_TYPE
        ProblemDetail.model_validate(response.json(), extra='forbid')

    def test_openapi_preserves_security_scheme(self) -> None:
        operation = app.openapi()['paths'][f'{app_config.API_V1_STR}/jobs/{{external_id}}']['get']
        assert operation.get('security')
